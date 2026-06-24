# OpenClaw

OpenClaw 是交易员，不是交易执行器。

## 职责

OpenClaw 可以：

- 读取行情和新闻上下文。
- 生成策略或信号。
- 对亏损和拦截做反思。
- 生成候选记忆。

OpenClaw 不可以：

- 直接调用交易所下单。
- 修改实盘风控参数。
- 绕过 QuantAgent 写入订单。

## 当前状态

sandbox 默认 `USE_OPENCLAW=false`，走 mock trader。OpenClaw token usage 解析已经预留，真实 Skill/CLI 通信还需要稳定协议。

建议先以 Redis/HTTP/WebSocket 等平台协议为主，Skill 只作为 OpenClaw 内部工具入口。
