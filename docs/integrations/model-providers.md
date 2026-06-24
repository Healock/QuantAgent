# 模型提供商

模型提供商配置用于把不同任务场景映射到不同模型。

## Provider

Provider 包含：

- name。
- base_url。
- encrypted api key。
- last_models。

测试 provider 会请求 `/models` 或 Gemini models API。

## Scene

Scene 表示任务类型，例如策略研究、实时分析、风控和合规。

## Group

Group 将 scene 绑定到 provider 和 model。默认 group 叫 `Default Gemini Hybrid`。

## 安全

API key 必须加密存储。同步 `.env` 是开发便利能力，生产应改用受控 secret manager。
