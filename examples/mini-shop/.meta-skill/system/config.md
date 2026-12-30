---
id: system/config
code_dir: src/system
files: [config.py]
depends_on: []
used_by: [trades/order, trades/payment, user/auth]
exports: [DEFAULT_CURRENCY, MAX_ORDER_AMOUNT]
status: verified
summary: "系统全局只读配置项（币种与订单限额）"
---

# system/config

- 职责：提供全局只读配置项（默认币种、最大订单金额）。
- 边界：零外部业务依赖，禁止写入运行时业务状态。
