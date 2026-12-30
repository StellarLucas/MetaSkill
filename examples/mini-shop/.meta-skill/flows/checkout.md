# 跨模块流程：用户下单与支付

- **涉及模块**：`user/auth` → `trades/order` → `trades/payment`
1. `user/auth` 校验登录态。
2. `trades/order` 创建待支付订单。
3. `trades/payment` 执行支付并返回结果，不直接篡改用户资料。
