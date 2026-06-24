# 市场数据

市场数据由 `CryptoMarketDataService` 和相关 API 管理。

## Provider

- `ccxt`：从交易所拉取 OHLCV。
- `mock`：生成 deterministic candles 和连续 mock candles。

## Mock Scenarios

mock scenarios 用于可重复测试。配置项包括：

- scenario。
- seed。
- symbol。
- timeframe。
- candle limit。

manual advance 会推进 cursor，并可触发策略信号与 mock news。

## Candles

K 线写入 `market_candles`，唯一维度是 exchange、symbol、timeframe、timestamp。

## Trigger

market data service 对 active simulation strategy 评估：

- JSON DSL 策略：内置 MACD/EMA/RSI/drift 逻辑。
- Python 策略：调用 `execute_python_signal` 或 `execute_python_signal_window`。
