# 系统架构

```text
React Frontend
      |
      | /api/*
      v
FastAPI Engine
      |                 +-------------------+
      | Tortoise ORM    | Docker SDK        |
      v                 v
PostgreSQL        Bot Sandbox Containers
      ^                 |
      |                 | Redis queues
      +------ ResultBridge
```

## 后端启动

`run.py` 负责：

- 创建 app。
- 注册 Tortoise ORM。
- 执行 runtime schema compatibility SQL。
- 初始化模型 provider、数据源、新闻 profile。
- 加载插件。
- 启动 result bridge。
- 启动 market data service。

## 主要包

- `quantagent/api`：FastAPI app 和 routers。
- `quantagent/core`：Docker Bot 管理、日志、结果桥、Tortoise 配置。
- `quantagent/models`：Tortoise ORM 模型。
- `quantagent/services`：策略、行情、新闻、模型、实盘安全、数据源、OpenClaw 等服务。
- `quantagent_strategy`：Python 策略 SDK 与 runner。
- `sandbox`：Bot sandbox 镜像与 Redis runner。
