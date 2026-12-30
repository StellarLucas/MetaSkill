#!/usr/bin/env python3
"""Automated tests for strict 1:1 MetaSkill init & multi-language / multi-workspace check scripts."""
from __future__ import annotations

import io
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
) -> tuple[int, str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = checker.check_project(
            project_dir,
            code_root_override=code_root_override,
            workspace_filter=workspace_filter,
        )
    return rc, buf.getvalue()


class MetaSkillTests(unittest.TestCase):
    def test_mini_shop_example_passes(self) -> None:
        rc, out = run_check(REPO_ROOT / "examples" / "mini-shop")
        self.assertEqual(rc, 0, out)
        self.assertIn("5 file(s) 1:1 matched, 6 import edge(s) verified", out)

    def test_blocks_hidden_underscore_entry_and_non_standard_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".meta-skill" / "user").mkdir(parents=True)
            (root / "src" / "user").mkdir(parents=True)
            (root / ".meta-skill" / "SKILL.md").write_text(
                "---\nname: demo\ncode_root: src\n---\n\n```yaml\n# metaskill-deps\nmodules:\n"
                "  user/auth:\n    depends_on: []\n```\n",
                encoding="utf-8",
            )
            (root / ".meta-skill" / "user" / "auth.md").write_text("# user/auth\n", encoding="utf-8")
            (root / "src" / "user" / "auth.py").write_text("x = 1\n", encoding="utf-8")
            (root / "src" / "user" / "_secret.py").write_text("def hack(): pass\n", encoding="utf-8")
            (root / "src" / "index.ts").write_text("export const a = 1;\n", encoding="utf-8")
            (root / "src" / "user" / "panel.vue").write_text("<template>hi</template>\n", encoding="utf-8")

            rc, out = run_check(root)
            self.assertEqual(rc, 1)
            self.assertIn("[UNREGISTERED FILE] src/user/_secret.py", out)
            self.assertIn("[UNREGISTERED FILE] src/index.ts", out)
            self.assertIn("[UNREGISTERED FILE] src/user/panel.vue", out)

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
            (root / ".meta-skill" / "user" / "auth.md").write_text("# user/auth\n", encoding="utf-8")
            (root / "src" / "user" / "auth.py").write_text("def ok(): return True\n", encoding="utf-8")

            init_py = root / "src" / "user" / "__init__.py"
            init_py.write_text('"""pkg"""\nfrom .auth import ok\n__all__ = ["ok"]\n', encoding="utf-8")
            rc, out = run_check(root)
            self.assertEqual(rc, 0, out)

            init_py.write_text("def hidden_logic():\n    return 42\n", encoding="utf-8")
            rc, out = run_check(root)
            self.assertEqual(rc, 1)
            self.assertIn("[GLUE FILE HAS LOGIC] src/user/__init__.py", out)

    def test_escaped_code_outside_code_root_and_empty_dir_and_ambiguity(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".meta-skill" / "user").mkdir(parents=True)
            (root / "src" / "user").mkdir(parents=True)
            (root / "src" / "ghost").mkdir(parents=True)
            (root / ".meta-skill" / "SKILL.md").write_text(
                "---\nname: escape-test\ncode_root: src\n---\n\n```yaml\n# metaskill-deps\nmodules:\n"
                "  user/auth:\n    depends_on: []\n```\n",
                encoding="utf-8",
            )
            (root / ".meta-skill" / "user" / "auth.md").write_text("# user/auth\n", encoding="utf-8")
            (root / "src" / "user" / "auth.py").write_text("x = 1\n", encoding="utf-8")
            (root / "src" / "user" / "auth.ts").write_text("export const x = 1;\n", encoding="utf-8")
            (root / "sneaky.py").write_text("print('escaped')\n", encoding="utf-8")
            (root / "extra").mkdir()
            (root / "extra" / "rogue.go").write_text("package extra\n", encoding="utf-8")

            rc, out = run_check(root)
            self.assertEqual(rc, 1)
            self.assertIn("[EMPTY DIR] src/ghost/", out)
            self.assertIn("[AMBIGUOUS MODULE]", out)
            self.assertIn("[ESCAPED CODE OUTSIDE CODE_ROOT] sneaky.py", out)
            self.assertIn("[ESCAPED CODE OUTSIDE CODE_ROOT] extra/rogue.go", out)

    def test_companion_files_allowed_and_asset_exts_supported(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".meta-skill" / "ui").mkdir(parents=True)
            (root / ".meta-skill" / "native").mkdir(parents=True)
            (root / "src" / "ui").mkdir(parents=True)
            (root / "src" / "native").mkdir(parents=True)
            (root / ".meta-skill" / "SKILL.md").write_text(
                "---\nname: companion-test\ncode_root: src\nasset_exts: .png, .svg\n---\n\n"
                "```yaml\n# metaskill-deps\nmodules:\n"
                "  ui/Button:\n    depends_on: []\n"
                "  native/engine:\n    depends_on: []\n```\n",
                encoding="utf-8",
            )
            (root / ".meta-skill" / "ui" / "Button.md").write_text("# Button\n", encoding="utf-8")
            (root / ".meta-skill" / "native" / "engine.md").write_text("# engine\n", encoding="utf-8")

            # Valid TSX + module.css companion pair + static .svg asset
            (root / "src" / "ui" / "Button.tsx").write_text("import './Button.module.css';\n", encoding="utf-8")
            (root / "src" / "ui" / "Button.module.css").write_text(".btn { color: red; }\n", encoding="utf-8")
            (root / "src" / "ui" / "logo.svg").write_text("<svg/>\n", encoding="utf-8")

            # Valid C++ .h + .cpp companion pair
            (root / "src" / "native" / "engine.h").write_text("int run();\n", encoding="utf-8")
            (root / "src" / "native" / "engine.cpp").write_text('#include "engine.h"\nint run(){return 0;}\n', encoding="utf-8")

            rc, out = run_check(root)
            self.assertEqual(rc, 0, out)
            self.assertIn("2 file(s) 1:1 matched", out)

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
            (root / ".meta-skill" / "system" / "config.md").write_text("# config\n", encoding="utf-8")
            (root / ".meta-skill" / "user" / "auth.md").write_text("# auth\n", encoding="utf-8")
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
            # 1. Frontend (Vue + TS)
            (root / "frontend" / "src" / "core").mkdir(parents=True)
            (root / "frontend" / "src" / "views").mkdir(parents=True)
            (root / "frontend" / "src" / "core" / "api.ts").write_text("export const URL = '/api';\n", encoding="utf-8")
            (root / "frontend" / "src" / "views" / "Home.vue").write_text(
                "<script setup>\nimport { URL } from '@/core/api';\n</script>\n", encoding="utf-8"
            )
            # 2. Backend (Go)
            (root / "backend" / "internal" / "cfg").mkdir(parents=True)
            (root / "backend" / "internal" / "order").mkdir(parents=True)
            (root / "backend" / "internal" / "cfg" / "env.go").write_text("package cfg\n", encoding="utf-8")
            (root / "backend" / "internal" / "order" / "svc.go").write_text(
                'package order\nimport (\n  "myorg/backend/internal/cfg/env"\n)\n', encoding="utf-8"
            )
            # 3. AI Service (Python)
            (root / "ai-service" / "app" / "llm").mkdir(parents=True)
            (root / "ai-service" / "app" / "llm" / "client.py").write_text("MODEL = 'v1'\n", encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                initializer.init_project(root, project_name="PolyMono", workspace="frontend", code_root_rel="frontend/src", scan=True)
                initializer.init_project(root, project_name="PolyMono", workspace="backend", code_root_rel="backend/internal", scan=True)
                initializer.init_project(root, project_name="PolyMono", workspace="ai-service", code_root_rel="ai-service/app", scan=True)

            # Full Monorepo check passes
            rc, out = run_check(root)
            self.assertEqual(rc, 0, out)
            self.assertIn("3 workspace(s), 5 file(s) 1:1 matched, 2 import edge(s) verified", out)

            # Single workspace check passes
            rc_fe, out_fe = run_check(root, workspace_filter="frontend")
            self.assertEqual(rc_fe, 0, out_fe)
            self.assertIn("1 workspace(s), 2 file(s) 1:1 matched", out_fe)

            # Escaped code outside all 3 workspaces is still caught
            (root / "rogue.py").write_text("x = 1\n", encoding="utf-8")
            rc_esc, out_esc = run_check(root)
            self.assertEqual(rc_esc, 1)
            self.assertIn("[ESCAPED CODE OUTSIDE CODE_ROOT] rogue.py", out_esc)

    def test_large_codebase_performance_o1_index(self) -> None:
        """Synthesize 1,000 modules with 2,000 imports and verify O(1) index runs quickly."""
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
            # 10 domains x 100 modules = 1,000 modules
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
                    (skill_root / f"{mod}.md").write_text(f"# {mod}\n", encoding="utf-8")
                    (code_root / f"{mod}.py").write_text("\n".join(imports_code) + "\nVAL = 1\n", encoding="utf-8")
                    deps_lines.append(f"  {mod}:")
                    deps_lines.append(f"    depends_on: [{', '.join(deps)}]")
            deps_lines.append("```")
            (skill_root / "SKILL.md").write_text("\n".join(deps_lines) + "\n", encoding="utf-8")

            t0 = time.perf_counter()
            rc, out = run_check(root)
            elapsed = time.perf_counter() - t0
            self.assertEqual(rc, 0, out)
            self.assertIn("1000 file(s) 1:1 matched, 1890 import edge(s) verified", out)
            self.assertLess(elapsed, 3.0, f"1,000-module check took too long: {elapsed:.2f}s")

    def test_reverse_legacy_codebase_audit_symbols_cycles_and_progress(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for d in ("core", "svc", "api", "misc"):
                (root / "src" / d).mkdir(parents=True)

            # Core hub module (depended on by 2 modules)
            (root / "src" / "core" / "db.py").write_text(
                '"""Database connection helper."""\nclass Database:\n    pass\ndef get_conn():\n    return Database()\n',
                encoding="utf-8",
            )
            # Circular dependency: svc/a <-> svc/b, both depend on core/db
            (root / "src" / "svc" / "a.py").write_text(
                "from core.db import get_conn\nfrom svc.b import helper_b\ndef run_a():\n    return helper_b()\n",
                encoding="utf-8",
            )
            (root / "src" / "svc" / "b.py").write_text(
                "from core.db import get_conn\nfrom svc.a import run_a\ndef helper_b():\n    return 1\n",
                encoding="utf-8",
            )
            # Entry point (TypeScript)
            (root / "src" / "api" / "handler.ts").write_text(
                "import { run_a } from '../svc/a';\nexport function handleRequest() { return run_a(); }\n",
                encoding="utf-8",
            )
            # Isolated module
            (root / "src" / "misc" / "orphan.py").write_text("def unused():\n    return 0\n", encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc_rev = reverser.reverse_project(root, project_name="LegacyCRM", code_root_rel="src")
            self.assertEqual(rc_rev, 0)
            rev_out = buf.getvalue()
            self.assertIn("Files reversed : 5", rev_out)
            self.assertIn("Cycles found   : 1", rev_out)

            # Check generated SKILL.md audit report
            skill_text = (root / ".meta-skill" / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("循环依赖**：1 处", skill_text)
            self.assertIn("svc/a -> svc/b -> svc/a", skill_text)
            self.assertIn("`core/db`（被 2 处依赖）", skill_text)
            self.assertIn("`api/handler`", skill_text)
            self.assertIn("`misc/orphan`", skill_text)

            # Check leaf .md static symbols & used_by
            db_md = (root / ".meta-skill" / "core" / "db.md").read_text(encoding="utf-8")
            self.assertIn("`class Database`", db_md)
            self.assertIn("`def get_conn()`", db_md)
            self.assertIn("Database connection helper.", db_md)
            self.assertIn("`svc/a`、`svc/b`", db_md)

            # Progress tracking before and after enriching 1 module
            pbuf1 = io.StringIO()
            with redirect_stdout(pbuf1):
                reverser.report_progress(root)
            self.assertIn("0/5 module(s) enriched, 5 pending", pbuf1.getvalue())

            (root / ".meta-skill" / "core" / "db.md").write_text(
                db_md.replace("[AUTO-SCANNED]", "[VERIFIED]").replace(reverser.TODO_MARKER, ""),
                encoding="utf-8",
            )
            pbuf2 = io.StringIO()
            with redirect_stdout(pbuf2):
                reverser.report_progress(root)
            self.assertIn("1/5 module(s) enriched, 4 pending", pbuf2.getvalue())

            # Reversed project MUST immediately pass strict metaskill_check!
            rc_chk, out_chk = run_check(root)
            self.assertEqual(rc_chk, 0, out_chk)
            self.assertIn("5 file(s) 1:1 matched, 5 import edge(s) verified", out_chk)


if __name__ == "__main__":
    unittest.main()
