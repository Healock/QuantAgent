# 后端

## API 挂载

`quantagent/api/core.py` 挂载：

- `/api/plugins`
- `/api/sys`
- `/api/bots`
- `/api/adapters`
- `/api/sys/config`
- `/api/market`
- `/api/analysis`
- `/api/strategies`
- `/api/models`
- `/api/news`
- `/api/strategy-sdk`
- `/api/data-sources`

## 后台服务

`ResultBridge`：

- 消费 `qc:results:{bot_id}`。
- 记录 Bot 事件。
- 将 simulation signal 写入 paper trade。
- 记录 token usage。
- error 时更新 Bot 状态。

`CryptoMarketDataService`：

- 轮询运行中的 simulation Bot。
- 根据 active strategy 解析 symbols。
- 从 mock 或 CCXT 获取 candles。
- 评估 JSON DSL 或 Python 策略触发器。
- 将 tick 投递到 `qc:tasks:{bot_id}`。

## Runtime Schema

当前 `run.py` 里仍有 `ALTER TABLE` 和 `CREATE TABLE IF NOT EXISTS` 兼容 SQL。它适合早期开发，但生产应迁移到 Aerich，避免启动过程隐式改表。
