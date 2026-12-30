#!/usr/bin/env python3
"""Initialize or adopt a single-root or multi-workspace project with Frontmatter-contracted MetaSkill trees."""
from __future__ import annotations

import argparse
import posixpath
import re
import sys
from pathlib import Path

from metaskill_check import ModuleIndex, collect_code_modules, extract_imports, parse_workspaces_block


def render_skill_md(project_name: str, code_root_rel: str, deps_map: dict[str, list[str]]) -> str:
    slug = project_name.lower().replace(" ", "-")
    lines = [
        "---",
        f"name: {slug}-meta-skill",
        f"description: {project_name} 的项目级 MetaSkill 总纲（文字描述版），与 {code_root_rel}/ 代码文件严格同构。",
        f"code_root: {code_root_rel}",
        "skill_root: .meta-skill",
        "ignored_paths: tests, scripts, docs",
        "---",
        "",
        f"# {project_name} · MetaSkill 总纲",
        "",
        "## 1. 项目目标与非目标",
        "- **目标**：说明系统解决的核心问题。",
        "- **非目标**：明确当前阶段不做什么，防止过度设计。",
        "",
        "## 2. 严格 Frontmatter 显式所有权规则（Default-Deny）",
        f"- 每份末级 `.md` 顶部必须通过 YAML Frontmatter 显式声明 `id`、`code_dir`、`files` 与 `depends_on`。",
        f"- `{code_root_rel}/` 下的每一个真实代码文件都必须被唯一一份 `.md` 的 `files` 列表认领，不多不少。",
        "- 任何需求变更或逻辑调整，必须先更新本文件及对应末级 `.md`（文字描述版），确认后再修改代码。",
        "",
        "## 3. 模块依赖白名单（机器可读，供 metaskill_check.py 校验）",
        "",
        "```yaml",
        "# metaskill-deps",
        "modules:",
    ]
    if deps_map:
        for mod_id, deps in sorted(deps_map.items()):
            deps_str = ", ".join(deps)
            lines.append(f"  {mod_id}:")
            lines.append(f"    depends_on: [{deps_str}]")
    else:
        lines.append("  # 示例（新增模块后取消注释并按实际填写）：")
        lines.append("  # system/config:")
        lines.append("  #   depends_on: []")
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def render_root_workspaces_md(project_name: str, workspaces: dict[str, dict[str, object]]) -> str:
    slug = project_name.lower().replace(" ", "-")
    lines = [
        "---",
        f"name: {slug}-meta-skill",
        f"description: {project_name} 多工作区 MetaSkill 总纲，管理各子系统的代码根映射与跨子系统边界。",
        "skill_root: .meta-skill",
        "ignored_paths: tests, scripts, docs",
        "---",
        "",
        f"# {project_name} · MetaSkill 多工作区总纲",
        "",
        "## 1. 架构分层说明",
        "- 本文件仅维护子系统（工作区）级总览与跨子系统边界，保持轻量。",
        "- 每个子系统的详细文件树与内部依赖白名单独立维护在 `.meta-skill/<workspace>/SKILL.md`。",
        "- 跨子系统业务链路与接口契约统一收口在 `.meta-skill/flows/`。",
        "",
        "## 2. 工作区声明（机器可读，供 metaskill_check.py 校验）",
        "",
        "```yaml",
        "# metaskill-workspaces",
        "workspaces:",
    ]
    for ws, cfg in sorted(workspaces.items()):
        deps_str = ", ".join(cfg.get("depends_on", []))  # type: ignore[arg-type]
        lines.append(f"  {ws}:")
        lines.append(f"    code_root: {cfg['code_root']}")
        lines.append(f"    depends_on: [{deps_str}]")
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def render_module_md(
    mod_id: str,
    code_root_rel: str,
    code_paths: list[Path],
    deps: list[str],
    used_by: list[str] | None = None,
) -> str:
    parent_rel = posixpath.dirname(mod_id)
    code_dir = f"{code_root_rel}/{parent_rel}" if parent_rel else code_root_rel
    file_names = [p.name for p in code_paths]
    used_by = used_by or []

    fm_lines = [
        "---",
        f"id: {mod_id}",
        f"code_dir: {code_dir}",
        f"files: [{', '.join(file_names)}]",
        f"depends_on: [{', '.join(deps)}]",
        f"used_by: [{', '.join(used_by)}]",
        "exports: []",
        "status: draft",
        "summary: （待补充）用一句话说明本模块职责",
        "---",
        "",
        f"# {mod_id}",
        "",
        "## 1. 要实现的功能",
        "- （待补充）写清本模块负责的核心职责与对外暴露的函数/类/接口。",
        "",
        "## 2. 功能边界（严禁越界）",
        "- **只负责**：本模块拥有的数据与状态。",
        "- **禁止做**：严禁直接修改其他模块状态或引入白名单外依赖。",
        "",
        "## 3. 失败处理与不变量",
        "- （待补充）写清异常输入、空值、幂等或超时处理。",
        "",
        "## 4. 验收标准",
        "- （待补充）列出 2–4 条可验证的验收点。",
        "",
    ]
    return "\n".join(fm_lines)


def _upsert_root_workspace(root_skill_md: Path, project_name: str, ws_name: str, code_root_rel: str) -> None:
    if root_skill_md.is_file():
        existing = parse_workspaces_block(root_skill_md) or {}
    else:
        existing = {}
    if ws_name not in existing:
        existing[ws_name] = {"code_root": code_root_rel, "depends_on": []}
    else:
        existing[ws_name]["code_root"] = code_root_rel

    if root_skill_md.is_file() and "# metaskill-workspaces" in root_skill_md.read_text(encoding="utf-8"):
        text = root_skill_md.read_text(encoding="utf-8")
        block_lines = ["```yaml", "# metaskill-workspaces", "workspaces:"]
        for ws, cfg in sorted(existing.items()):
            deps_str = ", ".join(cfg.get("depends_on", []))  # type: ignore[arg-type]
            block_lines.append(f"  {ws}:")
            block_lines.append(f"    code_root: {cfg['code_root']}")
            block_lines.append(f"    depends_on: [{deps_str}]")
        block_lines.append("```")
        new_block = "\n".join(block_lines)
        updated = re.sub(r"```yaml\s*\n#\s*metaskill-workspaces\s*\n.*?```", new_block, text, flags=re.S)
        root_skill_md.write_text(updated, encoding="utf-8")
    else:
        root_skill_md.write_text(render_root_workspaces_md(project_name, existing), encoding="utf-8")


def init_project(
    project_root: Path,
    project_name: str | None = None,
    code_root_rel: str = "src",
    workspace: str | None = None,
    scan: bool = False,
    force: bool = False,
) -> int:
    project_root.mkdir(parents=True, exist_ok=True)
    name = project_name or project_root.name
    root_skill_dir = project_root / ".meta-skill"
    flows_dir = root_skill_dir / "flows"
    root_skill_dir.mkdir(parents=True, exist_ok=True)
    flows_dir.mkdir(parents=True, exist_ok=True)

    target_skill_dir = root_skill_dir / workspace if workspace else root_skill_dir
    target_skill_dir.mkdir(parents=True, exist_ok=True)

    code_root = project_root / code_root_rel
    code_root.mkdir(parents=True, exist_ok=True)

    if workspace:
        _upsert_root_workspace(root_skill_dir / "SKILL.md", name, workspace, code_root_rel)

    discovered, scan_errors = collect_code_modules(code_root, code_root_rel=code_root_rel)
    use_scan = scan or bool(discovered)

    deps_map: dict[str, list[str]] = {}
    used_by_map: dict[str, list[str]] = {m: [] for m in discovered}
    created_modules = 0

    if use_scan and discovered:
        index = ModuleIndex(set(discovered.keys()))
        for mod_id, paths in sorted(discovered.items()):
            found_deps: set[str] = set()
            for p in paths:
                found_deps.update(extract_imports(p, code_root, index))
            found_deps.discard(mod_id)
            deps_map[mod_id] = sorted(found_deps)

        for mod_id, deps in deps_map.items():
            for dep in deps:
                if dep in used_by_map:
                    used_by_map[dep].append(mod_id)
        for mod_id in used_by_map:
            used_by_map[mod_id].sort()

        for mod_id, paths in sorted(discovered.items()):
            mod_md = target_skill_dir / f"{mod_id}.md"
            mod_md.parent.mkdir(parents=True, exist_ok=True)
            if not mod_md.exists() or force:
                mod_md.write_text(
                    render_module_md(mod_id, code_root_rel, paths, deps_map[mod_id], used_by_map[mod_id]),
                    encoding="utf-8",
                )
                created_modules += 1

    unit_name = f"{name} ({workspace})" if workspace else name
    skill_md = target_skill_dir / "SKILL.md"
    if not skill_md.exists() or force:
        skill_md.write_text(render_skill_md(unit_name, code_root_rel, deps_map), encoding="utf-8")
        skill_md_status = "written"
    else:
        skill_md_status = "kept existing (use --force to overwrite)"

    mode = "scan" if (use_scan and discovered) else "empty"
    ws_note = f" [workspace={workspace}]" if workspace else ""
    print(
        f"MetaSkill initialized ({mode} mode{ws_note}) at {project_root}\n"
        f"  - Skill root : {target_skill_dir}\n"
        f"  - Code root  : {code_root}\n"
        f"  - SKILL.md   : {skill_md_status}\n"
        f"  - Modules    : {len(deps_map)} discovered, {created_modules} .md stub(s) created"
    )
    if scan_errors:
        print("  - Warnings during scan:")
        for err in scan_errors:
            print(f"    * {err}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Initialize Frontmatter-contracted single-root or multi-workspace MetaSkill directories."
    )
    parser.add_argument("project_dir", type=Path, help="Target project directory path")
    parser.add_argument("--name", default=None, help="Human-readable project name (defaults to directory name)")
    parser.add_argument("--code-root", default="src", help="Relative path to real code directory (default: src)")
    parser.add_argument("--workspace", default=None, help="Initialize/register a named workspace in Monorepo mode")
    parser.add_argument("--scan", action="store_true", help="Scan existing code_root and generate .meta-skill stubs")
    parser.add_argument("--force", action="store_true", help="Overwrite existing SKILL.md and module .md files")
    args = parser.parse_args()
    return init_project(
        project_root=args.project_dir.resolve(),
        project_name=args.name,
        code_root_rel=args.code_root,
        workspace=args.workspace,
        scan=args.scan,
        force=args.force,
    )


if __name__ == "__main__":
    sys.exit(main())
