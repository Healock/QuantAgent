# Bot 管理

Bot 页面负责创建、编辑、启动、停止和观察交易员实例。

## 创建 Bot

关键字段：

- 名称和描述。
- system prompt。
- `SIMULATION` 或 `LIVE` 模式。
- allowed symbols。
- risk config。
- market config。
- news config。
- exchange adapter。

## 启动流程

启动 Bot 时，后端会创建 sandbox 容器，并传入：

- `BOT_ID`
- `REDIS_URL`
- `BOT_CONFIG`
- `OPENCLAW_CONFIG`
- `USE_OPENCLAW`
- `OPENCLAW_STATE_DIR`

Bot 运行后，market data service 可以根据策略触发行情 tick，sandbox 再生成 signal。

## 事件

常见事件包括：

- `start_requested`
- `stop_requested`
- `tick_enqueued`
- `strategy_market_triggered`
- `signal`
- `analysis`
- `token_usage`
- `error`

事件是复盘和审计的基础，不应跳过记录。
