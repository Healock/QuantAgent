# 模拟交易

模拟交易是当前主路径。

## 数据流

```text
market data service
  -> strategy trigger
  -> Redis task queue
  -> sandbox runner
  -> Redis result queue
  -> result bridge
  -> event log / paper trade
```

## 记录

Simulation signal 会被 `ResultBridge` 转换为 `TradeLog`：

- BUY -> LONG
- SELL -> SHORT
- 初始 result 为 PENDING
- reasoning、market_context、indicators 会随交易记录保存

## 限制

模拟交易不等于真实成交。mock market 不含真实滑点、盘口深度、流动性和交易所异常。
