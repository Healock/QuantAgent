# 核心概念

## Bot

Bot 是 QuantAgent 中的交易员实例。它包含系统提示词、交易模式、允许交易的 symbols、风险配置、市场数据配置、新闻配置和实盘门禁状态。

## Strategy

策略有两类来源：

- JSON DSL 模板策略，主要用于早期 MVP。
- Python 策略源码，经过 `quantagent_strategy.runner` 校验、回测和信号执行。

策略支持版本、恢复、克隆、归档和 backtest matrix。

## Market Data

市场数据来自两类 provider：

- `ccxt`：真实交易所 K 线。
- `mock`：确定性 mock scenarios，用于可重复模拟和演示。

K 线写入 `market_candles`，前端行情图、策略回测和 market trigger 都可复用。

## Paper 与 Live

Paper trading 不触达真实交易所。Live trading 必须经过实盘门禁，包括交易所适配器资格、测试网验证、模拟历史验证、策略回测和 emergency stop。

## Result Bridge

Bot sandbox 通过 Redis 结果队列上报 signal、analysis、reflection、token usage 和 error。`ResultBridge` 负责消费结果、写事件、记录模拟交易和 token 使用量。
