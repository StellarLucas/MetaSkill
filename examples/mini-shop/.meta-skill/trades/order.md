---
id: trades/order
code_dir: src/trades
files: [order.py]
depends_on: [user/auth, system/config]
used_by: [trades/payment]
exports: [create_order]
status: verified
summary: "创建待支付订单并校验金额上限"
---

# trades/order

- 职责：鉴权后创建待支付订单并校验金额合法性。
- 边界：依赖 `user/auth`、`system/config`，禁止直接发起扣款。
