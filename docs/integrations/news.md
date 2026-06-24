# 新闻上下文

新闻上下文用于给策略和 AI 交易员提供宏观或事件信息。

## 模型

- `news_profiles`
- `news_events`

profile 可以是 mock 或外部 provider。mock market 推进时可以按步骤释放 mock news。

## Bot 配置

Bot 的 `news_config` 决定使用哪个 news profile。market trigger 生成 tick 时，会附带 `news_context`。

## 原则

新闻可以进入交易上下文，但不能直接修改实盘风控或仓位限制。
