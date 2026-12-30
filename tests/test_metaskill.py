#!/usr/bin/env python3
"""Automated tests for YAML-Frontmatter MetaSkill check, init, and reverse scripts."""
from __future__ import annotations

import io
import posixpath
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import metaskill_check as checker  # noqa: E402
import metaskill_init as initializer  # noqa: E402
import metaskill_reverse as reverser  # noqa: E402


def run_check(
    project_dir: Path,
    code_root_override: str | None = None,
    workspace_filter: str | None = None,
    strict: bool = False,
) -> tuple[int, str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = checker.check_project(
            project_dir,
            code_root_override=code_root_override,
            workspace_filter=workspace_filter,
            strict=strict,
        )
    return rc, buf.getvalue()


def make_md(
    mod_id: str,
    files: list[str],
    code_root: str = "src",
    deps: list[str] | None = None,
    exports: list[str] | None = None,
    status: str = "verified",
) -> str:
    parent = posixpath.dirname(mod_id)
    code_dir = f"{code_root}/{parent}" if parent else code_root
    deps_str = ", ".join(deps or [])
    exports_str = ", ".join(exports or [])
    return (
        "---\n"
        f"id: {mod_id}\n"
        f"code_dir: {code_dir}\n"
        f"files: [{', '.join(files)}]\n"
        f"depends_on: [{deps_str}]\n"
        f"exports: [{exports_str}]\n"
        f"status: {status}\n"
        f'summary: "{mod_id}"\n'
        "---\n\n"
        f"# {mod_id}\n"
    )


class MetaSkillTests(unittest.TestCase):
    def test_mini_shop_example_passes_normal_and_strict(self) -> None:
        rc, out = run_check(REPO_ROOT / "examples" / "mini-shop", strict=True)
        self.assertEqual(rc, 0, out)
        self.assertIn("5 module(s) (5 code file(s)) verified via frontmatter, 6 import edge(s)", out)

    def test_frontmatter_strong_validations(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".meta-skill" / "user").mkdir(parents=True)
            (root / ".meta-skill" / "trades").mkdir(parents=True)
            (root / "src" / "user").mkdir(parents=True)
            (root / "src" / "trades").mkdir(parents=True)
            (root / ".meta-skill" / "SKILL.md").write_text(
                "---\nname: fm-test\ncode_root: src\n---\n\n```yaml\n# metaskill-deps\nmodules:\n"
                "  user/no_fm:\n    depends_on: []\n"
                "  user/bad_meta:\n    depends_on: []\n"
                "  trades/a:\n    depends_on: [user/no_fm]\n"
                "  trades/b:\n    depends_on: []\n```\n",
                encoding="utf-8",
            )
            # 1. Missing frontmatter
            (root / ".meta-skill" / "user" / "no_fm.md").write_text("# no frontmatter\n", encoding="utf-8")
            # 2. Wrong id, wrong code_dir, missing file on disk
            (root / ".meta-skill" / "user" / "bad_meta.md").write_text(
                "---\nid: user/wrong\ncode_dir: src/trades\nfiles: [ghost.py]\ndepends_on: []\n---\n# bad\n",
                encoding="utf-8",
            )
            # 3. Duplicate ownership + depends_on mismatch with SKILL.md
            (root / "src" / "trades" / "shared.py").write_text("x = 1\n", encoding="utf-8")
            (root / ".meta-skill" / "trades" / "a.md").write_text(
                make_md("trades/a", ["shared.py"], deps=[]),  # SKILL.md says [user/no_fm]
                encoding="utf-8",
            )
            (root / ".meta-skill" / "trades" / "b.md").write_text(
                make_md("trades/b", ["shared.py"], deps=[]),
                encoding="utf-8",
            )

            rc, out = run_check(root)
            self.assertEqual(rc, 1)
            self.assertIn("[MISSING FRONTMATTER] .meta-skill/user/no_fm.md", out)
            self.assertIn("[ID MISMATCH] .meta-skill/user/bad_meta.md", out)
            self.assertIn("[CODE_DIR MISMATCH] .meta-skill/user/bad_meta.md", out)
            self.assertIn("[MISSING CODE FILE] .meta-skill/user/bad_meta.md", out)
            self.assertIn("[DUPLICATE OWNERSHIP] src/trades/shared.py", out)
            self.assertIn("[DEPS MISMATCH] .meta-skill/trades/a.md", out)

    def test_multi_file_module_ownership_and_unregistered_file_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".meta-skill" / "trades").mkdir(parents=True)
            (root / ".meta-skill" / "system").mkdir(parents=True)
            (root / "src" / "trades").mkdir(parents=True)
            (root / "src" / "system").mkdir(parents=True)

            (root / ".meta-skill" / "SKILL.md").write_text(
                "---\nname: multi-file\ncode_root: src\n---\n\n```yaml\n# metaskill-deps\nmodules:\n"
                "  system/config:\n    depends_on: []\n"
                "  trades/payment:\n    depends_on: [system/config]\n```\n",
                encoding="utf-8",
            )
            (root / ".meta-skill" / "system" / "config.md").write_text(
                make_md("system/config", ["config.py"]), encoding="utf-8"
            )
            # Single .md explicitly owns 2 cohesive files in src/trades
            (root / ".meta-skill" / "trades" / "payment.md").write_text(
                make_md("trades/payment", ["payment.py", "payment_helpers.py"], deps=["system/config"]),
                encoding="utf-8",
            )
            (root / "src" / "system" / "config.py").write_text("CUR = 'CNY'\n", encoding="utf-8")
            (root / "src" / "trades" / "payment.py").write_text(
                "from trades.payment_helpers import calc\ndef pay(): return calc()\n", encoding="utf-8"
            )
            (root / "src" / "trades" / "payment_helpers.py").write_text(
                "from system.config import CUR\ndef calc(): return CUR\n", encoding="utf-8"
            )

            rc, out = run_check(root)
            self.assertEqual(rc, 0, out)
            self.assertIn("2 module(s) (3 code file(s)) verified via frontmatter, 1 import edge(s)", out)

            # Adding an undeclared _secret.py or panel.vue is immediately blocked!
            (root / "src" / "trades" / "_secret.py").write_text("def hack(): pass\n", encoding="utf-8")
            (root / "src" / "trades" / "panel.vue").write_text("<template/>\n", encoding="utf-8")
            rc2, out2 = run_check(root)
            self.assertEqual(rc2, 1)
            self.assertIn("[UNREGISTERED FILE] src/trades/_secret.py", out2)
            self.assertIn("[UNREGISTERED FILE] src/trades/panel.vue", out2)

    def test_glue_file_pure_allowed_but_logic_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".meta-skill" / "user").mkdir(parents=True)
            (root / "src" / "user").mkdir(parents=True)
            (root / ".meta-skill" / "SKILL.md").write_text(
                "---\nname: glue-test\ncode_root: src\n---\n\n```yaml\n# metaskill-deps\nmodules:\n"
                "  user/auth:\n    depends_on: []\n```\n",
                encoding="utf-8",
            )
            (root / ".meta-skill" / "user" / "auth.md").write_text(
                make_md("user/auth", ["auth.py"]), encoding="utf-8"
            )
            (root / "src" / "user" / "auth.py").write_text("def ok(): return True\n", encoding="utf-8")

            init_py = root / "src" / "user" / "__init__.py"
            init_py.write_text('"""pkg"""\nfrom .auth import ok\n__all__ = ["ok"]\n', encoding="utf-8")
            rc, out = run_check(root)
            self.assertEqual(rc, 0, out)

            init_py.write_text("def hidden_logic():\n    return 42\n", encoding="utf-8")
            rc, out = run_check(root)
            self.assertEqual(rc, 1)
            self.assertIn("[GLUE FILE HAS LOGIC] src/user/__init__.py", out)

    def test_strict_mode_checks_status_and_exports(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".meta-skill" / "user").mkdir(parents=True)
            (root / "src" / "user").mkdir(parents=True)
            (root / ".meta-skill" / "SKILL.md").write_text(
                "---\nname: strict-test\ncode_root: src\n---\n\n```yaml\n# metaskill-deps\nmodules:\n"
                "  user/auth:\n    depends_on: []\n```\n",
                encoding="utf-8",
            )
            (root / ".meta-skill" / "user" / "auth.md").write_text(
                make_md("user/auth", ["auth.py"], exports=["nonExistentFn"], status="auto-scanned"),
                encoding="utf-8",
            )
            (root / "src" / "user" / "auth.py").write_text("def real_fn(): return 1\n", encoding="utf-8")

            # Normal mode passes
            rc_norm, out_norm = run_check(root, strict=False)
            self.assertEqual(rc_norm, 0, out_norm)

            # Strict mode catches both status and missing export
            rc_strict, out_strict = run_check(root, strict=True)
            self.assertEqual(rc_strict, 1)
            self.assertIn("[STRICT STATUS]", out_strict)
            self.assertIn("[MISSING EXPORT]", out_strict)

    def test_python_ast_ignores_comments_and_catches_dynamic_imports(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".meta-skill" / "system").mkdir(parents=True)
            (root / ".meta-skill" / "user").mkdir(parents=True)
            (root / "src" / "system").mkdir(parents=True)
            (root / "src" / "user").mkdir(parents=True)
            (root / ".meta-skill" / "SKILL.md").write_text(
                "---\nname: ast-test\ncode_root: src\n---\n\n```yaml\n# metaskill-deps\nmodules:\n"
                "  system/config:\n    depends_on: []\n"
                "  user/auth:\n    depends_on: []\n```\n",
                encoding="utf-8",
            )
            (root / ".meta-skill" / "system" / "config.md").write_text(
                make_md("system/config", ["config.py"]), encoding="utf-8"
            )
            (root / ".meta-skill" / "user" / "auth.md").write_text(
                make_md("user/auth", ["auth.py"]), encoding="utf-8"
            )
            (root / "src" / "system" / "config.py").write_text("ENV = 'prod'\n", encoding="utf-8")

            auth_py = root / "src" / "user" / "auth.py"
            auth_py.write_text('# from system.config import ENV\n"""from system.config import ENV"""\n', encoding="utf-8")
            rc, out = run_check(root)
            self.assertEqual(rc, 0, out)

            auth_py.write_text('import importlib\nmod = importlib.import_module("system.config")\n', encoding="utf-8")
            rc, out = run_check(root)
            self.assertEqual(rc, 1)
            self.assertIn("[DEPENDENCY VIOLATION] user/auth imports 'system/config'", out)

    def test_multi_workspace_polyglot_monorepo_init_and_check(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "frontend" / "src" / "core").mkdir(parents=True)
            (root / "frontend" / "src" / "views").mkdir(parents=True)
            (root / "frontend" / "src" / "core" / "api.ts").write_text("export const URL = '/api';\n", encoding="utf-8")
            (root / "frontend" / "src" / "views" / "Home.vue").write_text(
                "<script setup>\nimport { URL } from '@/core/api';\n</script>\n", encoding="utf-8"
            )
            (root / "backend" / "internal" / "cfg").mkdir(parents=True)
            (root / "backend" / "internal" / "order").mkdir(parents=True)
            (root / "backend" / "internal" / "cfg" / "env.go").write_text("package cfg\n", encoding="utf-8")
            (root / "backend" / "internal" / "order" / "svc.go").write_text(
                'package order\nimport (\n  "myorg/backend/internal/cfg/env"\n)\n', encoding="utf-8"
            )
            (root / "ai-service" / "app" / "llm").mkdir(parents=True)
            (root / "ai-service" / "app" / "llm" / "client.py").write_text("MODEL = 'v1'\n", encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                initializer.init_project(root, project_name="PolyMono", workspace="frontend", code_root_rel="frontend/src", scan=True)
                initializer.init_project(root, project_name="PolyMono", workspace="backend", code_root_rel="backend/internal", scan=True)
                initializer.init_project(root, project_name="PolyMono", workspace="ai-service", code_root_rel="ai-service/app", scan=True)

            rc, out = run_check(root)
            self.assertEqual(rc, 0, out)
            self.assertIn("3 workspace(s), 5 module(s) (5 code file(s)) verified via frontmatter, 2 import edge(s)", out)

            (root / "rogue.py").write_text("x = 1\n", encoding="utf-8")
            rc_esc, out_esc = run_check(root)
            self.assertEqual(rc_esc, 1)
            self.assertIn("[ESCAPED CODE OUTSIDE CODE_ROOT] rogue.py", out_esc)

    def test_reverse_legacy_codebase_frontmatter_audit_and_progress(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for d in ("core", "svc", "api", "misc"):
                (root / "src" / d).mkdir(parents=True)

            (root / "src" / "core" / "db.py").write_text(
                '"""Database connection helper."""\nclass Database:\n    pass\ndef get_conn():\n    return Database()\n',
                encoding="utf-8",
            )
            (root / "src" / "svc" / "a.py").write_text(
                "from core.db import get_conn\nfrom svc.b import helper_b\ndef run_a():\n    return helper_b()\n",
                encoding="utf-8",
            )
            (root / "src" / "svc" / "b.py").write_text(
                "from core.db import get_conn\nfrom svc.a import run_a\ndef helper_b():\n    return 1\n",
                encoding="utf-8",
            )
            (root / "src" / "api" / "handler.ts").write_text(
                "import { run_a } from '../svc/a';\nexport function handleRequest() { return run_a(); }\n",
                encoding="utf-8",
            )
            (root / "src" / "misc" / "orphan.py").write_text("def unused():\n    return 0\n", encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc_rev = reverser.reverse_project(root, project_name="LegacyCRM", code_root_rel="src")
            self.assertEqual(rc_rev, 0)
            self.assertIn("Cycles found     : 1", buf.getvalue())

            # Verify frontmatter fields on generated leaf .md
            db_md = root / ".meta-skill" / "core" / "db.md"
            fm = checker.parse_module_frontmatter(db_md)
            self.assertIsNotNone(fm)
            self.assertEqual(fm["id"], "core/db")
            self.assertEqual(fm["code_dir"], "src/core")
            self.assertEqual(fm["files"], ["db.py"])
            self.assertEqual(fm["used_by"], ["svc/a", "svc/b"])
            self.assertEqual(fm["exports"], ["Database", "get_conn"])
            self.assertEqual(fm["status"], "auto-scanned")

            pbuf1 = io.StringIO()
            with redirect_stdout(pbuf1):
                reverser.report_progress(root)
            self.assertIn("0/5 module(s) enriched, 5 pending", pbuf1.getvalue())

            db_md.write_text(
                db_md.read_text(encoding="utf-8")
                .replace("status: auto-scanned", "status: verified")
                .replace(reverser.TODO_MARKER, ""),
                encoding="utf-8",
            )
            pbuf2 = io.StringIO()
            with redirect_stdout(pbuf2):
                reverser.report_progress(root)
            self.assertIn("1/5 module(s) enriched, 4 pending", pbuf2.getvalue())

            rc_chk, out_chk = run_check(root)
            self.assertEqual(rc_chk, 0, out_chk)
            self.assertIn("5 module(s) (5 code file(s)) verified via frontmatter, 5 import edge(s)", out_chk)

    def test_large_codebase_performance_o1_index(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            skill_root = root / ".meta-skill"
            code_root = root / "src"
            deps_lines = [
                "---",
                "name: perf-1k",
                "code_root: src",
                "---",
                "",
                "```yaml",
                "# metaskill-deps",
                "modules:",
            ]
            for d in range(10):
                (skill_root / f"d{d}").mkdir(parents=True)
                (code_root / f"d{d}").mkdir(parents=True)
                for i in range(100):
                    mod = f"d{d}/m{i}"
                    deps = []
                    imports_code = []
                    if i > 0:
                        deps.append(f"d{d}/m{i - 1}")
                        imports_code.append(f"import d{d}.m{i - 1}")
                    if d > 0:
                        deps.append(f"d{d - 1}/m{i}")
                        imports_code.append(f"import d{d - 1}.m{i}")
                    (skill_root / f"{mod}.md").write_text(
                        make_md(mod, [f"m{i}.py"], deps=deps), encoding="utf-8"
                    )
                    (code_root / f"{mod}.py").write_text("\n".join(imports_code) + "\nVAL = 1\n", encoding="utf-8")
                    deps_lines.append(f"  {mod}:")
                    deps_lines.append(f"    depends_on: [{', '.join(deps)}]")
            deps_lines.append("```")
            (skill_root / "SKILL.md").write_text("\n".join(deps_lines) + "\n", encoding="utf-8")

            t0 = time.perf_counter()
            rc, out = run_check(root)
            elapsed = time.perf_counter() - t0
            self.assertEqual(rc, 0, out)
            self.assertIn("1000 module(s) (1000 code file(s)) verified via frontmatter, 1890 import edge(s)", out)
            self.assertLess(elapsed, 3.0, f"1,000-module check took too long: {elapsed:.2f}s")


if __name__ == "__main__":
    unittest.main()
