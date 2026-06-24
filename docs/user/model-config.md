# 模型配置

模型配置页面管理 provider、scene 和 group。

## Provider

内置 provider preset：

- google
- openai
- deepseek
- anthropic
- openrouter

API key 会加密存储。部分 provider 的 key 会同步到 `.env` 中的对应变量，例如 Google/Gemini 会同步到 `GEMINI_API_KEY`。

## Scene

内置场景包括：

- strategy_research
- real_time_analysis
- risk_management
- data_processing
- backtest_optimization
- compliance

## Group

Model group 将 scene 绑定到具体 provider 和 model。默认初始化 `Default Gemini Hybrid`，策略研究和回测优化偏向 Pro，实时分析等场景偏向 Flash。
