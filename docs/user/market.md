# 行情页面

行情页面展示 candles、交易标记、信号标记、保护单标记和 Bot 运行区间。

## Candles

`GET /api/market/candles` 支持：

- symbol。
- timeframe。
- exchange。
- source。
- data_source_id。
- scenario 与 seed。
- limit。
- from/to 时间窗口。

如果数据不足，接口会尝试从 CCXT 或 mock provider 拉取/生成 candles。

## Overlays

`GET /api/market/overlays` 返回：

- signal markers。
- paper trade markers。
- live protective order markers。
- live fill markers。
- runtime bands。

这些覆盖物用于在图表上同时观察策略信号、模拟成交、实盘保护单和 Bot 运行时间。

## Mock 控制

- `POST /api/market/mock/reset`
- `POST /api/market/mock/advance`

manual advance 可以推进 mock 行情，并触发策略信号，用于可重复测试。
