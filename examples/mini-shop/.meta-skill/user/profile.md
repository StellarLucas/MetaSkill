---
id: user/profile
code_dir: src/user
files: [profile.py]
depends_on: [user/auth]
used_by: []
exports: [get_profile]
status: verified
summary: "用户基础资料查询"
---

# user/profile

- 职责：根据已鉴权用户返回基础资料。
- 边界：仅依赖 `user/auth`，禁止访问交易模块。
