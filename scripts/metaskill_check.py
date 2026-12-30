#!/usr/bin/env python3
"""Zero-dependency strict 1:1 structural & multi-language dependency checker for MetaSkill.

Supports:
- Single-root projects (.meta-skill/SKILL.md + code_root)
- Multi-workspace Monorepos (.meta-skill/SKILL.md # metaskill-workspaces + per-workspace SKILL.md)
- Default-Deny anti-hiding checks (glue file AST logic check, escaped code outside code_root, empty dirs)
- Companion file pairs (e.g. .h/.cpp, .tsx/.css) without relaxing cross-language ambiguity checks
- O(1) hash-indexed import resolution across mainstream languages + optional --workspace / --changed
"""
from __future__ import annotations

import argparse
import ast
import posixpath
import re
import subprocess
import sys
from pathlib import Path

IGNORED_SKILL_DIRS = {"flows", "_templates", "templates"}
IGNORED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
    "target",
    ".venv",
    "venv",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".next",
    ".nuxt",
    "out",
    "bin",
    "obj",
    ".idea",
    ".vscode",
}
IGNORED_SYSTEM_FILES = {".DS_Store", "Thumbs.db", "desktop.ini"}

SOURCE_CODE_EXTS = {
    ".py",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".mjs",
    ".cjs",
    ".vue",
    ".svelte",
    ".go",
    ".rs",
    ".java",
    ".kt",
    ".kts",
    ".c",
    ".cc",
    ".cpp",
    ".cxx",
    ".h",
    ".hpp",
    ".hh",
    ".cs",
    ".php",
    ".rb",
    ".swift",
}

DEFAULT_IGNORED_OUTSIDE_DIRS = {"tests", "test", "scripts", "docs", "examples", ".agents"}
ROOT_CONFIG_ALLOWLIST = {
    "setup.py",
    "conftest.py",
    "manage.py",
    "vite.config.ts",
    "vite.config.js",
    "vite.config.mjs",
    "next.config.js",
    "next.config.mjs",
    "next.config.ts",
    "nuxt.config.ts",
    "nuxt.config.js",
    "vitest.config.ts",
    "vitest.config.js",
    "jest.config.js",
    "jest.config.ts",
    "webpack.config.js",
    "rollup.config.js",
    "eslint.config.js",
    "eslint.config.mjs",
    "tailwind.config.js",
    "tailwind.config.ts",
    "postcss.config.js",
    "playwright.config.ts",
}

# Legitimate same-stem companion pairs: files in the same (left_set, right_set) pair share one .md
DEFAULT_COMPANION_PAIRS: list[tuple[set[str], set[str]]] = [
    ({".c", ".cc", ".cpp", ".cxx"}, {".h", ".hpp", ".hh"}),
    ({".ts", ".tsx", ".js", ".jsx", ".vue", ".svelte"}, {".css", ".scss", ".sass", ".less"}),
]


class ModuleIndex:
    """O(depth) ~= O(1) hash index for exact, prefix, and suffix module matching."""

    def __init__(self, known_modules: set[str]) -> None:
        self.exact: set[str] = set(known_modules)

    def match(self, candidate: str) -> set[str]:
        cand = candidate.strip("/")
        if not cand:
            return set()
        hits: set[str] = set()
        if cand in self.exact:
            hits.add(cand)
        parts = cand.split("/")
        n = len(parts)
        if n > 1:
            # Prefix matches: candidate.startswith(km + "/")
            for i in range(1, n):
                prefix = "/".join(parts[:i])
                if prefix in self.exact:
                    hits.add(prefix)
            # Suffix matches: candidate.endswith("/" + km)
            for i in range(1, n):
                suffix = "/".join(parts[i:])
                if suffix in self.exact:
                    hits.add(suffix)
        return hits


def parse_frontmatter(skill_md: Path) -> dict[str, str]:
    text = skill_md.read_text(encoding="utf-8")
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
    if not m:
        return {}
    meta: dict[str, str] = {}
    for raw in m.group(1).splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        k, v = line.split(":", 1)
        meta[k.strip()] = v.strip().strip("\"'")
    return meta


def parse_workspaces_block(skill_md: Path) -> dict[str, dict[str, object]] | None:
    """Parse optional ```yaml\\n# metaskill-workspaces block from root SKILL.md."""
    text = skill_md.read_text(encoding="utf-8")
    m = re.search(r"```yaml\s*\n#\s*metaskill-workspaces\s*\n(.*?)```", text, re.S)
    if not m:
        return None
    workspaces: dict[str, dict[str, object]] = {}
    current_ws: str | None = None
    in_depends_list = False
    for raw in m.group(1).splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line == "workspaces:":
            continue
        if line.startswith("code_root:"):
            if current_ws is not None:
                workspaces[current_ws]["code_root"] = line.split(":", 1)[1].strip().strip("\"'")
                in_depends_list = False
        elif line.startswith("depends_on:"):
            if current_ws is None:
                continue
            val = line.split(":", 1)[1].strip()
            if val.startswith("[") and val.endswith("]"):
                inner = val[1:-1].strip()
                deps = [x.strip().strip("\"'") for x in inner.split(",") if x.strip()] if inner else []
                workspaces[current_ws]["depends_on"] = deps
                in_depends_list = False
            elif not val:
                workspaces[current_ws]["depends_on"] = []
                in_depends_list = True
        elif in_depends_list and line.startswith("-"):
            if current_ws is not None:
                dep = line[1:].strip().strip("\"'")
                if dep:
                    workspaces[current_ws]["depends_on"].append(dep)  # type: ignore[union-attr]
        elif line.endswith(":"):
            current_ws = line[:-1].strip().strip("\"'")
            workspaces[current_ws] = {"code_root": current_ws, "depends_on": []}
            in_depends_list = False
    return workspaces


def parse_deps_block(skill_md: Path) -> dict[str, list[str]]:
    text = skill_md.read_text(encoding="utf-8")
    m = re.search(r"```yaml\s*\n#\s*metaskill-deps\s*\n(.*?)```", text, re.S)
    if not m:
        raise ValueError(f"Missing ```yaml\\n# metaskill-deps block in {skill_md}")
    modules: dict[str, list[str]] = {}
    current_mod: str | None = None
    in_depends_list = False
    for raw in m.group(1).splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line == "modules:":
            continue
        if line.startswith("depends_on:"):
            if current_mod is None:
                continue
            val = line.split(":", 1)[1].strip()
            if val.startswith("[") and val.endswith("]"):
                inner = val[1:-1].strip()
                deps = [x.strip().strip("\"'") for x in inner.split(",") if x.strip()] if inner else []
                modules[current_mod] = deps
                in_depends_list = False
            elif not val:
                modules[current_mod] = []
                in_depends_list = True
        elif in_depends_list and line.startswith("-"):
            if current_mod is not None:
                dep = line[1:].strip().strip("\"'")
                if dep:
                    modules[current_mod].append(dep)
        elif line.endswith(":"):
            current_mod = line[:-1].strip().strip("\"'")
            modules[current_mod] = []
            in_depends_list = False
    return modules


def _is_ignored_rel(rel: Path) -> bool:
    if rel.name in IGNORED_SYSTEM_FILES:
        return True
    return any(part in IGNORED_DIRS or part.startswith(".") for part in rel.parts[:-1])


def _is_pure_python_glue(path: Path) -> bool:
    text = path.read_text(encoding="utf-8", errors="ignore").strip()
    if not text:
        return True
    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError:
        return False
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            continue
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "__all__"
        ):
            continue
        return False
    return True


def _strip_c_style_comments(text: str) -> str:
    pattern = re.compile(
        r'("(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`)|//[^\n]*|/\*.*?\*/',
        re.S,
    )
    return pattern.sub(lambda m: m.group(1) if m.group(1) is not None else " ", text)


def _is_pure_rust_mod_glue(path: Path) -> bool:
    cleaned = _strip_c_style_comments(path.read_text(encoding="utf-8", errors="ignore"))
    for raw in cleaned.splitlines():
        line = raw.strip()
        if not line:
            continue
        if re.match(r"^(?:pub(?:\([^)]+\))?\s+)?(?:mod|use)\s+.+;$", line):
            continue
        return False
    return True


def is_pure_glue_file(path: Path) -> tuple[bool, bool]:
    if path.name == "__init__.py":
        return True, _is_pure_python_glue(path)
    if path.name == "mod.rs":
        return True, _is_pure_rust_mod_glue(path)
    return False, False


def _normalize_mod_id(rel: Path) -> str:
    """Normalize relative code path to module id, handling *.module.css / *.module.scss companions."""
    posix = rel.as_posix()
    for suffix in (".module.css", ".module.scss", ".module.sass", ".module.less"):
        if posix.endswith(suffix):
            return posix[: -len(suffix)]
    return rel.with_suffix("").as_posix()


def _are_valid_companions(existing_paths: list[Path], new_path: Path) -> bool:
    """Return True iff new_path is a valid companion to all existing_paths sharing the same mod_id."""
    new_ext = new_path.suffix.lower()
    for prev in existing_paths:
        prev_ext = prev.suffix.lower()
        if prev_ext == new_ext:
            return False
        matched = False
        for left, right in DEFAULT_COMPANION_PAIRS:
            if (prev_ext in left and new_ext in right) or (prev_ext in right and new_ext in left):
                matched = True
                break
        if not matched:
            return False
    return True


def collect_skill_modules(skill_root: Path, label_prefix: str = ".meta-skill") -> tuple[set[str], list[str]]:
    mods: set[str] = set()
    errors: list[str] = []
    for p in sorted(skill_root.rglob("*")):
        rel = p.relative_to(skill_root)
        if _is_ignored_rel(rel):
            continue
        if rel.parts[0] in IGNORED_SKILL_DIRS:
            continue
        if p.is_dir():
            has_md = any(child.is_file() and child.suffix == ".md" for child in p.rglob("*.md"))
            if not has_md:
                errors.append(f"[EMPTY DIR] {label_prefix}/{rel.as_posix()}/ contains no .md module files")
            continue
        if rel.name == "SKILL.md" and len(rel.parts) == 1:
            continue
        if p.suffix != ".md":
            errors.append(f"[NON-MD IN METASKILL] {label_prefix}/{rel.as_posix()} is not a .md file")
            continue
        mods.add(rel.with_suffix("").as_posix())
    return mods, errors


def collect_code_modules(
    code_root: Path,
    skill_mods: set[str] | None = None,
    code_root_rel: str = "src",
    asset_exts: set[str] | None = None,
    asset_dirs: set[str] | None = None,
) -> tuple[dict[str, list[Path]], list[str]]:
    """Strict 1:1 Default-Deny file collector inside code_root.

    Returns dict[mod_id, list[Path]] where list has 1 file normally, or 2+ only when
    files form a legitimate companion pair (e.g. .h + .cpp, .tsx + .css).
    """
    skill_mods = skill_mods or set()
    asset_exts = asset_exts or set()
    asset_dirs = asset_dirs or set()
    mods: dict[str, list[Path]] = {}
    errors: list[str] = []

    for p in sorted(code_root.rglob("*")):
        rel = p.relative_to(code_root)
        if _is_ignored_rel(rel):
            continue
        if rel.parts[0] in asset_dirs:
            continue
        if p.is_dir():
            if rel.name in IGNORED_DIRS or rel.name.startswith("."):
                continue
            has_files = any(
                c.is_file() and not _is_ignored_rel(c.relative_to(code_root))
                for c in p.rglob("*")
            )
            if not has_files:
                errors.append(f"[EMPTY DIR] {code_root_rel}/{rel.as_posix()}/ contains no files")
            continue

        if p.suffix.lower() in asset_exts:
            continue

        mod_id = _normalize_mod_id(rel)
        is_glue, is_pure = is_pure_glue_file(p)
        if is_glue and mod_id not in skill_mods:
            if is_pure:
                continue
            errors.append(
                f"[GLUE FILE HAS LOGIC] {code_root_rel}/{rel.as_posix()} contains executable logic "
                f"without a matching .meta-skill/{mod_id}.md"
            )
            continue

        if mod_id in mods:
            if _are_valid_companions(mods[mod_id], p):
                mods[mod_id].append(p)
            else:
                prev_rel = mods[mod_id][0].relative_to(code_root).as_posix()
                errors.append(
                    f"[AMBIGUOUS MODULE] {code_root_rel}/{prev_rel} and {code_root_rel}/{rel.as_posix()} "
                    f"both map to module '{mod_id}'"
                )
            continue
        mods[mod_id] = [p]

    return mods, errors


def check_escaped_code_outside_roots(
    project_root: Path,
    code_root_rels: list[str],
    ignored_outside: set[str],
) -> list[str]:
    errors: list[str] = []
    allowed_roots = [Path(r).parts for r in code_root_rels]

    def _under_code_root(rel_parts: tuple[str, ...]) -> bool:
        for root_parts in allowed_roots:
            if len(rel_parts) >= len(root_parts) and rel_parts[: len(root_parts)] == root_parts:
                return True
        return False

    for p in sorted(project_root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(project_root)
        if rel.name in IGNORED_SYSTEM_FILES:
            continue
        top = rel.parts[0]
        if top == ".meta-skill" or top in IGNORED_DIRS or top in ignored_outside:
            continue
        if _under_code_root(rel.parts):
            continue
        if any(part in IGNORED_DIRS or part.startswith(".") for part in rel.parts[:-1]):
            continue
        if len(rel.parts) == 1 and rel.name in ROOT_CONFIG_ALLOWLIST:
            continue
        if p.suffix.lower() in SOURCE_CODE_EXTS:
            roots_label = ", ".join(f"'{r}/'" for r in code_root_rels)
            errors.append(
                f"[ESCAPED CODE OUTSIDE CODE_ROOT] {rel.as_posix()} is a source file outside "
                f"{roots_label} (move it into a declared code_root or add its folder to SKILL.md ignored_paths)"
            )
    return errors


def _resolve_relative(current_rel_posix: str, spec: str) -> str:
    base_dir = posixpath.dirname(current_rel_posix)
    joined = posixpath.normpath(posixpath.join(base_dir, spec))
    return joined.lstrip("./")


def _extract_python_imports(text: str, rel_posix: str, index: ModuleIndex) -> set[str]:
    found: set[str] = set()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return found

    base_parts = rel_posix.split("/")[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.update(index.match(alias.name.replace(".", "/")))
        elif isinstance(node, ast.ImportFrom):
            level = node.level or 0
            if level > 0:
                ups = level - 1
                if ups > len(base_parts):
                    continue
                prefix = base_parts[: len(base_parts) - ups] if ups > 0 else base_parts
                if node.module:
                    cand = "/".join(prefix + node.module.split("."))
                    found.update(index.match(cand))
                else:
                    for alias in node.names:
                        if alias.name != "*":
                            cand = "/".join(prefix + [alias.name])
                            found.update(index.match(cand))
            elif node.module:
                found.update(index.match(node.module.replace(".", "/")))
        elif isinstance(node, ast.Call):
            func_name = ""
            if isinstance(node.func, ast.Name):
                func_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                func_name = node.func.attr
            if func_name in {"import_module", "__import__"} and node.args:
                arg0 = node.args[0]
                if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                    found.update(index.match(arg0.value.replace(".", "/")))
    return found


def _extract_js_ts_imports(text: str, rel_posix: str, index: ModuleIndex) -> set[str]:
    cleaned = _strip_c_style_comments(text)
    found: set[str] = set()
    patterns = [
        r"""(?:import|export)\s+(?:[^'"]*?\s+from\s+)?['"]([^'"]+)['"]""",
        r"""\b(?:require|import)\s*\(\s*['"]([^'"]+)['"]\s*\)""",
    ]
    for pat in patterns:
        for m in re.finditer(pat, cleaned):
            raw = m.group(1).replace("\\", "/")
            raw = re.sub(r"\.(ts|tsx|js|jsx|mjs|cjs|vue|svelte|css|scss|sass|less)$", "", raw)
            if raw.endswith(".module"):
                raw = raw[: -len(".module")]
            if raw.startswith("."):
                found.update(index.match(_resolve_relative(rel_posix, raw)))
            elif raw.startswith("@/") or raw.startswith("~/"):
                found.update(index.match(raw[2:]))
            else:
                found.update(index.match(raw))
    return found


def _extract_go_imports(text: str, index: ModuleIndex) -> set[str]:
    cleaned = _strip_c_style_comments(text)
    found: set[str] = set()
    for m in re.finditer(r'\bimport\s+(?:[a-zA-Z0-9_.]+\s+)?"([^"]+)"', cleaned):
        found.update(index.match(m.group(1)))
    for block in re.finditer(r"\bimport\s*\((.*?)\)", cleaned, re.S):
        for m in re.finditer(r'"([^"]+)"', block.group(1)):
            found.update(index.match(m.group(1)))
    return found


def _extract_rust_imports(text: str, rel_posix: str, index: ModuleIndex) -> set[str]:
    cleaned = _strip_c_style_comments(text)
    found: set[str] = set()
    for m in re.finditer(r"^\s*(?:pub\s+)?use\s+crate::([a-zA-Z0-9_:]+)", cleaned, re.M):
        found.update(index.match(m.group(1).replace("::", "/")))
    for m in re.finditer(r"^\s*(?:pub\s+)?use\s+((?:super::)+)([a-zA-Z0-9_:]+)", cleaned, re.M):
        ups = m.group(1).count("super::")
        base_parts = rel_posix.split("/")[:-1]
        if ups <= len(base_parts):
            prefix = base_parts[: len(base_parts) - ups]
            cand = "/".join(prefix + m.group(2).split("::"))
            found.update(index.match(cand))
    return found


def _extract_java_kotlin_imports(text: str, index: ModuleIndex) -> set[str]:
    cleaned = _strip_c_style_comments(text)
    found: set[str] = set()
    for m in re.finditer(r"^\s*import\s+(?:static\s+)?([a-zA-Z0-9_.]+)\s*;?", cleaned, re.M):
        found.update(index.match(m.group(1).replace(".", "/")))
    return found


def _extract_c_cpp_imports(text: str, rel_posix: str, index: ModuleIndex) -> set[str]:
    cleaned = _strip_c_style_comments(text)
    found: set[str] = set()
    for m in re.finditer(r'^\s*#\s*include\s*"([^"]+)"', cleaned, re.M):
        raw = re.sub(r"\.(h|hpp|hh|c|cc|cpp|cxx)$", "", m.group(1).replace("\\", "/"))
        found.update(index.match(_resolve_relative(rel_posix, raw)))
        found.update(index.match(raw))
    return found


def _extract_csharp_imports(text: str, index: ModuleIndex) -> set[str]:
    cleaned = _strip_c_style_comments(text)
    found: set[str] = set()
    for m in re.finditer(r"^\s*using\s+(?:static\s+)?([a-zA-Z0-9_.]+)\s*;", cleaned, re.M):
        found.update(index.match(m.group(1).replace(".", "/")))
    return found


def _extract_php_imports(text: str, rel_posix: str, index: ModuleIndex) -> set[str]:
    cleaned = _strip_c_style_comments(text)
    found: set[str] = set()
    for m in re.finditer(r"^\s*use\s+([a-zA-Z0-9_\\]+)\s*;", cleaned, re.M):
        found.update(index.match(m.group(1).replace("\\", "/")))
    for m in re.finditer(r"""(?:require|require_once|include|include_once)\s*\(?\s*['"]([^'"]+)['"]""", cleaned):
        raw = re.sub(r"\.php$", "", m.group(1).replace("\\", "/"))
        found.update(index.match(_resolve_relative(rel_posix, raw)))
    return found


def _extract_ruby_imports(text: str, rel_posix: str, index: ModuleIndex) -> set[str]:
    cleaned = re.sub(r"#[^\n]*", "", text)
    found: set[str] = set()
    for m in re.finditer(r"""\brequire_relative\s*\(?\s*['"]([^'"]+)['"]""", cleaned):
        raw = re.sub(r"\.rb$", "", m.group(1).replace("\\", "/"))
        found.update(index.match(_resolve_relative(rel_posix, raw)))
    for m in re.finditer(r"""\brequire\s*\(?\s*['"]([^'"]+)['"]""", cleaned):
        raw = re.sub(r"\.rb$", "", m.group(1).replace("\\", "/"))
        found.update(index.match(raw))
    return found


def _extract_swift_imports(text: str, index: ModuleIndex) -> set[str]:
    cleaned = _strip_c_style_comments(text)
    found: set[str] = set()
    for m in re.finditer(r"^\s*import\s+([a-zA-Z0-9_.]+)", cleaned, re.M):
        found.update(index.match(m.group(1).replace(".", "/")))
    return found


def extract_imports(code_path: Path, code_root: Path, known_or_index: set[str] | ModuleIndex) -> list[str]:
    index = known_or_index if isinstance(known_or_index, ModuleIndex) else ModuleIndex(known_or_index)
    text = code_path.read_text(encoding="utf-8", errors="ignore")
    rel_posix = _normalize_mod_id(code_path.relative_to(code_root))
    ext = code_path.suffix.lower()

    if ext == ".py":
        found = _extract_python_imports(text, rel_posix, index)
    elif ext in {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"}:
        found = _extract_js_ts_imports(text, rel_posix, index)
    elif ext == ".go":
        found = _extract_go_imports(text, index)
    elif ext == ".rs":
        found = _extract_rust_imports(text, rel_posix, index)
    elif ext in {".java", ".kt", ".kts"}:
        found = _extract_java_kotlin_imports(text, index)
    elif ext in {".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".hh"}:
        found = _extract_c_cpp_imports(text, rel_posix, index)
    elif ext == ".cs":
        found = _extract_csharp_imports(text, index)
    elif ext == ".php":
        found = _extract_php_imports(text, rel_posix, index)
    elif ext == ".rb":
        found = _extract_ruby_imports(text, rel_posix, index)
    elif ext == ".swift":
        found = _extract_swift_imports(text, index)
    else:
        found = set()

    return sorted(found)


def _parse_csv_set(raw: str | None, normalize_ext: bool = False) -> set[str]:
    if not raw:
        return set()
    items: set[str] = set()
    for token in raw.split(","):
        cleaned = token.strip().strip("/")
        if not cleaned:
            continue
        if normalize_ext and not cleaned.startswith("."):
            cleaned = "." + cleaned
        items.add(cleaned.lower() if normalize_ext else cleaned)
    return items


def _get_git_changed_files(project_root: Path) -> set[Path] | None:
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=project_root,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    changed: set[Path] = set()
    for line in proc.stdout.splitlines():
        if len(line) < 4:
            continue
        rel = line[3:].strip()
        if " -> " in rel:
            rel = rel.split(" -> ", 1)[1].strip()
        changed.add((project_root / rel).resolve())
    return changed


def _check_single_unit(
    skill_root: Path,
    code_root: Path,
    code_root_rel: str,
    skill_label: str,
    changed_files: set[Path] | None = None,
) -> tuple[int, int, list[str]]:
    """Validate one (skill_root, code_root) pair. Returns (file_count, edge_count, errors)."""
    skill_md = skill_root / "SKILL.md"
    if not skill_md.is_file():
        return 0, 0, [f"missing {skill_md}"]
    if not code_root.is_dir():
        return 0, 0, [f"missing code root directory {code_root}"]

    meta = parse_frontmatter(skill_md)
    asset_exts = _parse_csv_set(meta.get("asset_exts"), normalize_ext=True)
    asset_dirs = _parse_csv_set(meta.get("asset_dirs"))

    try:
        declared_deps = parse_deps_block(skill_md)
    except ValueError as exc:
        return 0, 0, [str(exc)]

    skill_mods, skill_errors = collect_skill_modules(skill_root, label_prefix=skill_label)
    code_mods, code_errors = collect_code_modules(
        code_root,
        skill_mods=skill_mods,
        code_root_rel=code_root_rel,
        asset_exts=asset_exts,
        asset_dirs=asset_dirs,
    )
    declared_mods = set(declared_deps.keys())

    errors: list[str] = []
    errors.extend(skill_errors)
    errors.extend(code_errors)

    # 1. Strict 1:1 structural isomorphism checks
    for m in sorted(code_mods.keys() - skill_mods):
        rel_code = code_mods[m][0].relative_to(code_root).as_posix()
        errors.append(
            f"[UNREGISTERED FILE] {code_root_rel}/{rel_code} exists in code but has no {skill_label}/{m}.md"
        )
    for m in sorted(skill_mods - code_mods.keys()):
        errors.append(
            f"[UNIMPLEMENTED SKILL] {skill_label}/{m}.md exists but has no matching code file in {code_root_rel}/"
        )
    for m in sorted(skill_mods - declared_mods):
        errors.append(f"[MISSING IN SKILL.MD] module '{m}' is missing from {skill_label}/SKILL.md metaskill-deps")
    for m in sorted(declared_mods - skill_mods):
        errors.append(f"[UNKNOWN IN SKILL.MD] module '{m}' in {skill_label}/SKILL.md has no {skill_label}/{m}.md")

    # 2. Dangling dependency references
    for mod_id, deps in sorted(declared_deps.items()):
        for dep in deps:
            if dep not in declared_mods:
                errors.append(
                    f"[UNKNOWN DEPENDENCY] '{mod_id}' depends_on '{dep}', which is not declared in {skill_label}/SKILL.md"
                )

    # 3. O(1) hash-indexed cross-module dependency checks
    index = ModuleIndex(set(code_mods.keys()) | skill_mods)
    edge_count = 0
    for mod_id, paths in sorted(code_mods.items()):
        if changed_files is not None:
            if not any(p.resolve() in changed_files for p in paths):
                continue
        allowed = set(declared_deps.get(mod_id, []))
        seen_imports: set[str] = set()
        for path in paths:
            seen_imports.update(extract_imports(path, code_root, index))
        for imp in sorted(seen_imports):
            if imp == mod_id:
                continue
            edge_count += 1
            if imp not in allowed:
                errors.append(
                    f"[DEPENDENCY VIOLATION] {mod_id} imports '{imp}', "
                    f"which is NOT in {skill_label}/SKILL.md depends_on ({sorted(allowed)})"
                )

    return len(skill_mods), edge_count, errors


def check_project(
    project_root: Path,
    code_root_override: str | None = None,
    workspace_filter: str | None = None,
    changed_only: bool = False,
) -> int:
    root_skill_dir = project_root / ".meta-skill"
    root_skill_md = root_skill_dir / "SKILL.md"

    if not root_skill_md.is_file():
        print(f"ERROR: missing {root_skill_md}")
        return 1

    root_meta = parse_frontmatter(root_skill_md)
    ignored_outside = set(DEFAULT_IGNORED_OUTSIDE_DIRS) | _parse_csv_set(root_meta.get("ignored_paths"))
    changed_files = _get_git_changed_files(project_root) if changed_only else None

    workspaces = parse_workspaces_block(root_skill_md)

    # Multi-workspace Monorepo mode
    if workspaces is not None:
        all_errors: list[str] = []
        total_files = 0
        total_edges = 0
        code_root_rels = [str(cfg["code_root"]) for cfg in workspaces.values()]

        # Validate workspace dependency references
        ws_names = set(workspaces.keys())
        for ws, cfg in sorted(workspaces.items()):
            for dep in cfg.get("depends_on", []):  # type: ignore[union-attr]
                if dep not in ws_names:
                    all_errors.append(
                        f"[UNKNOWN WORKSPACE DEPENDENCY] workspace '{ws}' depends_on '{dep}', which is not declared"
                    )

        target_ws = [workspace_filter] if workspace_filter else sorted(workspaces.keys())
        for ws in target_ws:
            if ws not in workspaces:
                all_errors.append(f"[UNKNOWN WORKSPACE] '{ws}' is not declared in .meta-skill/SKILL.md")
                continue
            code_root_rel = str(workspaces[ws]["code_root"])
            fc, ec, errs = _check_single_unit(
                skill_root=root_skill_dir / ws,
                code_root=project_root / code_root_rel,
                code_root_rel=code_root_rel,
                skill_label=f".meta-skill/{ws}",
                changed_files=changed_files,
            )
            total_files += fc
            total_edges += ec
            all_errors.extend(errs)

        if not workspace_filter:
            all_errors.extend(check_escaped_code_outside_roots(project_root, code_root_rels, ignored_outside))

        if all_errors:
            for e in all_errors:
                print("ERROR", e)
            print(f"MetaSkill check failed: {len(all_errors)} violation(s).")
            return 1

        print(
            f"MetaSkill check passed: {len(target_ws)} workspace(s), {total_files} file(s) 1:1 matched, "
            f"{total_edges} import edge(s) verified, 0 structural/dependency violation(s)."
        )
        return 0

    # Single-root mode
    code_root_rel = code_root_override or root_meta.get("code_root") or "src"
    fc, ec, errs = _check_single_unit(
        skill_root=root_skill_dir,
        code_root=project_root / code_root_rel,
        code_root_rel=code_root_rel,
        skill_label=".meta-skill",
        changed_files=changed_files,
    )
    errs.extend(check_escaped_code_outside_roots(project_root, [code_root_rel], ignored_outside))

    if errs:
        for e in errs:
            print("ERROR", e)
        print(f"MetaSkill check failed: {len(errs)} violation(s).")
        return 1

    print(
        f"MetaSkill check passed: {fc} file(s) 1:1 matched, "
        f"{ec} import edge(s) verified, 0 structural/dependency violation(s)."
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify strict 1:1 MetaSkill file isomorphism & multi-language dependency allowlists."
    )
    parser.add_argument("project_root", type=Path, help="Project directory containing .meta-skill/ and code_root")
    parser.add_argument("--code-root", default=None, help="Override code_root declared in SKILL.md (single-root mode)")
    parser.add_argument("--workspace", default=None, help="Check only a specific workspace in multi-workspace mode")
    parser.add_argument("--changed", action="store_true", help="Only verify imports for git-modified files")
    args = parser.parse_args()
    return check_project(
        args.project_root.resolve(),
        code_root_override=args.code_root,
        workspace_filter=args.workspace,
        changed_only=args.changed,
    )


if __name__ == "__main__":
    sys.exit(main())
