# 项目概览

QuantAgent 是一个个人自用的 AI 量化操作系统。当前目标不是商业化平台，而是先跑通交易研究、模拟交易、策略工作台、Bot sandbox、行情回放和 AI 交易员实验。

## 核心分工

- QuantAgent 是平台中枢：接收行情、新闻、策略上下文和 AI 信号，执行风控、模拟或实盘执行、数据库记录和反馈。
- OpenClaw 或其他 AI 交易员是信号生产者：它们可以分析、生成策略、反思，但不拥有最终交易执行权。
- 模拟交易和实盘交易必须分离：执行链路、数据库记录、UI 呈现、权限和风控边界都不能混淆。

## 当前真实状态

- 后端基于 FastAPI、Tortoise ORM、PostgreSQL、Redis、Docker SDK 和 CCXT。
- 前端基于 React 18、TypeScript、Vite、lucide-react、lightweight-charts、CodeMirror 和 Vitest。
- 新增 `quantagent_strategy` 包，用于 Python 策略 SDK 与容器化策略 runner。
- 行情支持 CCXT 实盘 K 线和 deterministic mock market。
- 数据源、模型提供商、新闻 profile、策略版本、实盘执行审计等已经有模型或 API 草稿。
- `run.py` 仍包含 runtime schema compatibility SQL，生产环境应迁移到 Aerich。

## 优先级

1. 保持本地和 Docker Compose 能稳定启动。
2. 跑通 mock market -> Python strategy -> market trigger -> sandbox -> result bridge -> paper trade。
3. 让策略工作台可审查、可回测、可恢复版本。
4. 在模拟交易记录足够可信之前，不开放真实资金执行。
