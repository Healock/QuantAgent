# 风险控制

风控必须在 QuantAgent 内完成，不能交给 AI 交易员或插件自行决定。

## 输入

风控至少应检查：

- Bot 模式。
- allowed symbols。
- strategy status。
- backtest status。
- position size。
- leverage。
- daily loss。
- consecutive losses。
- exchange adapter eligibility。
- emergency stop。

## 输出

建议统一为：

- ALLOW
- BLOCK
- REDUCE
- HOLD

同时记录 reason code、可读原因和完整审计 payload。

## 原则

如果数据不足，默认 HOLD 或 BLOCK。实盘交易中不能因为 AI 置信度高而绕过硬限制。
