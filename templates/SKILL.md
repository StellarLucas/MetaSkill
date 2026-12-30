---
name: my-meta-skill
description: 项目级 MetaSkill 总纲（文字描述版）。定义目录同构规则、模块职责与依赖白名单。
code_root: src
skill_root: .meta-skill
---

# 项目名称 · MetaSkill 总纲

## 1. 项目目标与非目标
- **目标**：用 2–3 句话说明系统解决什么问题。
- **非目标**：明确本阶段不做什么，防止 AI 过度设计。

## 2. 目录同构规则
- `src/`（或 frontmatter 中声明的 `code_root`）下的业务目录和末级功能模块必须与 `.meta-skill/` 一一对应。
- 任何增量需求或逻辑调整，必须先修改本文件与对应末级 Skill 文件（文字描述版），确认后再改代码。
- 跨模块完整业务流写在 `.meta-skill/flows/` 下，不散落在单模块里。

## 3. 模块依赖白名单（机器可读，供 metaskill_check.py 校验）

```yaml
# metaskill-deps
modules:
  user/auth:
    depends_on: [system/config]
  user/profile:
    depends_on: [user/auth]
  trades/order:
    depends_on: [user/auth, system/config]
  trades/payment:
    depends_on: [trades/order, system/config]
  system/config:
    depends_on: []
```
