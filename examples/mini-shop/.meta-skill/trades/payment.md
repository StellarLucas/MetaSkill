---
id: trades/payment
code_dir: src/trades
files: [payment.py]
depends_on: [trades/order, system/config]
used_by: []
exports: [pay_order]
status: verified
summary: "针对已有订单执行支付"
---

# trades/payment

- 职责：针对已有订单执行支付。
- 边界：依赖 `trades/order`、`system/config`，严禁直接修改用户资料。
