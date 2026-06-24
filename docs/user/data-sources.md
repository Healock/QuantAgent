# 数据源

数据源页面管理市场数据来源。

## Provider

支持两类 provider：

- `mock`：确定性 mock candles。
- `ccxt`：真实交易所 OHLCV。

## API

- `GET /api/data-sources`
- `POST /api/data-sources`
- `PUT /api/data-sources/{source_id}`
- `POST /api/data-sources/{source_id}/default`
- `POST /api/data-sources/{source_id}/refresh-status`
- `POST /api/data-sources/{source_id}/fetch-candles`

## 默认数据源

默认数据源用于策略回测和 Bot market config 的兜底选择。mock 数据源适合开发、演示和回归测试，CCXT 数据源适合真实历史 K 线验证。
