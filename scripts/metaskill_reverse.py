#!/usr/bin/env python3
"""Zero-dependency legacy codebase reverse-engineering tool for MetaSkill.

Generates a strict Frontmatter-contracted .meta-skill/ tree enriched with static facts:
- YAML Frontmatter (id, code_dir, files, depends_on, used_by, exports, status, summary)
- Public symbols & line counts
- Architecture health audit (circular dependencies, hub hotspots, entry points, isolated files)
- Bottom-up topological reading order for humans & Coding Agents
- Progress tracking (--progress) based on frontmatter status
"""
from __future__ import annotations

import argparse
import ast
import posixpath
import re
import sys
from collections import defaultdict, deque
from pathlib import Path

from metaskill_check import (
    ModuleIndex,
    _strip_c_style_comments,
    collect_code_modules,
    extract_imports,
    parse_module_frontmatter,
)
from metaskill_init import _upsert_root_workspace

TODO_MARKER = "<!-- TODO:REVERSE -->"


def _extract_python_symbols(text: str) -> tuple[list[str], str]:
    symbols: list[str] = []
    doc_first_line = ""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return symbols, doc_first_line
    doc = ast.get_docstring(tree)
    if doc:
        doc_first_line = doc.strip().splitlines()[0].strip()
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            symbols.append(f"class {node.name}")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
            symbols.append(f"{prefix} {node.name}()")
    return symbols, doc_first_line


def _extract_js_ts_symbols(text: str) -> list[str]:
    cleaned = _strip_c_style_comments(text)
    symbols: list[str] = []
    patterns = [
        (r"\bexport\s+(?:default\s+)?(?:async\s+)?function\s+([A-Za-z0-9_$]+)", "fn {}"),
        (r"\bexport\s+(?:default\s+)?class\s+([A-Za-z0-9_$]+)", "class {}"),
        (r"\bexport\s+(?:const|let|var)\s+([A-Za-z0-9_$]+)", "const {}"),
        (r"\bexport\s+(?:interface|type)\s+([A-Za-z0-9_$]+)", "type {}"),
    ]
    seen: set[str] = set()
    for pat, fmt in patterns:
        for m in re.finditer(pat, cleaned):
            item = fmt.format(m.group(1))
            if item not in seen:
                seen.add(item)
                symbols.append(item)
    return symbols


def _extract_go_symbols(text: str) -> list[str]:
    cleaned = _strip_c_style_comments(text)
    symbols: list[str] = []
    for m in re.finditer(r"^type\s+([A-Z][A-Za-z0-9_]*)\s+(struct|interface)\b", cleaned, re.M):
        symbols.append(f"type {m.group(1)} {m.group(2)}")
    for m in re.finditer(r"^func\s+(?:\([^)]+\)\s+)?([A-Z][A-Za-z0-9_]*)\s*\(", cleaned, re.M):
        symbols.append(f"func {m.group(1)}()")
    return symbols


def _extract_rust_symbols(text: str) -> list[str]:
    cleaned = _strip_c_style_comments(text)
    symbols: list[str] = []
    for m in re.finditer(r"^\s*pub(?:\([^)]+\))?\s+(struct|enum|trait)\s+([A-Za-z0-9_]+)", cleaned, re.M):
        symbols.append(f"pub {m.group(1)} {m.group(2)}")
    for m in re.finditer(r"^\s*pub(?:\([^)]+\))?\s+(?:async\s+)?fn\s+([A-Za-z0-9_]+)", cleaned, re.M):
        symbols.append(f"pub fn {m.group(1)}()")
    return symbols


def _extract_java_kt_cs_symbols(text: str) -> list[str]:
    cleaned = _strip_c_style_comments(text)
    symbols: list[str] = []
    for m in re.finditer(
        r"\bpublic\s+(?:abstract\s+|final\s+|sealed\s+|data\s+|static\s+)*(class|interface|enum|record|struct)\s+([A-Za-z0-9_]+)",
        cleaned,
    ):
        symbols.append(f"{m.group(1)} {m.group(2)}")
    return symbols


def _extract_c_cpp_symbols(text: str) -> list[str]:
    cleaned = _strip_c_style_comments(text)
    symbols: list[str] = []
    for m in re.finditer(r"^\s*(class|struct)\s+([A-Za-z_][A-Za-z0-9_]*)\b", cleaned, re.M):
        symbols.append(f"{m.group(1)} {m.group(2)}")
    return symbols


def extract_file_facts(paths: list[Path]) -> dict[str, object]:
    total_lines = 0
    symbols: list[str] = []
    doc_summary = ""

    for path in paths:
        text = path.read_text(encoding="utf-8", errors="ignore")
        total_lines += len(text.splitlines())
        ext = path.suffix.lower()
        if ext == ".py":
            py_syms, doc = _extract_python_symbols(text)
            symbols.extend(py_syms)
            if doc and not doc_summary:
                doc_summary = doc
        elif ext in {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"}:
            symbols.extend(_extract_js_ts_symbols(text))
        elif ext == ".go":
            symbols.extend(_extract_go_symbols(text))
        elif ext == ".rs":
            symbols.extend(_extract_rust_symbols(text))
        elif ext in {".java", ".kt", ".kts", ".cs"}:
            symbols.extend(_extract_java_kt_cs_symbols(text))
        elif ext in {".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".hh"}:
            symbols.extend(_extract_c_cpp_symbols(text))

    dedup_syms = list(dict.fromkeys(symbols))
    return {"lines": total_lines, "symbols": dedup_syms, "doc": doc_summary}


def find_cycles(deps_map: dict[str, list[str]]) -> list[list[str]]:
    state: dict[str, int] = {}
    stack: list[str] = []
    seen_canonical: set[tuple[str, ...]] = set()
    cycles: list[list[str]] = []

    def dfs(u: str) -> None:
        state[u] = 1
        stack.append(u)
        for v in deps_map.get(u, []):
            if v not in deps_map:
                continue
            if state.get(v, 0) == 1:
                idx = stack.index(v)
                cyc = stack[idx:]
                min_i = cyc.index(min(cyc))
                canon = tuple(cyc[min_i:] + cyc[:min_i])
                if canon not in seen_canonical:
                    seen_canonical.add(canon)
                    cycles.append(list(canon) + [canon[0]])
            elif state.get(v, 0) == 0:
                dfs(v)
        stack.pop()
        state[u] = 2

    for node in sorted(deps_map.keys()):
        if state.get(node, 0) == 0:
            dfs(node)
    return cycles


def compute_topological_layers(deps_map: dict[str, list[str]]) -> tuple[list[list[str]], list[str]]:
    out_degree: dict[str, int] = {m: 0 for m in deps_map}
    rev_graph: dict[str, list[str]] = defaultdict(list)

    for m, deps in deps_map.items():
        valid = [d for d in deps if d in deps_map and d != m]
        out_degree[m] = len(valid)
        for d in valid:
            rev_graph[d].append(m)

    layers: list[list[str]] = []
    current = sorted(m for m, deg in out_degree.items() if deg == 0)
    visited: set[str] = set()

    while current:
        layers.append(current)
        visited.update(current)
        next_q: deque[str] = deque()
        for u in current:
            for parent in rev_graph.get(u, []):
                out_degree[parent] -= 1
                if out_degree[parent] == 0:
                    next_q.append(parent)
        current = sorted(next_q)

    remaining = sorted(m for m in deps_map if m not in visited)
    return layers, remaining


def _yaml_quote(text: str) -> str:
    clean = text.replace('"', "'").replace("\n", " ").strip()
    return f'"{clean}"'


def render_reversed_module_md(
    mod_id: str,
    code_root_rel: str,
    code_paths: list[Path],
    deps: list[str],
    used_by: list[str],
    facts: dict[str, object],
) -> str:
    parent_rel = posixpath.dirname(mod_id)
    code_dir = f"{code_root_rel}/{parent_rel}" if parent_rel else code_root_rel
    file_names = [p.name for p in code_paths]
    lines_cnt = facts["lines"]
    symbols: list[str] = facts["symbols"]  # type: ignore[assignment]
    doc = str(facts["doc"])
    used_by_str = "、".join(f"`{u}`" for u in used_by) if used_by else "无（顶层入口或独立模块）"

    # Extract concise identifier names for frontmatter exports (up to 12)
    export_names: list[str] = []
    for sym in symbols[:12]:
        ident = re.sub(r"^(?:async\s+)?(?:def|class|fn|func|const|type|pub\s+\w+|struct|interface|enum|record)\s+", "", sym)
        ident = ident.rstrip("()").split()[0] if ident.strip() else ""
        if ident and ident not in export_names:
            export_names.append(ident)

    summary_val = _yaml_quote(doc) if doc else _yaml_quote(f"待补全：{mod_id} 模块职责摘要")

    sym_lines = (
        "\n".join(f"- `{s}`" for s in symbols[:30])
        if symbols
        else "- （未检测到显式顶层公开符号，可能为脚本/样式/配置或私有实现）"
    )
    if len(symbols) > 30:
        sym_lines += f"\n- ...（共 {len(symbols)} 个符号）"

    summary_hint = f"- 源码摘要：{doc}\n" if doc else ""

    fm_lines = [
        "---",
        f"id: {mod_id}",
        f"code_dir: {code_dir}",
        f"files: [{', '.join(file_names)}]",
        f"depends_on: [{', '.join(deps)}]",
        f"used_by: [{', '.join(used_by)}]",
        f"exports: [{', '.join(export_names)}]",
        "status: auto-scanned",
        f"summary: {summary_val}",
        "---",
    ]

    body = (
        f"\n# {mod_id}\n\n"
        f"- **代码行数**：{lines_cnt} 行\n\n"
        "## 1. 静态提取的公开符号\n"
        f"{sym_lines}\n\n"
        "## 2. 业务职责与核心逻辑\n"
        f"{summary_hint}"
        f"{TODO_MARKER}\n"
        "- （待 Agent 阅读源码后补全）说明本文件的核心职责、输入输出与关键数据流。\n\n"
        "## 3. 功能边界与历史坑点\n"
        "- **只负责**：（待补全）\n"
        f"- **禁止做 / 改动注意**：改动本文件会影响上游模块：{used_by_str}。\n"
    )
    return "\n".join(fm_lines) + body


def render_reversed_skill_md(
    project_name: str,
    code_root_rel: str,
    deps_map: dict[str, list[str]],
    used_by_map: dict[str, list[str]],
    facts_map: dict[str, dict[str, object]],
    cycles: list[list[str]],
    layers: list[list[str]],
    cyclic_nodes: list[str],
) -> str:
    slug = project_name.lower().replace(" ", "-")
    total_lines = sum(int(f["lines"]) for f in facts_map.values())
    hubs = sorted(
        [(m, len(used_by_map[m])) for m in deps_map if len(used_by_map[m]) > 0],
        key=lambda x: (-x[1], x[0]),
    )[:8]
    entries = sorted(m for m in deps_map if len(used_by_map[m]) == 0 and len(deps_map[m]) > 0)
    isolated = sorted(m for m in deps_map if len(used_by_map[m]) == 0 and len(deps_map[m]) == 0)

    lines = [
        "---",
        f"name: {slug}-meta-skill",
        f"description: {project_name} 逆向生成的 MetaSkill 架构总纲（文字描述版），与 {code_root_rel}/ 严格同构。",
        f"code_root: {code_root_rel}",
        "skill_root: .meta-skill",
        "ignored_paths: tests, scripts, docs",
        "---",
        "",
        f"# {project_name} · MetaSkill 逆向架构总纲",
        "",
        "## 1. 老项目静态体检报告",
        f"- **纳管模块数**：{len(deps_map)} 个（共 {total_lines} 行代码）",
        f"- **循环依赖**：{len(cycles)} 处" + ("（健康）" if not cycles else "（需重点关注）"),
    ]
    for cyc in cycles:
        lines.append(f"  - 环：`{' -> '.join(cyc)}`")

    if hubs:
        hub_str = "、".join(f"`{m}`（被 {cnt} 处依赖）" for m, cnt in hubs)
        lines.append(f"- **核心枢纽模块（Top Hotspots）**：{hub_str}")
    if entries:
        lines.append(f"- **顶层入口候选**：{'、'.join(f'`{m}`' for m in entries[:12])}")
    if isolated:
        lines.append(f"- **孤立/独立文件候选**：{'、'.join(f'`{m}`' for m in isolated[:12])}")

    lines.extend([
        "",
        "## 2. 自底向上阅读与逆向顺序（拓扑层级）",
        "建议按以下层级从底层基础模块向上阅读源码，补全各 `.md` 语义后将 frontmatter 中 `status` 改为 `verified`：",
    ])
    for idx, layer in enumerate(layers):
        preview = "、".join(f"`{m}`" for m in layer[:15])
        if len(layer) > 15:
            preview += f" 等共 {len(layer)} 个"
        lines.append(f"- **Layer {idx}**：{preview}")
    if cyclic_nodes:
        lines.append(f"- **循环依赖组**：{'、'.join(f'`{m}`' for m in cyclic_nodes)}")

    lines.extend([
        "",
        "## 3. 模块依赖白名单（机器可读，供 metaskill_check.py 校验）",
        "",
        "```yaml",
        "# metaskill-deps",
        "modules:",
    ])
    for mod_id, deps in sorted(deps_map.items()):
        lines.append(f"  {mod_id}:")
        lines.append(f"    depends_on: [{', '.join(deps)}]")
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def report_progress(project_root: Path, workspace: str | None = None) -> int:
    skill_dir = project_root / ".meta-skill" / workspace if workspace else project_root / ".meta-skill"
    if not skill_dir.is_dir():
        print(f"ERROR: missing {skill_dir}")
        return 1

    total = 0
    pending: list[str] = []
    for md in sorted(skill_dir.rglob("*.md")):
        rel = md.relative_to(skill_dir)
        if rel.name == "SKILL.md" and len(rel.parts) == 1:
            continue
        if rel.parts[0] in {"flows", "_templates", "templates"}:
            continue
        total += 1
        fm = parse_module_frontmatter(md) or {}
        status = str(fm.get("status", "")).strip().lower()
        text = md.read_text(encoding="utf-8", errors="ignore")
        if status != "verified" or TODO_MARKER in text:
            pending.append(rel.with_suffix("").as_posix())

    done = total - len(pending)
    print(f"MetaSkill reverse progress: {done}/{total} module(s) enriched, {len(pending)} pending.")
    if pending:
        print("Next pending modules:", ", ".join(pending[:10]))
    return 0


def reverse_project(
    project_root: Path,
    project_name: str | None = None,
    code_root_rel: str = "src",
    workspace: str | None = None,
    force: bool = False,
) -> int:
    code_root = project_root / code_root_rel
    if not code_root.is_dir():
        print(f"ERROR: code_root does not exist: {code_root}")
        return 1

    name = project_name or project_root.name
    root_skill_dir = project_root / ".meta-skill"
    (root_skill_dir / "flows").mkdir(parents=True, exist_ok=True)
    target_skill_dir = root_skill_dir / workspace if workspace else root_skill_dir
    target_skill_dir.mkdir(parents=True, exist_ok=True)

    if workspace:
        _upsert_root_workspace(root_skill_dir / "SKILL.md", name, workspace, code_root_rel)

    discovered, scan_errors = collect_code_modules(code_root, code_root_rel=code_root_rel)
    index = ModuleIndex(set(discovered.keys()))

    deps_map: dict[str, list[str]] = {}
    used_by_map: dict[str, list[str]] = {m: [] for m in discovered}
    facts_map: dict[str, dict[str, object]] = {}

    for mod_id, paths in sorted(discovered.items()):
        found_deps: set[str] = set()
        for p in paths:
            found_deps.update(extract_imports(p, code_root, index))
        found_deps.discard(mod_id)
        deps_map[mod_id] = sorted(found_deps)
        facts_map[mod_id] = extract_file_facts(paths)

    for mod_id, deps in deps_map.items():
        for dep in deps:
            if dep in used_by_map:
                used_by_map[dep].append(mod_id)
    for mod_id in used_by_map:
        used_by_map[mod_id].sort()

    cycles = find_cycles(deps_map)
    layers, cyclic_nodes = compute_topological_layers(deps_map)

    written = 0
    for mod_id, paths in sorted(discovered.items()):
        mod_md = target_skill_dir / f"{mod_id}.md"
        mod_md.parent.mkdir(parents=True, exist_ok=True)
        if not mod_md.exists() or force:
            mod_md.write_text(
                render_reversed_module_md(
                    mod_id=mod_id,
                    code_root_rel=code_root_rel,
                    code_paths=paths,
                    deps=deps_map[mod_id],
                    used_by=used_by_map[mod_id],
                    facts=facts_map[mod_id],
                ),
                encoding="utf-8",
            )
            written += 1

    unit_name = f"{name} ({workspace})" if workspace else name
    skill_md = target_skill_dir / "SKILL.md"
    if not skill_md.exists() or force:
        skill_md.write_text(
            render_reversed_skill_md(
                project_name=unit_name,
                code_root_rel=code_root_rel,
                deps_map=deps_map,
                used_by_map=used_by_map,
                facts_map=facts_map,
                cycles=cycles,
                layers=layers,
                cyclic_nodes=cyclic_nodes,
            ),
            encoding="utf-8",
        )

    ws_note = f" [workspace={workspace}]" if workspace else ""
    print(
        f"MetaSkill reverse scan complete{ws_note} at {project_root}\n"
        f"  - Modules reversed : {len(discovered)} ({written} .md written)\n"
        f"  - Topo layers      : {len(layers)} layer(s), {len(cyclic_nodes)} node(s) in cycles\n"
        f"  - Cycles found     : {len(cycles)}"
    )
    if scan_errors:
        print("  - Warnings during scan:")
        for err in scan_errors:
            print(f"    * {err}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Reverse-engineer a legacy codebase into a Frontmatter-contracted .meta-skill/ guide."
    )
    parser.add_argument("project_dir", type=Path, help="Target legacy project directory")
    parser.add_argument("--name", default=None, help="Human-readable project name")
    parser.add_argument("--code-root", default="src", help="Relative path to source code directory (default: src)")
    parser.add_argument("--workspace", default=None, help="Workspace name in Monorepo mode")
    parser.add_argument("--force", action="store_true", help="Overwrite existing SKILL.md and module .md files")
    parser.add_argument("--progress", action="store_true", help="Show semantic enrichment progress instead of scanning")
    args = parser.parse_args()

    if args.progress:
        return report_progress(args.project_dir.resolve(), workspace=args.workspace)
    return reverse_project(
        project_root=args.project_dir.resolve(),
        project_name=args.name,
        code_root_rel=args.code_root,
        workspace=args.workspace,
        force=args.force,
    )


if __name__ == "__main__":
    sys.exit(main())
