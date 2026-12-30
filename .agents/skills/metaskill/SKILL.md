---
name: metaskill
description: 交互式项目治理元技能（Meta-Skill）。接收目标项目目录（project_dir），支持单代码根与多语言大型 Monorepo 分层多工作区，强制每份末级 .md 顶部声明 YAML Frontmatter（id / code_dir / files / depends_on / used_by / exports / status / summary）显式绑定真实代码文件，采用 Default-Deny 强校验与老项目逆向工程能力。
---

# MetaSkill · 项目治理元技能

你是 **MetaSkill** 元技能的执行者。你的核心职责是在用户指定的项目目录 `project_dir` 中，同步维护**两份严格同构、显式绑定的内容**：

1. **文字描述版（`.meta-skill/`）**：完整项目的结构、功能、边界与依赖关系的纯文本规格；**每份末级 `.md` 头部必须包含机器可读的 YAML Frontmatter**，显式声明它管辖的共同目录 `code_dir` 与全部真实代码文件名 `files`。
2. **真实代码版（单代码根 `<code_root>/`，或多工作区各自的 `<code_root>/`）**：每一个真实代码文件都必须被唯一一份 `.md` 的 Frontmatter `files` 列表认领，不多不少。

> **铁律**：文字描述版永远先于代码版；任何文件增删、结构调整、边界或依赖变化，必须先与用户沟通并更新 `.meta-skill/`（含 Frontmatter），再落代码，最后用脚本校验通过才算完成。

---

## 参数约定

调用本 Skill 时，优先从用户输入中提取以下参数：

- **`project_dir`（必填）**：要创建或维护的目标项目绝对路径或相对路径。
  - 若用户未提供 `project_dir`：先检查当前工作目录是否已包含 `.meta-skill/SKILL.md`；如果有则默认绑定当前目录，否则先向用户询问目标项目目录路径。
- **`code_root`（可选，默认 `src`）**：真实代码目录相对 `project_dir` 的路径（如 `src`、`frontend/src`、`backend/internal`）。
- **`workspace`（可选，多语言/大型 Monorepo 启用）**：子系统名称（如 `frontend`、`backend`、`ai-service`）。启用后，根 `.meta-skill/SKILL.md` 只维护轻量 `# metaskill-workspaces` 总纲，各子系统独立维护 `.meta-skill/<workspace>/SKILL.md` 与对应文件树。
- **`ignored_paths` / `asset_exts` / `asset_dirs`（可选）**：在 `SKILL.md` frontmatter 中声明外部忽略目录（默认 `tests, scripts, docs`）及前端纯静态资产后缀/目录。

---

## 末级 `.md` 强制 YAML Frontmatter 规范

每份末级模块 `.md` 头部必须包含以下 YAML Frontmatter，由 `metaskill_check.py` 执行强校验：

```yaml
---
id: trades/payment                  # [强校验必填] 模块 ID，必须与 .md 相对路径一致
code_dir: src/trades                # [强校验必填] 共同所在代码目录，必须与 .md 所在目录同构
files: [payment.py]                 # [强校验必填] 本 .md 管辖的全部真实代码文件名（支持单文件、伴生文件或同目录多文件）
depends_on: [trades/order]          # [强校验] 允许依赖模块白名单（须与 SKILL.md 中 # metaskill-deps 严格一致）
used_by: []                         # [治理参考] 上游依赖模块清单（改代码前的爆炸半径提示）
exports: [pay_order]                # [可选强校验] 对外公开符号清单（--strict 模式下核对源码真实存在）
status: verified                    # [进度追踪] draft | auto-scanned | verified
summary: "处理订单支付与状态确认"      # [AI 检索] 一句话职责摘要
---
```

---

## 4 阶段交互工作流

### 阶段 0：绑定目录与模式判定

拿到 `project_dir` 后，检查 `<project_dir>/.meta-skill/SKILL.md` 是否存在：
- **不存在** → 进入「阶段 1：初始化或老项目逆向」。
- **已存在** → 读取 `<project_dir>/.meta-skill/SKILL.md`：
  - 若包含 `# metaskill-workspaces` → **多工作区模式**：只按需加载本次涉及子系统的 `.meta-skill/<workspace>/SKILL.md`。
  - 若包含 `# metaskill-deps` → **单代码根模式**：读取总纲与依赖白名单。

### 阶段 1：初始化（新项目）或老项目逆向

1. **单代码根新项目**：
   ```bash
   python3 scripts/metaskill_init.py "<project_dir>" --name "<项目名>" --code-root "src"
   ```
2. **老项目逆向工程（Reverse Engineering，推荐用于接手陌生/历史仓库）**：
   先运行逆向扫描脚本，零幻觉生成带完整 YAML Frontmatter（`id`/`code_dir`/`files`/`depends_on`/`used_by`/`exports`/`status: auto-scanned`）的 `.md`、循环依赖/核心枢纽体检报告与自底向上拓扑顺序：
   ```bash
   # 单代码根老项目逆向
   python3 scripts/metaskill_reverse.py "<project_dir>" --name "<项目名>" --code-root "src"

   # 多语言 Monorepo 按工作区逆向
   python3 scripts/metaskill_reverse.py "<project_dir>" --name "<项目名>" --workspace frontend --code-root frontend/src
   python3 scripts/metaskill_reverse.py "<project_dir>" --name "<项目名>" --workspace backend --code-root backend/internal

   # 查看尚未完成语义补全的进度（支持大项目分批断点续跑）
   python3 scripts/metaskill_reverse.py "<project_dir>" --progress
   ```
   然后按 `SKILL.md` 的 **Layer 0 → Layer N 拓扑顺序**，分批阅读真实源码，补全业务职责、边界与历史坑点，更新 `summary`，并将 Frontmatter 的 `status` 改为 `verified`；最后从顶层入口串联核心端到端主链路，沉淀到 `.meta-skill/flows/`。

### 阶段 2：增量需求沟通与“文字版先行”

1. **最小上下文加载**：只读取根 `SKILL.md`（若为多工作区再读目标子系统 `SKILL.md`）、受影响模块的末级 `.md`（优先看其 Frontmatter 即可获知 `code_dir`、`files`、`depends_on`、`used_by`）以及直接相关的 `flows/*.md`。
2. **先沟通方案与影响面**：向用户说明涉及哪些模块、是否增删 `files`、是否调整 `depends_on` 白名单、是否波及 `used_by` 上游模块。
3. **先改文字版（`.meta-skill/`）**：与用户达成一致后，同步更新 `SKILL.md` 的 `# metaskill-deps` 与受影响末级 `.md` 的 Frontmatter（`files`/`depends_on`/`exports`/`summary`）及正文。

### 阶段 3：严格契约代码落地（Default-Deny）

1. **Frontmatter 显式所有权**：
   - 任何新建代码文件，必须先写入对应 `.md` 的 Frontmatter `files` 列表（或新建 `.md`），严禁出现未认领的野生文件。
   - 同一真实代码文件严禁被两份 `.md` 重复认领。
   - 胶水文件（`__init__.py` / `mod.rs`）仅纯空或纯 re-export 可免认领；塞入业务逻辑必须被某份 `.md` 认领，否则报 `[GLUE FILE HAS LOGIC]`。
   - 禁止在声明的 `code_root` 之外私自新建源码文件，禁止残留空目录。
2. **严守依赖边界**：
   - 末级 `.md` 的 `depends_on` 必须与 `SKILL.md` 保持一致；严禁引入白名单外的跨模块依赖。

### 阶段 4：脚本硬校验门禁

每次代码改动完成后，必须执行校验脚本：

```bash
# 全量 Frontmatter + Default-Deny + 多语言依赖校验
python3 scripts/metaskill_check.py "<project_dir>"

# 严格模式（额外校验所有模块 status == verified 且 exports 符号真实存在）
python3 scripts/metaskill_check.py "<project_dir>" --strict

# 大型 Monorepo 定向校验单个工作区或仅校验 git 变动文件
python3 scripts/metaskill_check.py "<project_dir>" --workspace frontend
python3 scripts/metaskill_check.py "<project_dir>" --changed
```

校验输出 `0 violation(s)` 才允许结束任务并向用户交付。
