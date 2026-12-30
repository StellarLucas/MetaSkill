---
id: user/auth
code_dir: src/user
files: [auth.py]
depends_on: [system/config]
used_by: [trades/order, user/profile]
exports: [verify_token]
status: verified
summary: "用户身份令牌校验"
---

# user/auth

- 职责：校验用户令牌并返回用户 ID。
- 边界：仅依赖 `system/config`，禁止读写订单或支付数据。
