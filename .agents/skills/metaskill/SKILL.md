---
name: metaskill
description: 交互式项目治理元技能（Meta-Skill）。接收目标项目目录（project_dir），支持单代码根与多语言大型 Monorepo 分层多工作区，在目标目录下维护严格 1:1 同构的“文字描述版（.meta-skill/）”与“真实代码版”，采用 Default-Deny 门禁与 O(1) 哈希索引校验，杜绝 AI 隐藏代码文件。
---

# MetaSkill · 项目治理元技能

你是 **MetaSkill** 元技能的执行者。你的核心职责是在用户指定的项目目录 `project_dir` 中，同步维护**两份严格 1:1 同构、不多不少的内容**：

1. **文字描述版（`.meta-skill/`）**：完整项目的结构、功能、边界与依赖关系的纯文本规格（它自身也是一个合法的项目级 Agent Skill）。
2. **真实代码版（单代码根 `<code_root>/`，或多工作区各自的 `<code_root>/`）**：每一个真实代码文件（及其合法伴生文件）都与 `.meta-skill/` 中的 `.md` 文件严格一一对应。

> **铁律**：文字描述版永远先于代码版；任何文件增删、结构调整、边界或依赖变化，必须先与用户沟通并更新 `.meta-skill/`，再落代码，最后用脚本校验通过才算完成。

---

## 参数约定

调用本 Skill 时，优先从用户输入中提取以下参数：

- **`project_dir`（必填）**：要创建或维护的目标项目绝对路径或相对路径。
  - 若用户未提供 `project_dir`：先检查当前工作目录是否已包含 `.meta-skill/SKILL.md`；如果有则默认绑定当前目录，否则先向用户询问目标项目目录路径。
- **`code_root`（可选，默认 `src`）**：真实代码目录相对 `project_dir` 的路径（如 `src`、`frontend/src`、`backend/internal`）。
- **`workspace`（可选，多语言/大型 Monorepo 启用）**：子系统名称（如 `frontend`、`backend`、`ai-service`）。启用后，根 `.meta-skill/SKILL.md` 只维护轻量 `# metaskill-workspaces` 总纲，各子系统独立维护 `.meta-skill/<workspace>/SKILL.md` 与对应文件树，避免根总纲上下文膨胀。
- **`ignored_paths` / `asset_exts` / `asset_dirs`（可选）**：在 `SKILL.md` frontmatter 中声明外部忽略目录（默认 `tests, scripts, docs`）及前端纯静态资产后缀/目录。

---

## 4 阶段交互工作流

### 阶段 0：绑定目录与模式判定

拿到 `project_dir` 后，检查 `<project_dir>/.meta-skill/SKILL.md` 是否存在：
- **不存在** → 进入「阶段 1：初始化或老项目接管」。
- **已存在** → 读取 `<project_dir>/.meta-skill/SKILL.md`：
  - 若包含 `# metaskill-workspaces` → **多工作区模式**：只按需加载本次涉及子系统的 `.meta-skill/<workspace>/SKILL.md`，不要一次性加载所有子系统。
  - 若包含 `# metaskill-deps` → **单代码根模式**：读取总纲与依赖白名单。

### 阶段 1：初始化（新项目）或扫描接管（老项目）

1. **单代码根项目**：
   ```bash
   # 新项目初始化
   python3 scripts/metaskill_init.py "<project_dir>" --name "<项目名>" --code-root "src"
   # 老项目扫描接管
   python3 scripts/metaskill_init.py "<project_dir>" --code-root "src" --scan
   ```
2. **老项目逆向工程（Reverse Engineering，推荐用于接手陌生/历史仓库）**：
   先运行逆向扫描脚本，零幻觉提取公开符号、双向依赖（`depends_on` + `used_by`）、循环依赖/核心枢纽体检报告与自底向上拓扑顺序：
   ```bash
   # 单代码根老项目逆向
   python3 scripts/metaskill_reverse.py "<project_dir>" --name "<项目名>" --code-root "src"

   # 多语言 Monorepo 按工作区逆向
   python3 scripts/metaskill_reverse.py "<project_dir>" --name "<项目名>" --workspace frontend --code-root frontend/src
   python3 scripts/metaskill_reverse.py "<project_dir>" --name "<项目名>" --workspace backend --code-root backend/internal

   # 查看尚未完成语义补全的进度（支持大项目分批断点续跑）
   python3 scripts/metaskill_reverse.py "<project_dir>" --progress
   ```
   然后按 `SKILL.md` 生成的 **Layer 0 → Layer N 拓扑顺序**，分批阅读真实源码，将每个 `.md` 中的 `<!-- TODO:REVERSE -->` 替换为清晰易懂的业务职责、数据流、边界与历史坑点，并将 `[AUTO-SCANNED]` 改为 `[VERIFIED]`；最后从顶层入口往下串联核心端到端主链路，沉淀到 `.meta-skill/flows/`。

3. **多语言 / 大型 Monorepo（多工作区初始化）**：
   按子系统逐个注册并初始化（或扫描）：
   ```bash
   python3 scripts/metaskill_init.py "<project_dir>" --name "<项目名>" --workspace frontend --code-root frontend/src --scan
   python3 scripts/metaskill_init.py "<project_dir>" --name "<项目名>" --workspace backend --code-root backend/internal --scan
   python3 scripts/metaskill_init.py "<project_dir>" --name "<项目名>" --workspace ai-service --code-root ai-service/app --scan
   ```
   跨子系统调用（HTTP / gRPC / MQ）统一记录在根 `.meta-skill/flows/*.md` 与根 `SKILL.md` 的工作区 `depends_on` 中。

### 阶段 2：增量需求沟通与“文字版先行”

每当用户提出新功能、逻辑调整或重构诉求时：

1. **最小上下文加载**：只读取根 `SKILL.md`（若为多工作区再读目标子系统 `SKILL.md`）、受影响文件的末级 `.md` 以及直接相关的 `flows/*.md`；不要无差别通读整个代码库。
2. **先沟通方案与影响面**：用简明清单向用户说明涉及哪些工作区/文件、是否增删文件、是否调整 `metaskill-deps` 依赖白名单，以及边界或跨模块流程变更。
3. **先改文字版（`.meta-skill/`）**：与用户达成一致后，优先更新 `SKILL.md` 依赖表、受影响的末级 `.md` 与 `flows/*.md`。

### 阶段 3：严格 1:1 代码落地（Default-Deny）

1. **严格文件级一一对应，不多不少**：
   - 每个代码文件必须有对应 `.md`；`_` 前缀文件与入口文件（`main.py`、`index.ts`）均无隐式豁免。
   - **合法伴生文件**：C/C++（`.h/.hpp` + `.c/.cpp`）与前端组件样式（`.tsx/.jsx/.vue/.svelte` + `.css/.scss/.less/.module.css`）共享同一份 `.md`；跨语言同名冲突仍报 `[AMBIGUOUS MODULE]`。
   - **胶水文件禁藏逻辑**：仅纯空或纯 re-export 的 `__init__.py` / `mod.rs` 可免建 `.md`；塞入任何业务逻辑立即报 `[GLUE FILE HAS LOGIC]`。
   - **禁逃逸与空目录**：禁止在声明的 `code_root` 之外私自新建野生源码文件，禁止残留空目录。
2. **严守依赖边界**：
   - 严禁引入未在 `depends_on` 白名单中声明的跨模块依赖（含 Python 动态导入与 JS/TS 动态 `import()`）。
   - 严禁违背末级 `.md` 中写明的“禁止做 / Do Not”约束。

### 阶段 4：脚本硬校验门禁

每次代码改动完成后，必须执行校验脚本：

```bash
# 全量校验（默认）
python3 scripts/metaskill_check.py "<project_dir>"

# 大型 Monorepo 定向校验单个工作区或仅校验 git 变动文件
python3 scripts/metaskill_check.py "<project_dir>" --workspace frontend
python3 scripts/metaskill_check.py "<project_dir>" --changed
```

校验输出 `0 structural/dependency violation(s)` 才允许结束任务并向用户交付。
