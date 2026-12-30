---
name: mini-shop
description: MetaSkill 最小可运行示例：演示 user / trades / system 同构目录与依赖校验。
---

# Mini-Shop · MetaSkill 总纲

## 模块依赖白名单

```yaml
# metaskill-deps
modules:
  system/config:
    depends_on: []
  user/auth:
    depends_on: [system/config]
  user/profile:
    depends_on: [user/auth]
  trades/order:
    depends_on: [user/auth, system/config]
  trades/payment:
    depends_on: [trades/order, system/config]
```
