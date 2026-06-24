# 安全

## 凭据

- 不提交 `.env`、API key、交易所密钥和 OpenClaw 凭据。
- 交易所 adapter secret 必须加密存储。
- 前端只能看到 masked secret。

## 实盘

实盘功能必须默认关闭，并受 emergency stop、force paper trade、adapter eligibility、testnet verification 和 paper history 约束。

## 容器

Bot sandbox 和 strategy runner 应限制网络、CPU、内存和文件系统写入范围。

## 数据库

生产环境应使用 Aerich 迁移，不应依赖 `run.py` 的 runtime schema compatibility SQL。
