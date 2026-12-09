# AGENTS.md

本文件用于帮助后续 AI Agent 或开发者快速理解 QuantAgent。内容来自当前仓库扫描、用户补充说明、`CLAUDE.md` 编码规范，以及 `neu-ui.css` 设计系统。仍不确定的内容用 `[请在此补充...]` 标记。

## 项目概述

QuantAgent 是一个仍在搭建中的个人自用 AI 量化操作系统。当前目标不是先做成通用商业产品，而是先服务作者自己的交易研究、模拟交易、策略观察和 AI 交易员实验。

核心隐喻：

- QuantAgent 是“老大”：负责接收行情、新闻、策略上下文和交易员信号，执行风控，决定模拟或实盘执行，记录数据库，并把成交/亏损/复盘结果反馈给交易员。
- OpenClaw 是寄居在 QuantAgent 之下的“交易员”：它不直接拥有最终交易执行权，只负责结合行情、新闻和策略产出买卖信号，并在收到结果后进行反思和记忆更新。
- 交易必须严格分为两种：模拟交易和实盘交易。二者的执行链路、数据库记录、UI 呈现、风险限制和权限边界都应清晰分离。

当前状态：

- 项目处于早期搭建阶段。
- 目前还不能稳定跑通完整模拟交易。
- 之前暂停的主要原因是 QuantAgent Bot 沙盒中 OpenClaw Skill 加载失败。该 Skill 原本用于容器内 OpenClaw 实例与 QuantAgent 平台通信，但这种通信方案是否是最终最佳方案仍未定。

目标用户：

- 第一目标用户是作者自己。
- 未来如果扩展，可面向熟悉 Python、Docker、交易所 API 和 AI Agent 的个人量化研究者。

建议路线图：

1. 跑通基础运行链路：后端、前端、PostgreSQL、Redis、Docker Compose 能稳定启动。
2. 解决 OpenClaw sandbox 通信阻塞：先明确通信协议，再决定 Skill 是否是主路径。
3. 跑通模拟交易闭环：行情/新闻输入 -> OpenClaw 信号 -> QuantAgent 风控/模拟成交 -> 数据库记录 -> 结果反馈 -> OpenClaw 反思。
4. 完善交易记录、复盘、风险控制和日志可观测性。
5. 在模拟交易足够稳定后，再引入严格 gated 的实盘交易能力。
6. 将 OpenClaw 的反思/记忆机制用于离线复盘和策略改进，但不得绕过 QuantAgent 的执行与风控。

商业化、多人用户、权限系统和部署规模化策略：

[请在此补充...]

## 技术栈

后端：

- Python `>=3.11`
- FastAPI
- Uvicorn
- Pydantic / pydantic-settings
- Tortoise ORM，目标数据库为 PostgreSQL
- Redis
- Docker SDK for Python
- CCXT，用于交易所连接和鉴权测试
- `pandas-ta-classic`，用于受控 Python 策略文件中的技术指标计算
- HTTPX，用于异步外部 API 请求
- PyJWT、passlib[bcrypt]，用于认证相关能力
- APScheduler、websockets

前端：

- React 18
- TypeScript
- Vite 5
- React Router
- Axios
- lucide-react
- Neumorphism / Soft UI 设计系统：`neu-ui.css`

基础设施：

- Docker / Docker Compose
- PostgreSQL 15 Alpine
- Redis 7 Alpine
- Aerich 作为 Tortoise ORM 迁移工具配置项

## 目录结构

```text
.
├── .github/                    # GitHub 配置目录，目前未发现已跟踪文件
├── frontend-next/              # 当前工作台，NapCat + React + Vite
├── frontend-legacy/            # 旧版 React + Vite 控制台
│   ├── index.html              # SPA 入口 HTML，当前引入 neu-ui.css CDN
│   ├── package.json            # 前端依赖和 npm scripts
│   ├── vite.config.ts          # Vite 配置
│   └── src/
│       ├── App.tsx             # 路由与侧边导航
│       ├── main.tsx            # React 挂载入口
│       ├── pages/              # 页面组件
│       ├── components/         # 预留组件目录
│       ├── services/           # 预留 API/service 目录
│       └── stores/             # 预留状态目录
├── migrations/                 # Aerich/Tortoise 迁移目录
├── plugins/
│   ├── builtin/                # 内置插件，例如 basic.py、news.py
│   └── third_party/            # 第三方插件目录
├── quantagent/                  # Python 后端主包
│   ├── api/
│   │   ├── core.py             # FastAPI app 创建、CORS、路由挂载、静态前端挂载
│   │   ├── plugin.py           # 插件基类、插件 logger、配置模型基类
│   │   └── routers/            # API 路由：plugins/sys/bots/adapters/config
│   ├── core/
│   │   ├── bot_manager.py      # 基于 Docker 的 Bot sandbox 管理器
│   │   ├── logger.py           # WebSocket 日志广播器
│   │   ├── tortoise_config.py  # Tortoise ORM 数据库配置
│   │   ├── config.py           # 当前为空
│   │   └── event_bus.py        # 当前为空
│   ├── models/                 # Tortoise ORM 模型
│   ├── schemas/                # 预留 schema 目录
│   └── services/
│       ├── bot/                # 异步 Bot wrapper/manager 相关代码
│       ├── evolution/          # 预留演化服务目录
│       ├── plugin/             # 插件扫描、加载、卸载、重载管理
│       └── openclaw_bridge.py  # OpenClaw 桥接服务
├── quantagent_strategy/          # OpenClaw 可写策略文件使用的受控 Python SDK 与沙盒 runner
├── sandbox/                    # 隔离 Bot runner 镜像
│   ├── Dockerfile
│   ├── requirements.txt
│   └── runner.py
├── docker-compose.yml          # db、redis、engine 编排
├── Dockerfile                  # 多阶段构建：前端 build + FastAPI 运行镜像
├── pyproject.toml              # Python 项目依赖与 Aerich 配置
├── run.py                      # 后端启动入口
├── .env.example                # 环境变量模板
└── README.md                   # 当前为空
```

## 开发命令

### 后端本地开发

```powershell
pip install -e .
pip install -e ".[dev]"
$env:QUANTAGENT_RELOAD = "true"
python run.py
```

等价的 Uvicorn 启动方式：

```powershell
uvicorn run:app --host 0.0.0.0 --port 7800 --reload
```

后端默认监听端口为 `7800`。

### 前端开发

```powershell
cd frontend-next
npm install
npm run dev
```

构建前端：

```powershell
cd frontend-next
npm run build
```

预览构建结果：

```powershell
cd frontend-next
npm run preview
```

旧版控制台位于 `frontend-legacy/`，发布时以 `/legacy/` 为 Vite 基础路径。

### Docker / Compose

```powershell
docker compose up --build
docker compose up db redis
docker compose up -d --build
```

构建 Bot sandbox 镜像：

```powershell
docker build -f sandbox/Dockerfile -t quantagent-sandbox:latest .
```

后端 `quantagent.core.bot_manager.BotManager` 会尝试启动名为 `quantagent-sandbox:latest` 的 sandbox 镜像，并连接 `quantagent_default` Docker 网络。

### 数据库迁移

`pyproject.toml` 已配置 Aerich：

```toml
[tool.aerich]
tortoise_orm = "quantagent.core.tortoise_config.TORTOISE_ORM"
location = "./migrations"
src_folder = "./."
```

建议初始化顺序：

1. 复制 `.env.example` 为 `.env`，确认 `DATABASE_URL`、`REDIS_URL`、JWT/OpenClaw 相关变量。
2. 启动 PostgreSQL 和 Redis：`docker compose up db redis`。
3. 安装后端依赖：`pip install -e ".[dev]"`。
4. 首次建库时使用 `aerich init-db`。
5. 后续模型变更使用 `aerich migrate --name <name>`，再执行 `aerich upgrade`。
6. 启动后端：`python run.py`。

生产/准生产建议：

- 当前 `run.py` 中 `register_tortoise(..., generate_schemas=True)` 适合早期开发自动建表；生产环境应改为使用迁移，并关闭自动 schema 生成，避免启动时意外改表。
- Docker/服务器运行必须保持 `QUANTAGENT_RELOAD=false`。Bot 策略 artifact 和 transcript 会写入挂载数据目录；若开启 Uvicorn reload，这些正常运行文件会触发 engine 重启并造成 API 中断。
- 每次修改 `quantagent/models` 后，都应生成迁移并审查迁移文件。
- 执行生产迁移前先备份数据库。
- 迁移应先于新版本应用启动。
- 实盘交易相关表结构必须向后兼容，避免升级过程中丢失未结算订单、仓位或审计记录。

### 测试与格式化

开发依赖中声明了 `pytest`、`pytest-asyncio`、`black`、`isort`。Python 测试统一使用 pytest 风格，测试配置维护在 `pyproject.toml` 的 `[tool.pytest.ini_options]` 中。

可用命令：

```powershell
pip install -e ".[test]"
pytest
black .
isort .
```

新增 Python 测试约定：

- 测试文件放在 `quantagent/test/`，命名为 `test_*.py`。
- 测试函数命名为 `test_*`，优先使用普通 pytest 函数和 fixture，不新增 `unittest.TestCase` 风格测试。
- 异步测试使用 pytest-asyncio，可直接写 `async def test_*`。
- 需要 Docker、数据库、Redis、网络或第三方服务的测试标记为 `@pytest.mark.integration`；慢测试标记为 `@pytest.mark.slow`。
- 单元测试应默认可离线运行，不依赖真实 API Key、交易所凭据或外部服务。

建议补齐：

- 后端 API 测试。
- Tortoise model/迁移测试。
- Bot sandbox 通信集成测试。
- 模拟交易闭环测试。
- 风控规则测试，尤其是实盘交易前置拦截。
- 前端关键页面渲染和 API 错误态测试。

CI、覆盖率阈值和发布前检查：

[请在此补充...]

## 环境变量与端口

`.env.example` 中声明了：

- `POSTGRES_USER`
- `POSTGRES_PASSWORD`
- `POSTGRES_DB`
- `DATABASE_URL`
- `REDIS_URL`
- `JWT_SECRET`
- `ACCESS_TOKEN_EXPIRE_MINUTES`
- `OPENCLAW_API_KEY`
- `OPENCLAW_BASE_URL`

已观察到的端口：

- 后端 engine：`7800`
- Docker Compose PostgreSQL：宿主机 `7532` -> 容器 `5432`
- Docker Compose Redis：宿主机 `7379` -> 容器 `6379`

注意：仓库中 Redis 默认值存在不一致之处：`.env.example` 使用 `redis://localhost:6379/0`，`docker-compose.yml` 暴露宿主机 `7379`，`BasicEnvSettings` 中默认值为 `redis://localhost:6381/0`。请在实际开发前确认标准值。

生产环境变量、安全密钥管理和端口约定：

[请在此补充...]

## OpenClaw / AI 集成原则

OpenClaw 在 QuantAgent 中的职责是“交易员”，不是“交易执行器”。所有真实或模拟订单必须先回到 QuantAgent，由 QuantAgent 决定是否执行、如何执行、如何记账、如何风控。

建议事件闭环：

1. QuantAgent 收集行情、新闻、账户状态、策略约束和历史复盘。
2. QuantAgent 将上下文投递给 OpenClaw。
3. OpenClaw 产出结构化交易信号，例如 `BUY`、`SELL`、`HOLD`、仓位建议、置信度、理由和风险说明。
4. QuantAgent 校验交易模式、风控、交易所适配器、模拟账户或实盘账户状态。
5. QuantAgent 执行模拟成交或实盘委托。
6. QuantAgent 将信号、执行结果、成交信息、失败原因和风控拦截原因写入数据库。
7. QuantAgent 将结果反馈给 OpenClaw。
8. 如果交易亏损或信号被风控拦截，QuantAgent 要求 OpenClaw 反思原因，反思内容也应落库，并作为以后交易上下文的一部分。

建议优先定义稳定的平台通信协议，而不是把关键通信完全绑定到 OpenClaw Skill 加载机制上：

- 可以继续尝试 OpenClaw Skill，让它作为交易员的“手”和“工具”调用 QuantAgent。
- 但 QuantAgent 与 sandbox 的核心通信建议保持为明确协议，例如 Redis Stream/List、HTTP API、WebSocket 或 gRPC。
- Skill 适合做 OpenClaw 内部的可用能力声明和工具调用入口；平台级可靠通信应由 sandbox runner 或 bridge 层兜底。
- 当前 Skill 加载失败是核心阻塞点，后续排查时应记录 OpenClaw 版本、Skill 目录、依赖、环境变量、加载日志和容器内路径。

OpenClaw 版本策略：

- OpenClaw 更新频繁，不建议每次上游更新都立即重建交易镜像。
- 为 sandbox 镜像固定 OpenClaw 版本，并记录已验证版本。
- 在 `openclaw_bridge` 或 sandbox runner 中做兼容层，减少上游 CLI/API 改动对 QuantAgent 主流程的冲击。
- 升级 OpenClaw 时先在模拟交易环境验证，不直接进入实盘链路。

关于 Dreaming / 梦境机制：

- Dreaming 更适合做离线记忆巩固、复盘摘要和行为模式提取，不适合直接参与实时下单。
- 可以把它用于夜间或盘后任务：整理亏损交易、归纳重复错误、提炼可审查的策略改进建议。
- Dreaming 产出的内容应进入“候选记忆/候选规则/复盘摘要”，由 QuantAgent 审查后再影响交易上下文。
- 实盘交易中不要让 Dreaming 的后台输出直接修改风险参数、仓位限制或实时交易决策。
- 如果 Dreaming 引入额外 cron、后台任务或记忆文件，应确保它不会在交易高峰时抢占资源，也不会污染可审计交易日志。

AI 模型与 Key 管理最新约定：

- `OpenClaw 全局` 页面只负责运行时开关、OpenClaw CLI 命令和 Agent ID，不再维护模型池、API Key 或在线模型拉取。
- 最新约定：OpenClaw 是否启用是 Bot 级配置，不是全局配置。`OpenClaw Runtime Defaults` 只保留 CLI 命令和默认 Agent ID；每个 Bot 的启用状态写入自己的 `data/bots/{bot_id}.json`。
- QuantAgent 本体全局配置快照写入 `data/quantagent.json`。Bot 的运行配置、市场源、风险参数和模型组绑定写入 `data/bots/{bot_id}.json`，数据库仍保存可查询的主实体字段。
- 所有模型供应商、API Key、模型列表和模型组都集中到 `AI 模型管理`。
- `AI 模型管理 / 供应商` 用于维护厂商名称、Base URL 和描述。常见供应商应提供下拉预设，例如 Google Gemini、OpenAI/GPT、Anthropic、DeepSeek、OpenRouter、Qwen，以及自定义第三方。
- `AI 模型管理 / Key 管理` 用于填写或更新各供应商 Key，也允许新增第三方供应商加 Key。Key 必须加密存储，API 只返回脱敏值。
- `AI 模型管理 / 模型组` 用于配置“场景 -> 供应商/模型”映射。模型选择应优先使用已拉取的模型列表下拉框，而不是要求用户手填。
- 混合模型策略是默认方向：策略研究、回测优化等复杂任务使用旗舰模型；实时行情分析、风控检查、数据处理等高频任务使用快速模型。
- `key.txt` 不是项目功能，只能作为开发者临时传递信息的本地介质。不要再添加“从 key.txt 导入”按钮、接口、文档流程或自动读取逻辑。
- 如果某些 OpenClaw 运行时仍需要环境变量，例如 `GEMINI_API_KEY`，应由 Key 管理保存供应商 Key 时同步写入 `.env`，不要在多个页面重复暴露 Key 输入。

策略编写与上下文最新约定：

- 新策略主路径为 OpenClaw 写入的 Python artifact；策略必须使用 `quantagent_strategy` SDK，并由独立策略沙盒校验和回测。
- QuantAgent 必须在请求 OpenClaw 编写或修订策略前注入 SDK contract 和可执行 EMA/MACD 示例，不能让模型猜测 SDK 字段或接口。
- `StrategyMeta` 支持 `tags` 和 `parameters` 这类安全结构化元数据；未在 contract 中声明的字段必须校验失败。
- Bot 策略上下文必须明确拆分 `market_context`、`news_context`、`account_context`、`strategy_context` 和 `risk_context`。
- OpenClaw 可用的研究能力只包括读取行情、读取新闻、读取模拟账户、校验策略和请求回测；不得拥有直接下单或改写风控的工具。
- 策略校验失败应把具体错误反馈给 OpenClaw 进行有上限的定向修订；不能把导入错误当成有效回测结果反复复盘。
- 对话中仅仅讨论 `strategy`、`EMA`、`MACD` 或回测结果，不应自动触发写策略。只有明确的创建、更新、修订或优化策略指令，以及专门的对话工具操作，才能进入 `strategy_authoring_request`。
- 发送给 OpenClaw 的普通对话上下文必须有界，只携带近期行情窗口和策略/回测摘要；完整 K 线、详细新闻和历史回测应通过受控研究工具按需查询。
- 对话页用于展示交互和工具结果；高频行情推进或 News context 审计事件应保留在 Bot 事件日志，不要挤占对话消息流。

新闻与行情边界：

- Market provider 只提供 K 线、成交量等行情数据，不拥有或生成新闻。
- 新闻统一由 News 插件及 `NewsProfile` / `NewsEvent` 管理；News profile 可选择真实来源或确定性的 mock 新闻时间线。
- Bot 可继承全局 News 插件模式，也可覆盖选择自己的 News profile，从而组合 mock/real 行情与 mock/real 新闻。
- Mock replay 推进 K 线时，可以驱动 News mock profile 按模拟时间释放新闻，但事件来源仍必须记录为 News 插件，不得混记为行情源。

## 策略文件与指标库约定

新策略主路径是 QuantAgent Python 策略文件，不再让 OpenClaw 只用自然语言或 Markdown 声称“已经更新策略”。

- OpenClaw 必须在 Bot state 目录写出真实 `.py` 文件，例如 `data/openclaw/bots/{bot_id}/strategies/{request_id}/strategy.py`。
- 策略文件必须使用 `quantagent_strategy` SDK，定义 `STRATEGY = StrategyMeta(...)` 和 `generate_signal(ctx) -> Signal`。
- 指标库默认使用 `pandas-ta-classic`，通过 `ctx.ta` 或 `quantagent_strategy.ta` 调用，例如 EMA、MACD、RSI、ATR、Bollinger。
- QuantAgent 读取策略文件后先做 AST 禁止项校验，再在独立 Python 子进程策略 runner 中回测，不在 engine 主进程直接执行用户策略。
- 禁止策略文件访问网络、读写任意文件、执行系统命令、动态导入或直接下单。
- 旧 JSON DSL 策略仅保留兼容；新策略生成、修订和回测应优先走 Python 策略文件。
- 默认策略周期为 `1h`，项目定位偏中长线策略研究，不追求 tick 级高频推理。
- 回测结果必须反馈给 OpenClaw；如果策略差，OpenClaw 可以产出新的候选策略文件，但不能直接覆盖 active strategy 或绕过回测 gate。

行情数据源与 Mock 测试约定：

- Mock 行情是正式数据源，不是绕过系统的测试按钮。它通过 `provider=mock` 接入，与 CCXT 数据源共享 `market_candles`、回测、策略、Bot 运行、日志和收益统计链路。
- 全局数据源由系统配置中的 Market provider 控制；Bot 可以通过 `market_config` 继承全局配置，也可以覆盖为自己的 CCXT 交易所或 Mock 场景。
- Mock K线写入 `market_candles` 时使用 `exchange="mock"`、`source="mock:<scenario>"`，回测 metrics 中应保留 `data_provider`、`mock_scenario`、`data_source`、`data_start`、`data_end`。
- 当前 Mock 场景包包括 `clean_macd_long`、`clean_macd_short`、`range_chop`、`breakout_reversal`、`crash_recovery`、`high_volatility_whipsaw`。新增场景应保持确定性，便于复现策略问题。
- Mock 运行行情是可持续追加的数据流：初始窗口用于回测和指标预热，到达尾部后应依据场景与 seed 继续确定性生成 K 线并落库，不能因为初始 5000 根耗尽而停止 Bot 验证。
- 持续 Mock 运行时策略计算只需保留有界滚动窗口；历史追加 K 线保存在 `market_candles` 中供图表、审计与按时间段回测读取，避免进程内存随 replay 时长增长。
- Mock replay 推进行情必须走正常工作流：`mock_market_advanced -> strategy_market_triggered -> tick_enqueued -> analysis -> signal -> trade_created -> paper_ledger_entry -> pnl_updated`。不要直接写交易结果。
- Bot 日志必须能看到 QuantAgent 事件、sandbox Docker 日志和 OpenClaw transcript。若 Bot “看似运行但无结果”，优先检查这些事件是否完整出现。
- Bot 日志必须区分三层：QuantAgent 数据库事件、sandbox 容器 stdout/stderr、OpenClaw transcript/session。只看 `bot_event_logs` 不足以判断 OpenClaw 是否真的思考或回复。
- `/api/bots/{bot_id}/runtime-logs` 是当前 runtime 可观测性入口，返回 `docker logs qa-bot-{bot_id}` 摘要和 `/data/openclaw/bots/{bot_id}/sessions/*.jsonl` transcript 摘要。若 transcript 为空，应优先判断 Bot 是否真正触发 OpenClaw 会话，而不是只判断前端展示问题。

## 交易模式边界

模拟交易：

- 不向真实交易所提交订单。
- 使用模拟资金、模拟仓位和本地成交逻辑。
- 可以允许更丰富的实验、回放和复盘。
- UI 必须明确标识为模拟模式。
- 亏损反馈可以用于训练 OpenClaw 的反思和策略修正，但不得伪装为真实成交经验。

实盘交易：

- 必须经过交易所适配器、凭据校验、风险限制和审计记录。
- 默认应要求更严格的配置确认，例如测试网、最大杠杆、最大仓位、最大日亏损和紧急停止。
- OpenClaw 只能提交信号，不能绕过 QuantAgent 直接下单。
- UI 必须与模拟交易明显区分，避免误操作。
- 所有实盘信号、风控拦截、委托、成交、撤单、异常和反馈都必须落库。

交易模式的数据库字段、UI 呈现细节和执行引擎接口：

[请在此补充...]

## 后端架构要点

- `run.py` 创建 FastAPI app，注册 Tortoise ORM，并在启动时加载插件。
- `quantagent/api/core.py` 挂载 `/api/plugins`、`/api/sys`、`/api/bots`、`/api/adapters`、`/api/sys/config`。
- 后端从 `frontend-next/dist` 提供新版工作台，从 `frontend-legacy/dist` 提供 `/legacy/`。
- 插件系统扫描 `plugins/builtin` 和 `plugins/third_party`，要求模块导出 `plugin` 实例。
- 系统日志通过 `/api/sys/ws/logs` WebSocket 推送给前端。
- 交易所适配器使用 `ccxt.async_support` 动态实例化交易所并测试鉴权。
- Bot 管理目前存在两个方向：`quantagent/core/bot_manager.py` 使用 Docker sandbox；`quantagent/services/bot/manager.py` 是异步 Bot wrapper/manager 草稿。后续需要统一主路径。

## 前端架构与 UI 规范

**嵌套圆角（全站通用）**：当按钮或内层面板与外层容器共用一个视觉角时，两条相邻边的实际内缩距离必须相等，且 **内圆角半径 = 外圆角半径 − 内缩距离**。占布局空间的边框也算进距离；不要给内外层设相同半径，也不要用不等距的留白硬凑。除了圆心重合，还要看实际截图，避免内角比例过小、看起来过尖。

### 新版控制台（`frontend-next/`）：必须优先直接复用 NapCat 模板

- 用户提供的 `napcat-webui-template-0.1.0.zip` 是新版 UI 的设计和实现基准。改页面前先查模板原件及 `frontend-next/src/napcat/`，优先直接复用模板的布局、组件、交互、样式类以及 HeroUI / Radix 主题，不允许把模板只当作配色参考再自写一套样式。
- 登录页、表单（输入框、下拉框、文本区）、设置、弹窗、按钮和提示都必须先找模板中的对应实现。模板有对应实现时，只适配 QuantAgent 的品牌、业务字段、数据、权限与路由，不用原生控件加自写 CSS 替代，也不另引入一套组件风格。
- 确实无模板对应的业务展示才可新增样式（如实盘/模拟状态、交易记录和终端日志），使用模板已有主题变量。新增或复用的组件来源记录在 `frontend-next/public/assets/notices/SOURCE_MAP.md`。
- 站内导航保留 SPA 文档，登录校验不随页面切换重复挂载；刷新、直接访问仍须校验，API 的未登录判定不得绕过。
- 新版标准操作区使用 NapCat `DisplayCard` 的操作插槽或 `ConfigModal` 的页脚，复用 `--nw-control-radius`、`--nw-panel-inset`、`--nw-panel-radius`（默认 16 / 16 / 32 CSS px）和 HeroUI 的统一圆角配置。页脚表单按钮可用 `form` 属性关联表单。调整规范时改共享层，不在单个页面覆写；对话命令、活动播报等紧凑框使用 `nw-compact-frame`（内圆角 12 px、内缩 8 px、外圆角 20 px）；普通按钮和有意使用胶囊形的独立控件按各自场景处理，不把所有组件强行设成同一半径。至少在桌面和窄屏检查实际边距、圆角及状态变化。

### 旧版控制台（`frontend-legacy/`）

旧版沿用 Neumorphism / Soft UI，以用户提供的 `neu-ui.css` 为设计来源。这些规范不适用于新版。旧版 `index.html` 使用 `https://cdn.healock.cc/css/neu-ui.css`，用户本地也提供了 `C:\Users\Administrator\Desktop\htmltool\test\neu-ui.css` 作为参考。

设计原则：

- 优先使用 `neu-ui.css` 已有变量和组件类，不随意引入冲突的 UI 框架风格。
- 页面应像柔和、可触摸的控制台，而不是传统后台模板。
- 使用 Soft UI 的凸起、凹陷、阴影、柔和渐变和状态色，但要保证交易数据可读性。
- Neumorphism 容易低对比度，行情、盈亏、风险、实盘状态等关键文本必须清晰。
- 模拟交易和实盘交易必须有明显视觉区分。
- 避免过度卡片嵌套，避免让柔和阴影变成视觉噪音。
- Bot 事件日志用于排查真实执行链路，应采用命令行/终端风格展示，突出时间、事件类型和 JSON payload，不要使用柔和卡片把日志切碎。

可用组件/类参考：

- 卡片：`neu-card`、`neu-card-convex`、`neu-card-concave`、`neu-card-inset`
- 尺寸/光影：`neu-size-sm`、`neu-size-lg`、`neu-ratio-2`、`neu-ratio-3`、`neu-ratio-4`
- 按钮：`neu-btn`、`neu-btn-sm`、`neu-btn-lg`
- 表单：`neu-input`、`neu-search-wrapper`、`neu-search-input`、`neu-switch`、`neu-check-*`、`neu-segment-*`
- 信息元素：`neu-tag`、`neu-badge`、`neu-alert`、`neu-progress-*`
- 内容排版：`neu-content`、`neu-code-block`
- 导航：`neu-navbar`、`neu-dropdown-*`

组件拆分建议：

- `frontend-legacy/src/pages` 保留页面级编排。
- 可复用控件放入 `frontend-legacy/src/components`。
- API 调用封装到 `frontend-legacy/src/services`，避免页面内散落 Axios 细节。
- 如果状态复杂度上升，再使用 `frontend-legacy/src/stores` 管理跨页面状态。
- 交易相关 UI 应优先围绕“信号、风控、成交、复盘”四类信息组织。

## 代码风格与协作规范

合并 `CLAUDE.md` 的编码纪律：

- 不要猜。实现前明确假设；有多个解释时说明分歧。
- 简单优先。只写解决当前问题所需的最少代码，不提前抽象。
- 手术式修改。只改和任务直接相关的代码，不顺手重构无关模块。
- 匹配现有风格。即使有更喜欢的写法，也优先遵守项目已有模式。
- 目标驱动执行。多步骤任务先定义成功标准，再实现并验证。
- 发现无关问题时可以记录或提醒，但不要擅自删除无关代码。
- 注释必须客观解释相邻代码，不写私人笔记，不在代码注释里使用 emoji。
- 每一行改动都应该能追溯到用户需求或验证修复。

仓库中可确认的风格：

- Python 代码以异步 FastAPI/Tortoise 风格为主。
- 前端使用函数式 React 组件和 TypeScript。
- 插件通过装饰器注册配置、启动 hook、消息 hook 和清理 hook。
- 当前仓库中存在 `__pycache__` 文件，请避免继续提交生成文件。

尚未确定：

- Python 行宽、Black/isort 配置、类型检查策略。
- TypeScript lint/format 规则。
- API 响应结构是否必须统一为 `{ "status": "success", "data": ... }`。
- 日志格式、错误码约定和异常处理规范。
- 分支、提交信息、PR 和发布流程。

[请在此补充...]

## 本地源码同步部署到服务器的 Agent 分工

QuantAgent 的功能修复或实现通过必要的本地验证后，默认直接部署到生产，无需再次询问，便于用户立即验收。只读排查、方案讨论，或用户明确要求不部署时不发布；本地验证未通过时不发布。部署采用“主 Agent + 单个部署子 Agent”的串行工作流。

主 Agent 职责：

- 修改源码、补测试、运行本地验证。
- 明确本次需要同步的文件、目录和受影响服务。
- 在本地验证通过后，调动一个部署子 Agent 执行服务器同步部署。
- 不把源码开发和服务器部署混在多个并行 Agent 中处理。

部署子 Agent 职责：

- 只处理部署操作，不继续改业务源码。
- 在覆盖远端文件前，先备份远端即将被覆盖的文件或目录。
- 将主 Agent 指定的本地文件同步到服务器。
- 只重建和重启受影响服务；前端或后端 engine 变更默认只重建 `engine`。
- 部署后验证 `docker compose ps`、关键 HTTP 状态码和最近容器日志。
- 回报部署证据：备份路径、同步文件列表、构建结果、容器状态、HTTP 验证结果、最近日志摘要。

部署安全边界：

- 部署工作必须串行；不要让多个子 Agent 同时操作同一台服务器、同一目录或同一 Docker Compose 项目。
- 默认生产入口为 `https://quant.healock.cc/`，部署目标为 `root@43.161.194.48:/root/QuantAgent`，使用 `compose.production.yml`；如果用户或环境上下文给出不同目标，先以最新目标为准。
- 不要运行 `docker system prune`、`docker image prune`、`docker builder prune`、全局清理、递归删除或 `rsync --delete`，除非用户明确要求并确认风险。
- 不要修改数据库数据、清空 Bot、改交易配置或调整系统服务自启，除非当前任务明确要求。
- 如果远端 Docker、CPU、磁盘或网络状态异常，部署子 Agent 应先停止部署并回报证据，不要用清理或重启来掩盖问题。
- 如果部署验证失败，部署子 Agent 应报告失败点、最近日志和已完成/未完成步骤；需要回滚时先说明将使用的备份路径。

## 开发约束与注意事项

- 不要把真实 `.env`、API Key、交易所密钥或 OpenClaw 凭据提交到仓库。
- 修改交易相关逻辑时，优先确认 `FORCE_PAPER_TRADE`、杠杆限制、测试网配置和交易模式边界。
- 修改 Docker Bot sandbox 时，同时检查 `sandbox/Dockerfile`、`sandbox/runner.py` 和 `quantagent/core/bot_manager.py`。
- 修改 OpenClaw 通信时，同时检查 Skill、sandbox runner、Redis/HTTP 协议和数据库记录。
- 修改前端 API 调用时，同时检查后端路由前缀，避免 `/api` 路径不一致。
- 修改数据库模型后，应同步考虑 Aerich 迁移。
- 外部模型列表拉取、交易所鉴权测试、行情 WebSocket 等功能依赖网络和第三方服务，测试时需要准备对应凭据。
- 实盘功能默认按高风险处理，所有执行路径都要可审计、可回滚、可停机。

更具体的安全边界、交易风控规则和生产部署约束：

[请在此补充...]

## 给后续 Agent 的工作建议

1. 开始修改前先阅读相关模块，不要只依赖本文件。
2. 优先保持现有 FastAPI router、Tortoise model、React pages 的组织方式。
3. 涉及真实交易、密钥、Bot sandbox、Docker socket 或外部模型调用时，先确认安全假设。
4. 如果需要运行前端开发服务器，请注意当前缺少 Vite `/api` proxy。
5. 如果需要运行集成场景，请先确认 PostgreSQL、Redis、Docker daemon、sandbox 镜像和 `.env` 是否准备好。
6. 遇到 OpenClaw 版本差异时，先隔离到 bridge/sandbox 层，不要让上游变化扩散到 QuantAgent 核心域模型。
7. 交易员 OpenClaw 可以学习和反思，但最终执行权始终属于 QuantAgent。

项目长期维护规则：

[请在此补充...]
