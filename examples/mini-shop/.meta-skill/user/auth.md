# user/auth

- 职责：校验用户令牌并返回 user_id。
- 边界：只依赖 `system/config`，不触碰订单和支付数据。
