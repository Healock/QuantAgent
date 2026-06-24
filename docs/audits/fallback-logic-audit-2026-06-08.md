# QuantAgent 兜底逻辑静态审计报告

日期：2026-06-08

范围：本报告基于源码静态审计，覆盖后端、sandbox runner、策略引擎、插件、前端关键调用和现有测试。没有启动服务、没有连接数据库、没有执行端到端交易链路。结论适合做修正清单，但每个修正仍应配套回归测试。

## 判定标准

这里的“兜底逻辑”指以下几类代码：

- 业务事实不成立，但仍返回可展示、可交易、可回测或可通过的结果。
- 配置错误、依赖缺失、数据缺失时静默使用默认值，导致用户以为系统按指定配置执行。
- mock、synthetic、placeholder 与真实链路混在同一结果语义中。
- 安全或执行边界不够严格，靠默认值或人为约定兜住。
- 实现能跑出效果，但未来会让调试、审计、实盘解锁或数据可信度变差。

风险等级：

- `P0`：会直接制造不真实的交易、策略、回测、分析或安全事实；应优先修。
- `P1`：会隐藏配置/数据/审计问题；上线或长期使用前应修。
- `P2`：当前可接受但需要标记、约束或补测试。
- `KEEP`：合理兜底，可以保留，但应清楚命名和展示。

## 总体结论

我不能对当前策略说“100% 可信”。源码里有多条路径会在 OpenClaw 未真实产出、行情/新闻/数据源不完整、策略 artifact 缺失或工具分析不充分时，仍然生成看似有效的结果。最需要先处理的是 sandbox mock 信号、fallback 策略写入、agent code 执行边界、JSON 策略固定 MACD 解释器、数据源静默回退、以及启动时自动改库。

当前实盘启动本身被后端锁住，这是安全的；但实盘 readiness 的判定已经有明显漏洞。如果未来解锁 live start，这些判定必须先改成绑定当前 active strategy、当前数据源、当前交易所适配器和完整 paper/testnet 审计证据。

## 修复进度

2026-06-08 第一批已处理：

- F001：OpenClaw tick 路径不再回退 mock BUY/SELL；当前未接入真实 OpenClaw tick 决策时发出 HOLD/block 信号，mock 信号显式标记 `decision_source=mock_runner`。
- F002：`USE_OPENCLAW=false` 时策略生成请求不再写 fallback Python strategy artifact，而是返回 `strategy_authoring_blocked`。
- F003：ResultBridge 不再接受 payload 内联源码顶替缺失的 strategy artifact 文件。
- F005：Agent code API 和 audit 执行路径只保留 Docker executor；host subprocess 执行入口已删除；analysis status 不再因为存在 tool calls 就通过。
- F008：显式 Bot data source 缺失或禁用时抛出解析错误；Bot 列表暴露 `data_source_error`，不再静默切默认源。
- F010：已新增 Bot 级 `paper_config` 后端字段和规范化逻辑，支持配置 `initial_cash`、`currency`、`fee_rate`；完整持仓/PnL 模型仍未完成。

验证更新：已使用 `.venv\Scripts\python.exe` 安装测试依赖；第一批目标回归测试 `12 passed`，后端默认测试全集 `104 passed`；插件导入检查通过；前端生产构建 `npm run build` 通过。Windows 本机按计划不再运行 Docker Compose，真实业务验证放到云服务器执行。

2026-06-09 第二批已处理：

- F004：JSON DSL 不再把缺字段 candidate 补成默认 MACD 策略；旧 JSON DSL 回测和运行触发均显式标记 `legacy_mvp_macd_only`。
- F006：live readiness 改为绑定 active strategy/version、Bot data source、execution profile、paper ledger/position evidence 和 testnet order-cycle evidence；单纯旧回测或 TradeLog 不再通过。
- F007：生产环境默认关闭启动时 `generate_schemas` 和 runtime DDL；新增 `QUANTAGENT_RUNTIME_SCHEMA_COMPAT` / `QUANTAGENT_GENERATE_SCHEMAS` 显式兼容开关，并补 migration。
- F009：数据不足时回测数据源返回 `data_unavailable`，不再默认生成 `synthetic_test_dataset`。
- F010：新增 `BotPaperPosition` 最小仓位模型；paper trade 会更新仓位、均价、realized PnL 和 ledger；分析页读取不再创建账户。
- F011：News profile/event 序列化暴露 real provider 未轮询状态和 event source type；mock profile 手工插入保留用户 payload，不再替换成固定 mock 新闻。
- F012：Basic 插件改为显式 demo 工具；余额和下单方法不再声称真实账户或已记录 order intent。
- F013：sandbox image/network/host root/state dir mode 改为环境配置，目录权限默认收紧为 `0750`，启动失败返回结构化错误。
- F014：配置 JSON 缺失仍返回默认值，但 JSON 损坏或权限错误会抛出 `ConfigFileReadError`；写配置保留 `.bak`。
- F015：密钥加密改为 Fernet `v2`；生产环境强制要求 `ENCRYPTION_KEY`，并拒绝 plaintext legacy secret。
- F016：CORS 改为 allowlist；配置 `QUANTAGENT_ADMIN_TOKEN` 后所有 `/api` 写操作需要管理员 token；agent code endpoint 增加独立管理员 token。
- F017：模型自动 fallback 只接受已验证模型列表中的自动候选；不再猜 `gemini-3.5-flash`；内置默认组标记 `unverified_builtin`。
- F018：未接主路径的 Bot manager 草稿改为 `DemoOpenClawAgent` 并标记 `EXPERIMENTAL_DEMO_MANAGER`。
- F019：前端 `unwrapApiData()` 保留兼容，但开发模式会对缺少 `status` 的 data wrapper 报警。
- F020：runtime log fallback 显式带 `log_fetch_failed=true`，不会再像真实 sandbox/OpenClaw 日志。
- F021：Python strategy runner 遇到非 `Signal` 返回会报 `INVALID_SIGNAL_RETURN`，不再静默归一为 HOLD。
- F022：前端 SPA catch-all 对 `/api/...` 未命中路径返回 404，不再返回普通 JSON 200。

验证更新：第二批后端默认测试全集 `130 passed`；前端 BotsPage 测试 `4 passed`；前端默认测试全集 `68 passed`；前端生产构建 `npm run build` 通过。Windows 本机仍按计划不运行 Docker Compose。

2026-06-09 云服务器测试部署已完成：

- 部署目标：`root@43.165.64.62:/root/QuantAgent`。
- 部署前备份：源码 `/root/QuantAgent.backup.20260609191645`；数据库 `/root/quantagent_db.backup.20260609191645.sql`。
- 部署补强：`docker-compose.yml` 已让 engine 读取远程 `.env`；生产镜像已复制 `migrations/`，并将 `aerich` 纳入主依赖，避免迁移文件进不了镜像。
- 远程测试部署环境：`.env` 显式设置 `QUANTAGENT_ENV=development`、`QUANTAGENT_GENERATE_SCHEMAS=false`、`QUANTAGENT_RUNTIME_SCHEMA_COMPAT=true`；本次未强行启用 `QUANTAGENT_ADMIN_TOKEN`，避免现有前端写操作被突然拦截。
- 远程构建：`docker compose build engine` 成功，前端 bundle 为 `assets/index-BUjzK2LI.js` 和 `assets/index-Dy3WH_M1.css`。
- 远程启动：首次启动暴露 Tortoise `generate_schemas` 无法迁移旧表的顺序问题；关闭 `generate_schemas` 并启用 runtime compat DDL 后，`quantagent-engine` 启动为 `healthy`。
- 远程 schema：已确认 `bot_instances.paper_config`、`exchange_adapters.testnet_verification_evidence` 和 `bot_paper_positions` 表存在。
- 远程 HTTP/API：`http://43.165.64.62:7800/` 返回 `200`；`/api/bots/` 返回 `status=success`，当前 2 个 Bot 均为 `RUNNING / SIMULATION` 且未暴露 `data_source_error`；两个 Bot 的 `paper_config` 均可见。
- 远程日志：`docker logs --tail 220 quantagent-engine 2>&1 | grep -Ei 'Traceback|UndefinedColumn|OperationalError|Application startup failed|ERROR'` 无输出。

## P0：必须优先修正

### F001 - Bot tick 信号始终由 sandbox mock 逻辑生成

位置：

- `sandbox/runner.py:585`
- `sandbox/runner.py:625`
- `sandbox/runner.py:1335`
- `sandbox/runner.py:1337`
- `sandbox/runner.py:1445`

现象：`process_task()` 处理 `tick` 时无条件调用 `build_mock_analysis()` 和 `build_mock_signal()`。即使 `USE_OPENCLAW=true`，当前逻辑也只是额外发布 OpenClaw usage 信息，没有把 tick 决策真正切到 OpenClaw 会话。启动日志也写着 `Sandbox mock trader is ready.`

漏洞：Bot 能产生 `BUY/SELL/HOLD`、触发模拟成交和收益更新，但这并不代表 OpenClaw 真实思考或回复。这个路径会让“OpenClaw 交易员已运行”的事实失真。

建议修复：

- 把 tick 分成 `mock_trader` 和 `openclaw_trader` 两条显式路径。
- `USE_OPENCLAW=true` 时必须调用 OpenClaw 并要求 transcript/session id；失败就返回 `analysis_failed` 或 `signal_blocked`，不要回退为 mock 信号。
- `USE_OPENCLAW=false` 时只允许明确标记为 `mock_trader` 的 Bot 生成 mock 信号；默认应不交易。
- 所有 signal payload 写入 `decision_source`：`openclaw`、`mock_runner`、`manual_tool`、`system_blocked`。

验收标准：

- OpenClaw 启用时，tick -> signal 必须能追踪到 transcript。
- OpenClaw 关闭时，除非 Bot 明确配置 mock trader，否则 tick 不得生成交易信号。
- UI 和日志必须显示信号来源。

### F002 - OpenClaw 关闭时仍会写出“真实 Python 策略 artifact”

位置：

- `sandbox/runner.py:722`
- `sandbox/runner.py:760`

现象：`handle_strategy_generation_request()` 在 `not USE_OPENCLAW` 时调用 `write_fallback_python_strategy()`，写出一份 EMA/MACD Python 策略文件，source 标记为 `sandbox_fallback_python_strategy_writer`。

漏洞：用户要求 OpenClaw 写策略时，系统可能在 OpenClaw 未参与的情况下生成一个看似完整、可校验、可回测的策略文件。这违反“OpenClaw 必须写出真实 `.py` 文件”的业务事实，因为写作者其实是本地 fallback 模板。

建议修复：

- 默认禁用该 fallback writer。
- OpenClaw 不可用时返回 `NEEDS_OPENCLAW` / `AUTHORING_BLOCKED`，并记录缺少 OpenClaw 的具体原因。
- 如果保留模板生成，只能作为显式按钮或开发工具：`Create baseline template`，不能冒充 OpenClaw 产物。
- strategy version 增加 `author_type`：`openclaw`、`manual`、`system_template`。

验收标准：

- `USE_OPENCLAW=false` 的 strategy authoring request 不会产生 active strategy。
- 模板策略不能自动进入 backtest gate，除非用户显式选择“以模板创建”。

### F003 - strategy artifact 文件读取失败后接受 payload 内联源码

位置：

- `quantagent/core/result_bridge.py:34`
- `quantagent/core/result_bridge.py:342`
- `quantagent/core/result_bridge.py:344`
- `quantagent/core/result_bridge.py:351`

现象：`_record_strategy_artifact()` 优先读 artifact path；如果读取失败，但 payload 里有 `content` / `artifact_content` / `source_code`，系统会继续使用内联源码，并记录 `strategy_artifact_content_fallback_used`。

漏洞：平台要求 OpenClaw 在 Bot state 目录写真实 `.py` 文件。但这个 fallback 允许“没有 artifact 文件”也继续校验、回测、甚至激活策略。审计时很难证明策略文件确实由 sandbox/OpenClaw 写入。

建议修复：

- 默认把 artifact path 读取失败视为策略生成失败。
- 内联源码只允许用于手工 API 或 dev-only endpoint，且不得自动激活。
- backtest metrics 和 strategy version 必须记录 `artifact_path_verified=true/false`。

验收标准：

- artifact 文件缺失时，策略状态为 `VALIDATION_FAILED` 或 `ARTIFACT_MISSING`。
- 不存在 `artifact_path_verified=false` 但 active 的策略版本。

### F004 - JSON DSL 策略回测和运行触发实际使用固定 MACD/EMA/RSI 逻辑

位置：

- `quantagent/services/strategy_engine.py:158`
- `quantagent/services/strategy_engine.py:277`
- `quantagent/services/strategy_engine.py:781`
- `quantagent/services/strategy_engine.py:1097`
- `quantagent/services/market_data.py:224`
- `quantagent/services/market_data.py:492`

现象：旧 JSON DSL 路径会通过 `build_strategy_candidate()` / `coerce_strategy_candidate()` 填补成固定 MACD 策略；`execute_mvp_backtest()` 和 `evaluate_strategy_trigger()` 也没有真正解释任意 JSON 策略，只使用固定 MACD/EMA/RSI 条件。

漏洞：一个看似由用户或 AI 定义的 JSON 策略，实际回测和运行可能不是它自己声明的规则。这样会让“策略已通过回测”和“策略正在按定义运行”的事实不成立。

建议修复：

- 新策略主路径只保留 Python strategy artifact。
- JSON DSL 标记为 `legacy_mvp_macd_only`，UI 和 API 明确展示限制。
- 如果继续支持 JSON DSL，就实现真实解释器，并用同一解释器服务回测与运行触发。
- `coerce_strategy_candidate()` 不应把缺字段的候选策略补成可通过策略；缺字段应失败并反馈给 OpenClaw。

验收标准：

- 任意 JSON DSL 策略的回测逻辑与运行触发逻辑一致。
- 不完整候选策略不会被补成可激活策略。

### F005 - Agent tool code 可选择宿主机 subprocess 执行，且分析状态可能被宽松标为 PASSED

位置：

- `quantagent/api/routers/agent_tools.py:29`
- `quantagent/api/routers/agent_tools.py:56`
- `quantagent/services/agent_tools.py:1150`
- `quantagent/services/agent_tools.py:1290`
- `quantagent/services/agent_tools.py:1299`
- `quantagent/services/agent_tools.py:1503`
- `quantagent/services/agent_tools.py:1523`

现象：`/api/agent-tools/run-code` 接受 `executor="subprocess"`，会在宿主机 Python 子进程执行代码。`classify_analysis_status()` 在没有结构化 `analysis_report` 的情况下，只要存在 tool calls，也可能标为 `PASSED`。

漏洞：这是安全边界和业务事实双重问题。OpenClaw 或外部调用者可以请求 host subprocess；同时“工具跑过”会被当成“分析通过”，不等于分析结论可靠。

建议修复：

- 删除或默认禁用 `subprocess` executor，只保留 Docker executor。
- run-code endpoint 增加认证、权限和 CSRF/来源控制。
- Docker runner 也应限制网络，只允许访问 engine RPC；不要共享默认 compose 网络上的其他服务，除非明确需要。
- `PASSED` 只能来自结构化 `analysis_report.status == "passed"` 或强校验字段，不得仅凭 tool calls。

验收标准：

- 非开发环境无法使用 subprocess。
- 没有结构化 analysis report 的 run 只能是 `INCOMPLETE` / `NEEDS_REVIEW`。

### F006 - 实盘 readiness 判定与当前 active strategy 不强绑定

位置：

- `quantagent/api/routers/bots.py:1312`
- `quantagent/api/routers/bots.py:1313`
- `quantagent/api/routers/bots.py:1318`
- `quantagent/api/routers/bots.py:1319`
- `quantagent/services/live_execution.py:6`

现象：当前 live start 被锁住，这是安全兜底。但 readiness 中的 `passed_real_backtest` 是检查该 Bot 是否存在任意非 mock 的 PASSED backtest；`paper_verified` 只检查是否存在任意 TradeLog。

漏洞：未来解锁实盘时，一个旧策略、旧数据源或旧交易所的 PASSED 记录可能满足条件；任意一条 paper trade 也可能被当成 paper 验证。这不足以证明当前 active strategy、当前 Bot 配置和当前交易所适配器可实盘。

建议修复：

- readiness 改用 `latest_backtest_for_bot_source()` / `is_backtest_compatible_with_bot()` 这类兼容性 gate，并绑定 active version id、dataset key、symbol、timeframe、provider、exchange。
- paper verified 应要求完整闭环：signal -> risk -> order intent -> paper ledger -> pnl/reconciliation，且达到最小运行时长或交易数。
- testnet verified 应保存订单 ID、成交 ID、撤单/对账证据，而不是只靠确认布尔值。

验收标准：

- 切换 active strategy、symbol、timeframe、data source 后，旧 readiness 自动失效。
- live readiness 页面能列出每个 gate 的证据对象。

## P1：建议尽快修正

### F007 - 启动时自动建表和 ALTER TABLE，绕过迁移审查

位置：

- `run.py:29`
- `run.py:57`
- `run.py:61`
- `run.py:73`
- `run.py:90`
- `run.py:196`
- `run.py:217`
- `run.py:251`
- `run.py:325`

现象：`register_tortoise(... generate_schemas=True)` 加上 `ensure_runtime_schema()` 在应用启动时自动建表、加列、迁移密钥字段。

漏洞：开发期方便，但生产或准生产会让 schema 漂移绕过 Aerich 审查。交易、实盘订单、密钥、agent runs 这类表不应靠启动脚本静默变更。

建议修复：

- 生产关闭 `generate_schemas` 和 `ensure_runtime_schema()`。
- 将所有 DDL 转成 Aerich migration。
- 启动时只做 schema version 检查，缺迁移则 fail fast。

### F008 - 数据源缺失或禁用时静默回退到默认数据源

位置：

- `quantagent/services/data_sources.py:91`
- `quantagent/services/data_sources.py:116`
- `quantagent/services/data_sources.py:119`
- `quantagent/services/data_sources.py:126`
- `quantagent/services/data_sources.py:130`
- `quantagent/services/data_sources.py:133`

现象：Bot 指定的数据源不存在、禁用或与配置不匹配时，`resolve_bot_data_source()` 会回退到默认数据源。

漏洞：用户以为 Bot 使用某个 CCXT 或 mock 场景，实际可能跑了默认源。回测、运行、图表和统计的业务事实都会偏移。

建议修复：

- 显式指定 `data_source_id` 时，缺失或禁用必须报错。
- 只有 `inherit_global=true` 才允许使用默认数据源。
- 所有 backtest/run metrics 保留 `requested_data_source_id` 和 `resolved_data_source_id`。

### F009 - 行情不足时返回 synthetic dataset，容易隐藏真实数据缺口

位置：

- `quantagent/services/strategy_engine.py:1006`
- `quantagent/services/strategy_engine.py:1075`

现象：无法从 DB、mock、CCXT、tick events 等来源拿到足够数据后，`load_backtest_candles()` 返回 `synthetic_candles()` 和 `synthetic_test_dataset`。

漏洞：虽然当前 synthetic candles 数量通常不足以通过 220 根门槛，但这仍然会创建一条“基于 synthetic_test_dataset 的回测结果”，容易让用户忽略真实数据缺口。

建议修复：

- 数据缺失时默认返回 `DATA_UNAVAILABLE`，不要生成 synthetic backtest result。
- synthetic 只作为显式测试 fixture，用 `test_mode=true` 标记。
- UI 对 synthetic result 使用单独警告色，不与真实/Mock provider 混排。

### F010 - Paper account 和收益统计不是完整仓位模型

位置：

- `quantagent/services/paper_account.py:16`
- `quantagent/services/paper_account.py:52`
- `quantagent/services/paper_account.py:79`
- `quantagent/api/routers/analysis.py:29`
- `quantagent/api/routers/analysis.py:79`
- `quantagent/api/routers/bots.py:740`
- `quantagent/api/routers/bots.py:1313`

现象：读取分析页会创建默认 10,000 USDT paper account；SELL 直接增加现金，没有完整持仓、均价、空仓/多仓、未实现盈亏、手续费和滑点模型；`max_drawdown` 写死为 `0.0`。

漏洞：有交易记录和现金变动，但不等于模拟交易事实可靠。paper verified、收益曲线和风险统计会过于乐观或错误。

建议修复：

- 引入 paper positions、fills、realized/unrealized PnL、fee/slippage 模型。
- 读接口不要创建账户；账户创建应是 Bot 初始化或显式动作。
- `paper_verified` 绑定完整 ledger + position reconciliation，不要只看 TradeLog 是否存在。

### F011 - News real/mock 边界不完整

位置：

- `plugins/builtin/news.py:18`
- `plugins/builtin/news.py:41`
- `quantagent/api/routers/news.py:83`
- `quantagent/api/routers/news.py:87`
- `quantagent/services/news_context.py:53`
- `quantagent/services/news_context.py:100`

现象：News 插件声明支持 real/mock，但 real provider 只有配置和 API 插入路径；mock profile 下插入事件会调用 `release_mock_news()` 生成固定 mock 新闻，而不是保存用户 payload 的 headline/source。

漏洞：新闻来源可能被混淆。用户插入的新闻 payload 在 mock profile 下不会按原文入库，真实新闻能力也还不是完整 provider。

建议修复：

- mock replay、manual insert、real provider ingestion 分成不同 event source。
- mock profile 下手动插入应明确拒绝或标记 `manual_mock_event`，不要替换成固定模板。
- real provider 未实现前 UI 标记为 `configured only / not polling`。

### F012 - Basic 插件方法名像真实账户/下单，但返回 mock 字符串

位置：

- `plugins/builtin/basic.py:76`
- `plugins/builtin/basic.py:81`
- `plugins/builtin/basic.py:86`
- `plugins/builtin/basic.py:92`

现象：`get_account_balance()` 返回硬编码余额；`place_market_order()` 返回 “Order intent recorded...” 字符串，但不创建订单 intent、trade log 或风险审计事件。

漏洞：插件名称和方法名让调用者以为它代表真实账户或真实下单意图，但实际只是示例文本。

建议修复：

- 重命名为 `demo_get_account_balance` / `demo_place_market_order`，或移动到 `examples`。
- 如果保留为平台能力，必须接入 QuantAgent order intent API 和 audit log。

### F013 - Bot sandbox 启动依赖硬编码 image/network，并放宽目录权限到 777

位置：

- `quantagent/core/bot_manager.py:56`
- `quantagent/core/bot_manager.py:58`
- `quantagent/core/bot_manager.py:63`
- `quantagent/core/bot_manager.py:68`
- `quantagent/core/bot_manager.py:76`

现象：BotManager 使用 `quantagent-sandbox:latest`、`quantagent_default`、`QUANTAGENT_HOST_ROOT` 或 `os.getcwd()`，并对 container state dir 执行 `chmod 0o777`。

漏洞：Compose project name、部署目录、镜像 tag 一变就失败；777 权限也不适合作为长期方案。

建议修复：

- 镜像、网络、host root、container user/group 进入配置。
- 使用固定非 root UID/GID 和最小目录权限。
- 启动失败时返回结构化诊断：image missing、network missing、permission denied。

### F014 - 本地配置 JSON 读取失败静默返回默认值

位置：

- `quantagent/services/config_files.py:39`
- `quantagent/services/config_files.py:46`

现象：`read_json_file()` 对所有异常返回 default。

漏洞：配置文件损坏、JSON 格式错误、权限错误都会被吞掉，系统继续使用默认配置。Bot 级 OpenClaw enable、market/risk/model 绑定等可能悄悄失效。

建议修复：

- 文件不存在可以返回默认值。
- JSON parse error / permission error 必须记录高优先级事件并阻止相关 Bot 启动。
- 写配置时使用原子写和 `.bak`。

### F015 - 密钥加密使用自定义 XOR stream，且可能回退到开发默认 key

位置：

- `quantagent/services/secret_box.py:10`
- `quantagent/services/secret_box.py:24`
- `quantagent/services/secret_box.py:34`
- `quantagent/services/secret_box.py:37`

现象：密钥加密基于 HMAC 派生 XOR stream；master key 来自 `ENCRYPTION_KEY`、`JWT_SECRET`，否则是 `"quantagent-dev-secret"`。旧 plaintext 值会原样解密返回。

漏洞：自定义加密不如标准 AEAD；生产若缺少 ENCRYPTION_KEY/JWT_SECRET，等于用公开默认 key。plaintext legacy 兼容也可能让密钥长期明文存在。

建议修复：

- 使用标准库或成熟依赖的 AEAD，例如 Fernet/AES-GCM/libsodium。
- 生产启动强制要求 `ENCRYPTION_KEY`。
- 增加密钥轮换和 legacy plaintext migration 状态；迁移完成后拒绝 plaintext。

### F016 - API 基本无认证边界，CORS 过宽

位置：

- `quantagent/api/core.py:35`
- `quantagent/api/core.py:36`
- `quantagent/api/routers/agent_tools.py:56`

现象：CORS 允许 `*` 且 `allow_credentials=True`；routers 中基本没有 auth dependency；agent code endpoint 可直接调用。

漏洞：这不只是兜底问题，而是权限事实不成立。尤其涉及模型 key、交易所适配器、Bot 启停、agent code 执行和未来实盘操作。

建议修复：

- 增加认证/会话/管理员权限模型。
- CORS 改为显式 allowlist。
- 高风险 endpoint 增加操作确认、审计事件和权限 scope。

### F017 - 模型 fallback 会自动猜 OpenAI-compatible provider 的模型

位置：

- `quantagent/services/model_runtime.py:105`
- `quantagent/services/model_runtime.py:123`
- `quantagent/api/routers/models.py:77`
- `quantagent/api/routers/models.py:102`

现象：没有手工 fallback rows 时，系统会从已有 OpenAI-compatible provider 自动生成候选；没有模型列表时可能使用 `"gemini-3.5-flash"`。默认模型组也会自动创建 Gemini Hybrid。

漏洞：fallback 本身合理，但自动猜模型可能导致请求发给用户没有明确配置过的模型名，失败时又触发更多 fallback。

建议修复：

- 自动候选只允许来自已验证模型列表。
- 默认组应标记 `unverified_builtin`，首次使用前要求测试。
- fallback 结果必须在 transcript 和 UI 上显示 primary/fallback 模型链路。

## P2：需要标记、收敛或补测试

### F018 - `MockOpenClawAgent` 服务草稿容易被误用

位置：

- `quantagent/services/bot/manager.py:13`
- `quantagent/services/bot/manager.py:24`
- `quantagent/services/bot/manager.py:61`
- `quantagent/services/bot/manager.py:85`

现象：存在一个未接入主路径的 Bot manager 草稿，价格工具返回 `65000.0`，`think_and_act()` 是空实现。

建议：如果已废弃，移动到 `experimental/` 或删除；如果未来要用，先改名为 mock/demo，并加测试确保主路由不会误导入。

### F019 - 前端 `unwrapApiData()` 会掩盖 API 响应结构不统一

位置：

- `frontend/src/services/apiClient.ts:5`

现象：前端会自动 unwrap 任意带 `data` 的对象，兼容 `{status,data}` 和裸 payload。

建议：短期可保留；中期应统一后端响应结构，并让前端在开发模式对异常形状报警。

### F020 - 前端 runtime log fallback 可能把“取日志失败”展示成日志对象

位置：

- `frontend/src/pages/BotsPage.tsx:392`
- `frontend/src/pages/BotsPage.tsx:404`
- `frontend/src/pages/BotsPage.tsx:579`
- `frontend/src/pages/BotsPage.tsx:589`

现象：日志接口失败时，前端构造 fallback log 对象显示错误。

建议：保留，但 UI 必须清楚显示 `log_fetch_failed`，不要让用户误认为这是 sandbox/OpenClaw 的真实日志。

### F021 - 策略 runner 把非 Signal 输出归一为 HOLD

位置：

- `quantagent_strategy/runner.py` 中 `_normalize_signal`。

现象：策略返回非 Signal 时会安全地变成 HOLD。

建议：作为安全兜底可以保留，但校验/回测报告应计为 `INVALID_SIGNAL_RETURN`，不要让坏策略只是静默 HOLD。

### F022 - API catch-all 对 `/api` 未命中路径返回普通 JSON

位置：

- `quantagent/api/core.py` 中 `catch_all`。

现象：SPA fallback 捕获非 API path 是合理的；但如果 `/api/...` 未命中被 catch-all 返回普通 dict，可能不是标准 404。

建议：确认实际 FastAPI 路由优先级；如果存在 200 fallback，改为 `HTTPException(404)`。

## KEEP：可以保留，但要明确标记

### K001 - Mock market provider 是正式测试数据源

位置：

- `quantagent/services/market_data.py:291`
- `quantagent/services/market_data.py:436`
- `quantagent/services/market_data.py:742`

判断：Mock 行情是项目约定的正式测试源，不应删除。要做的是防止 mock 与 real 混淆。

建议：继续在 event、metrics、UI 中保留 `provider=mock`、`source=mock:<scenario>`、scenario、seed、position。

### K002 - Model fallback 对限流/5xx 的降级是合理能力

位置：

- `sandbox/runner.py:270`
- `sandbox/runner.py:295`
- `sandbox/runner.py:1178`
- `sandbox/runner.py:1250`

判断：模型临时失败时 fallback 是合理的，但必须可审计。

建议：保留 `_openclaw_meta.fallback_used`，并在 UI/transcript 中展示 primary error、fallback provider/model、scene。

### K003 - Python strategy runtime 默认 Docker sandbox 是正确方向

位置：

- `quantagent/services/python_strategy_runtime.py`

判断：默认 Docker、read-only、network disabled、tmpfs、timeout 是正确安全方向。`QUANTAGENT_STRATEGY_ALLOW_LOCAL=true` 只应作为开发开关。

建议：生产启动时强制 `QUANTAGENT_STRATEGY_ALLOW_LOCAL=false`。

### K004 - pandas-ta 到 pandas-ta-classic 的导入兼容可以保留

位置：

- `quantagent_strategy/indicators.py`

判断：这是依赖兼容 fallback，不会伪造交易事实。

建议：缺依赖时报错应清晰，避免指标返回空值。

### K005 - i18n 默认 zh-CN fallback 可以保留

位置：

- `frontend/src/i18n/index.tsx:18`

判断：语言 fallback 不影响交易事实。保留即可。

### K006 - live start 目前硬锁是正确的安全兜底

位置：

- `quantagent/api/routers/bots.py:1468`

判断：当前实盘执行适配器/对账服务未完成，阻止 LIVE 启动是正确的。问题在于未来解锁前 readiness 必须升级。

## 建议修复顺序

1. 先修业务事实：F001、F002、F003、F004。目标是“不真实 OpenClaw、不真实策略、不真实 DSL，不得产生可信交易/回测结果”。
2. 再修安全边界：F005、F015、F016。目标是 agent code、密钥、CORS/auth 不再靠约定兜底。
3. 再修数据可信度：F008、F009、F010、F011、F006。目标是数据源、新闻、paper account、live readiness 都能绑定证据。
4. 最后修基础设施一致性：F007、F013、F014、F017、F019、F020。

## 给你检查的决策清单

- [ ] 是否彻底禁用 OpenClaw 关闭时的 fallback strategy writer？
- [ ] 是否允许 mock trader 自动生成交易信号，还是必须用户显式开启？
- [ ] JSON DSL 是否直接废弃，只保留 Python strategy artifact？
- [ ] agent tool 是否完全禁止 host subprocess？
- [ ] 是否马上引入认证，还是先只保护高风险 API？
- [ ] 数据源缺失时是 fail fast，还是允许继承全局默认？
- [ ] synthetic candles 是否只保留在测试里？
- [ ] paper account 是否现在就升级为 position/ledger/reconciliation 模型？
- [ ] live readiness 是否现在实现完整 gate，即使 live start 仍锁住？
- [ ] 启动时自动改库是否立即迁移到 Aerich？

## 未做的验证

- 已运行后端 `pytest`：默认测试全集 `130 passed`。
- 已运行前端生产构建：`npm run build` 通过。
- 已运行前端默认测试全集：`68 passed`。
- 没有在 Windows 本机运行 Docker Compose；这是当前计划的明确边界。
- 已在云服务器执行 Docker engine 构建、启动、HTTP/API、schema 和日志检查。
- 尚未执行真实 OpenClaw tick 决策链路验收。
- 尚未执行策略生成/修订请求的服务器业务验收。
- 尚未由用户在浏览器里完成页面、Bot 配置、mock replay 或 simulation Bot 的手工体验验收。

这份报告现在记录了源码修复、本地轻量验证和云服务器测试部署结果；仍需要在服务器上完成至少一条 simulation/mock replay 闭环，以及真实 OpenClaw/sandbox 决策链路验收。
