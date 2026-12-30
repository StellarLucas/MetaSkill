# MetaSkill

**MetaSkill 本身就是一个 Agent Skill：传入目标项目目录 `project_dir`，由它陪你增量沟通需求、维护“完整项目的文字描述版（`.meta-skill/`）”，并与“真实代码目录”保持严格 1:1 文件级同构映射，不多不少——同时原生支持单代码根项目与多语言大型 Monorepo。**

> **核心一句话**：元 Skill 管流程，文字版先行，文件级严格 1:1（Default-Deny 防藏代码），分层多工作区 + $O(1)$ 哈希索引扛住多语言大代码量。

---

## 为什么提出 MetaSkill

在 Vibe Coding（AI 辅助编程）实践中，AI 写代码的速度很快，但工程交付里有一个绕不开的痛点：**代码写得越快，人越看不懂，AI 也越容易改乱、乱建文件。**

没有硬约束的 Vibe Coding，通常会很快陷入三个问题：

1. **人眼失明**：AI 几轮对话改完几十个文件后，程序员很难一眼知道某个业务功能到底落在哪个代码文件里、谁在改什么数据。
2. **上下文爆炸与藏代码**：AI 改功能时容易顺手改坏无关模块，或者偷偷新建 `_helper.py`、往 `__init__.py` 塞逻辑，甚至在 `src/` 外面建野生脚本绕过监管。
3. **文档与代码两张皮**：传统需求文档按“需求 / 设计 / 测试”组织，代码按“业务模块”组织，项目跑过三天后，文档就和真实代码彻底脱节。

**MetaSkill 的解法很直接：用 MetaSkill 这个 Agent Skill 接管目标项目目录，同步维护文字描述版 `.meta-skill/` 与真实代码目录的严格 1:1 映射，并用 Default-Deny 校验脚本封死所有藏代码的逃生通道。**

---

## 核心架构：单根与多语言大型 Monorepo 双模式

### 1. 单代码根模式（中小项目）

```text
<project_dir>/
├── .meta-skill/        <── 严格 1:1 文件镜像 ──>   src/
│   ├── SKILL.md        (项目总纲 + 依赖白名单)       │
│   ├── flows/          (跨模块业务链路)             │
│   ├── user/                                      ├── user/
│   │   ├── auth.md                                │   ├── auth.py
│   │   └── profile.md                             │   └── profile.py
│   └── trades/                                    └── trades/
│       └── order.md                                   └── order.py
```

### 2. 分层多工作区模式（多语言 + 上千文件大型项目）

当项目由多组编程语言构成且代码量很大时，采用**分层 `SKILL.md`**，彻底避免根总纲上下文膨胀：

```text
<project_dir>/
├── .meta-skill/
│   ├── SKILL.md                 ← 极轻量总纲（仅声明 # metaskill-workspaces 与跨子系统边界）
│   ├── flows/                   ← 跨语言/跨子系统业务链路（HTTP / gRPC / MQ 契约）
│   ├── frontend/                <── 1:1 ──>  frontend/src/   (Vue / React / TS)
│   │   └── SKILL.md             ← 仅维护前端内部依赖白名单
│   ├── backend/                 <── 1:1 ──>  backend/internal/ (Go / Java / Rust)
│   │   └── SKILL.md             ← 仅维护后端内部依赖白名单
│   └── ai-service/              <── 1:1 ──>  ai-service/app/  (Python)
│       └── SKILL.md             ← 仅维护 AI 服务内部依赖白名单
```

### 3. Default-Deny 防 AI 藏代码与伴生文件机制

- **全文件纳管**：`<code_root>/` 下任何非构建垃圾文件都必须有对应 `.md`，不再自动豁免 `_` 前缀或入口文件（`main.py`/`index.ts`）。
- **胶水文件防塞逻辑**：`__init__.py`（AST 校验）和 `mod.rs` 仅在为空或纯 re-export 时免建 `.md`；塞入任何业务逻辑直接报 `[GLUE FILE HAS LOGIC]`。
- **合法伴生文件**：C/C++（`.h/.hpp` + `.c/.cpp`）与前端组件样式（`.tsx/.jsx/.vue/.svelte` + `.css/.scss/.less/.module.css`）共享同一份 `.md`；跨语言同名冲突仍报 `[AMBIGUOUS MODULE]`。纯静态媒体资源可通过 `SKILL.md` frontmatter 的 `asset_exts` / `asset_dirs` 声明。
- **防逃逸与空目录**：拦截所有落在声明 `code_root` 与 `ignored_paths` 之外的野生源码文件（`[ESCAPED CODE OUTSIDE CODE_ROOT]`）及空目录（`[EMPTY DIR]`）。

### 4. 主流多语言支持与高性能（零第三方依赖）

- **依赖解析覆盖**：Python（标准库 `ast.parse()`，零注释误报且拦截 `importlib.import_module` / `__import__`）、JS/TS/Vue/Svelte（含 `@/`、`~/` 别名与动态 `import()`）、Go、Rust、Java/Kotlin、C/C++、C#、PHP、Ruby、Swift。
- **$O(1)$ 哈希索引 + 增量校验**：`ModuleIndex` 以路径深度常数级复杂度匹配导入边，千级模块校验不到 1 秒；大型仓库同时支持 `--workspace <name>` 定向校验与 `--changed`（仅校验 `git` 改动文件）。

---

## 快速体验

### 1. 校验内置可运行示例

```bash
python3 scripts/metaskill_check.py examples/mini-shop
```

输出：

```text
MetaSkill check passed: 5 file(s) 1:1 matched, 6 import edge(s) verified, 0 structural/dependency violation(s).
```

### 2. 初始化新项目、老项目逆向或多语言 Monorepo

```bash
# 单代码根：初始化新项目
python3 scripts/metaskill_init.py /path/to/app --name "MyApp" --code-root src

# 老项目逆向：提取公开符号、双向依赖（depends_on/used_by）、循环依赖/枢纽体检与拓扑阅读顺序
python3 scripts/metaskill_reverse.py /path/to/legacy-repo --name "LegacyApp" --code-root src
python3 scripts/metaskill_reverse.py /path/to/legacy-repo --progress

# 多语言 Monorepo：按工作区逐个注册并逆向
python3 scripts/metaskill_reverse.py /path/to/mono --name "MonoPlatform" --workspace frontend --code-root frontend/src
python3 scripts/metaskill_reverse.py /path/to/mono --name "MonoPlatform" --workspace backend --code-root backend/internal
python3 scripts/metaskill_reverse.py /path/to/mono --name "MonoPlatform" --workspace ai-service --code-root ai-service/app

# 全量校验 / 单工作区校验 / 仅校验 git 变动文件
python3 scripts/metaskill_check.py /path/to/mono
python3 scripts/metaskill_check.py /path/to/mono --workspace frontend
python3 scripts/metaskill_check.py /path/to/mono --changed
```

### 3. 运行自动化测试（含老项目逆向与千级模块性能压测）

```bash
python3 -m unittest discover -s tests -v
```

---

## 仓库目录说明

- `.agents/skills/metaskill/SKILL.md`：MetaSkill 元技能本体，供 Coding Agent 加载执行。
- `scripts/metaskill_init.py`：零依赖单根/多工作区初始化与 `--scan` 扫描脚本。
- `scripts/metaskill_reverse.py`：零依赖老项目逆向脚本（公开符号提取、双向依赖 `used_by`、循环依赖与枢纽体检、自底向上拓扑排序、断点续跑 `--progress`）。
- `scripts/metaskill_check.py`：零依赖严格 1:1（Default-Deny）、多工作区与 $O(1)$ 多语言依赖校验脚本。
- `templates/`：起步三件套模板（`SKILL.md`、`module.md`、`flow.md`）。
- `examples/mini-shop/`：包含 `.meta-skill/` 与 `src/` 的最小可运行同构示例。
- `tests/test_metaskill.py`：覆盖正向、防藏代码、老项目逆向、多工作区 Monorepo、伴生文件、主流多语言与千级模块性能的自动化测试。
