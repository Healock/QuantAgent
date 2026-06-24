# 实盘安全

实盘路径默认高风险处理。

## 门禁条件

`live_arm_blockers` 会检查：

- `FORCE_PAPER_TRADE`
- emergency stop
- adapter eligibility
- strategy passed
- paper verified
- testnet verified

任何 blocker 存在时，都不应允许实盘 armed。

## 执行配置

`live_execution_config` 固定要求：

- isolated margin。
- leverage 受限。
- position pct 受限。
- stop loss 必填。
- take profit 必填。
- protective orders 必须 reduce only。

## 审计表

当前 runtime schema 会创建：

- `live_order_intents`
- `live_orders`
- `live_fills`
- `execution_audit_events`

这些表是未来实盘执行和复盘的基础。
