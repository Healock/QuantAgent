# 数据库

## ORM

项目使用 Tortoise ORM，配置位于 `quantagent/core/tortoise_config.py`。

## 主要模型

- `BotInstance`
- `BotEventLog`
- `BotStrategy`
- `BotStrategyVersion`
- `BacktestRun`
- `BacktestTrade`
- `TradeLog`
- `MarketCandle`
- `MarketDataSource`
- `NewsProfile`
- `NewsEvent`
- `ModelProvider`
- `ModelScene`
- `ModelGroup`
- `ExchangeAdapter`
- `LiveOrderIntent`
- `LiveOrder`
- `LiveFill`
- `ExecutionAuditEvent`

## 迁移状态

`pyproject.toml` 已配置 Aerich，但当前 `run.py` 仍执行 runtime schema compatibility SQL。短期可以保证旧库启动，长期应把这些 SQL 收敛成迁移文件。

## 生产约束

- 实盘订单、成交、仓位和审计表不能破坏性迁移。
- 迁移前必须备份。
- 新版本应用启动前应先执行迁移。
- 不要依赖 `generate_schemas=True` 管理生产表结构。
