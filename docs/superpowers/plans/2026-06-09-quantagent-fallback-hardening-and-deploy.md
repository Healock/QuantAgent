# QuantAgent 兜底逻辑治理与部署实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把当前本地兜底逻辑修复收敛成一个轻量验证通过的版本，再部署到云服务器作为测试部署，由服务器承担 Docker/Compose 运行验证和实际业务验收。

**Architecture:** Windows 本机不再承担 Docker/Compose 验证，只负责 Python 单元测试、插件导入和前端构建。真实运行环境放到 `root@43.165.64.62:/root/QuantAgent`，通过远程备份、源码同步、服务器 Docker Compose 构建、HTTP/API/log 检查和用户手工业务验收来完成闭环。第二批业务修复继续在本地完成轻量验证后，按批次上云测试。

**Tech Stack:** Python 3.11+、FastAPI、Tortoise ORM、Aerich、Redis、Docker Compose、React/Vite、pytest、npm。

---

## 当前状态

本地已完成报告内 F001-F022 的源码修复，但尚未部署云服务器：

- sandbox 不再在 OpenClaw 关闭时写 fallback Python strategy artifact。
- OpenClaw tick 未接真实决策时不再回退 mock BUY/SELL，而是 HOLD/block。
- ResultBridge 不再用 payload 内联源码顶替缺失 strategy artifact 文件。
- Agent code 已移除 host subprocess，保留 Docker executor。
- 显式 Bot data source 缺失或禁用时不再静默回退默认源。
- Bot 新增 `paper_config` 后端字段，支持 `initial_cash`、`currency`、`fee_rate`。
- JSON DSL 已明确降级为 `legacy_mvp_macd_only`，不完整 candidate 不再被补成默认 MACD 策略。
- synthetic backtest dataset 默认禁用，数据不足返回 `data_unavailable` / `INSUFFICIENT_DATA`。
- paper account 新增最小 position 模型，ledger、position、realized PnL 会随 paper trade 更新。
- live readiness 改为绑定 active strategy/version、当前数据源、execution profile、paper ledger/position evidence 和 testnet order-cycle evidence。
- 生产启动默认关闭 runtime DDL 和 schema autogenerate；新增显式兼容开关和 migration。
- 配置读取、密钥加密、CORS/API 写保护、模型 fallback、Basic/News 插件、runtime log fallback、Python runner 非 Signal 返回等报告项均已收敛。
- 审计报告已更新：`docs/audits/fallback-logic-audit-2026-06-08.md`。

当前状态：

- 已创建 `.venv` 并安装测试依赖。
- 第一批目标回归测试已通过：`12 passed`。
- 后端默认测试全集已通过：`130 passed`。
- 插件导入检查已通过：`plugin imports OK`。
- 前端默认测试全集已通过：`68 passed`。
- 前端生产构建已通过：`npm run build`。
- Windows 本机放弃 Docker/Compose 验证；后续 Docker 构建与运行统一在云服务器执行。
- `paper_config` 和 `bot_paper_positions` 已补 migration。
- 前端已提供 paper account 配置入口，并显示 data source resolution error。
- 云服务器尚未同步这些改动。

## 阶段 0：本地验证环境恢复

**目标：** 让本地或容器内能跑 pytest，先验证当前第一批改动。

**Files:**

- Read: `pyproject.toml`
- Read: `Dockerfile`
- Read: `docker-compose.yml`
- Test: `quantagent/test/test_agent_tools.py`
- Test: `quantagent/test/test_strategy_engine.py`
- Test: `quantagent/test/test_data_sources.py`
- Test: `quantagent/test/test_sandbox_runner.py`
- Test: `quantagent/test/test_paper_account.py`

- [x] **Step 0.1：确认 Python 是否可用**

Run:

```powershell
Get-Command python,py,python3 -ErrorAction SilentlyContinue
```

Expected:

- 至少一个 Python 命令可用。
- 如果仍不可用，先安装或指定已有 Python 3.11+ 路径，不继续写业务代码。

- [x] **Step 0.2：安装测试依赖**

Run:

```powershell
python -m pip install -e ".[test]"
```

Expected:

- `quantagent` editable install 成功。
- `pytest` 可用。

- [x] **Step 0.3：运行当前新增的目标测试**

Run:

```powershell
python -m pytest `
  quantagent/test/test_agent_tools.py::test_analysis_status_fails_when_report_has_only_tool_call_observations `
  quantagent/test/test_agent_tools.py::test_agent_code_payload_rejects_subprocess_executor `
  quantagent/test/test_strategy_engine.py::test_strategy_artifact_payload_source_does_not_fallback_to_inline_content `
  quantagent/test/test_strategy_engine.py::test_strategy_artifact_payload_source_rejects_legacy_artifact_content `
  quantagent/test/test_data_sources.py `
  quantagent/test/test_sandbox_runner.py `
  quantagent/test/test_paper_account.py `
  -q
```

Expected:

- 所有目标测试通过。
- 如果失败，先修当前第一批改动，不进入阶段 1。

- [x] **Step 0.4：运行后端单元测试全集**

Run:

```powershell
python -m pytest -q
```

Expected:

- 后端单元测试通过。
- 需要 Docker/Redis/PostgreSQL 的测试应保持 integration 标记，不混入默认单元测试。

## 阶段 1：修正第一批改动的遗留边角

**目标：** 把已改动的后端行为做完整闭环，避免“修了一半”的状态。

### Task 1.1：为 `paper_config` 添加迁移

**Files:**

- Modify: `migrations/`
- Keep: `run.py`
- Verify: `quantagent/models/bot_instance.py`

- [x] **Step 1.1.1：生成 Aerich migration**

Run:

```powershell
aerich migrate --name add_bot_paper_config
```

Expected:

- 新 migration 文件只添加 `bot_instances.paper_config`。
- 不夹带无关表结构变化。

- [x] **Step 1.1.2：审查 migration**

Check:

- `paper_config` 类型为 JSON/JSONB。
- 默认值为 `{}`。
- 不修改已有交易表和 live execution 表。

- [x] **Step 1.1.3：运行 migration 测试或至少启动 schema 检查**

Run:

```powershell
python -m pytest quantagent/test/test_paper_account.py -q
```

Expected:

- paper account 配置测试通过。

### Task 1.2：前端补 paper account 配置入口

**Files:**

- Modify: `frontend/src/pages/BotsPage.tsx`
- Modify: `frontend/src/i18n/locales/zh-CN.properties`
- Modify: `frontend/src/i18n/locales/en-US.properties`
- Modify: `frontend/src/i18n/locales/ja-JP.properties`
- Test: `frontend/src/pages/BotsPage.test.tsx`

- [x] **Step 1.2.1：在 Bot 表单状态中加入 `paper_config`**

Desired payload:

```ts
paper_config: {
  initial_cash: number;
  currency: string;
  fee_rate: number;
}
```

Expected:

- 创建/更新 Bot 时会带上 `paper_config`。
- 未填写时保留后端默认值。

- [x] **Step 1.2.2：在 Bot 配置 UI 中增加模拟账户配置区域**

Fields:

- 初始资金：`initial_cash`
- 币种：`currency`
- 手续费率：`fee_rate`

Expected:

- 明确标识这是 paper/simulation account，不是实盘账户。
- 不与 risk config 混在一起。

- [x] **Step 1.2.3：补前端测试**

Run:

```powershell
cd frontend
npm test -- BotsPage
```

Expected:

- Bot 编辑时 payload 包含 `paper_config`。

### Task 1.3：数据源 fail-fast 的 UI 表达

**Files:**

- Modify: `frontend/src/pages/BotsPage.tsx`
- Modify: `frontend/src/pages/ConversationPage.tsx`
- Modify: `frontend/src/i18n/locales/*.properties`

- [x] **Step 1.3.1：显示 `data_source_error`**

Expected:

- Bot 列表和 Bot 详情能看到数据源错误。
- Start 按钮附近显示“先修复数据源配置”。

- [x] **Step 1.3.2：避免用户误以为系统正在使用默认源**

Expected:

- 有 `data_source_error` 时，不显示 resolved source 为 default。
- 市场/回测工具提示配置错误。

## 阶段 2：第二批核心业务修复

**目标：** 继续处理审计报告里剩下的高风险问题，但不一次性重构全系统。

### Task 2.1：JSON DSL 降级为明确 legacy 路径

**Files:**

- Modify: `quantagent/services/strategy_engine.py`
- Modify: `quantagent/services/market_data.py`
- Modify: `quantagent/api/routers/bots.py`
- Modify: `frontend/src/pages/StrategiesPage.tsx`
- Test: `quantagent/test/test_strategy_engine.py`

- [x] **Step 2.1.1：给 JSON DSL 回测 metrics 加 legacy 标记**

Expected metrics:

```json
{
  "strategy_runtime": "legacy_mvp_macd_only",
  "strategy_runtime_warning": "JSON DSL is interpreted by the legacy MVP MACD/EMA/RSI runtime."
}
```

- [x] **Step 2.1.2：运行触发路径也带相同标记**

Expected:

- `evaluate_strategy_trigger()` 返回 payload 中包含 `strategy_runtime=legacy_mvp_macd_only`。

- [x] **Step 2.1.3：阻止不完整 JSON candidate 被补成有效策略**

Expected:

- 缺少必要字段的 JSON candidate 返回 validation error。
- OpenClaw 修订请求收到具体错误，而不是被 `coerce_strategy_candidate()` 补成默认 MACD 策略。

### Task 2.2：paper account 升级为配置化账户 + 最小持仓模型

**Files:**

- Modify: `quantagent/models/paper_account.py`
- Modify: `quantagent/services/paper_account.py`
- Modify: `quantagent/api/routers/analysis.py`
- Modify: `quantagent/api/routers/bots.py`
- Test: `quantagent/test/test_paper_account.py`

- [x] **Step 2.2.1：新增 paper position 模型**

Fields:

- bot/account
- symbol
- side
- quantity
- average_price
- realized_pnl
- updated_at

- [x] **Step 2.2.2：BUY/SELL 更新 position**

Expected:

- BUY 增加多头仓位或降低空头。
- SELL 减少多头或增加空头，必须按当前项目约定决定是否允许裸空。
- 手续费使用 `paper_config.fee_rate`。

- [x] **Step 2.2.3：分析页收益改为现金 + 未实现盈亏**

Expected:

- `total_current_cash` 不再被当作总权益。
- 增加 `equity`、`unrealized_pnl`、`position_count`。

### Task 2.3：live readiness 绑定当前证据链

**Files:**

- Modify: `quantagent/api/routers/bots.py`
- Modify: `quantagent/services/live_execution.py`
- Test: `quantagent/test/test_strategy_engine.py`
- Create: `quantagent/test/test_live_readiness.py`

- [x] **Step 2.3.1：readiness 使用 Bot-specific backtest gate**

Required functions:

- `latest_backtest_for_bot_source()`
- `is_backtest_compatible_with_bot()`

Expected:

- 只有当前 active strategy/version/source/symbol/timeframe/risk profile 匹配时，strategy gate 才通过。

- [x] **Step 2.3.2：paper verified 不再只看任意 TradeLog**

Expected:

- 需要完整 paper ledger entry。
- 需要至少一次 signal -> trade -> ledger -> pnl 更新链路。

- [x] **Step 2.3.3：testnet verified 记录证据**

Expected:

- 保存 exchange、testnet order id、created/cancelled/fill/reconcile 信息。
- 单纯布尔确认不足以通过。

### Task 2.4：Basic 插件定位

**Files:**

- Modify: `plugins/builtin/basic.py`
- Modify: `README.md` or `docs/`
- Test: `quantagent/test/test_plugins_basic.py`

- [x] **Step 2.4.1：确认 Basic 插件是否被主流程调用**

Run:

```powershell
rg -n "get_account_balance|place_market_order|plugins.builtin.basic|basic.py" .
```

Expected:

- 列出所有调用点。
- 如果没有主流程依赖，把它明确标记为 demo plugin。

- [x] **Step 2.4.2：demo 化 mock 方法**

Expected:

- `get_account_balance` 改名或返回文案明确包含 demo/mock。
- `place_market_order` 不再暗示已记录 order intent。

### Task 2.5：News 插件保持低优先级但补状态标记

**Files:**

- Modify: `plugins/builtin/news.py`
- Modify: `quantagent/api/routers/news.py`
- Modify: `quantagent/services/news_context.py`

- [x] **Step 2.5.1：real provider 未完成时明确标记**

Expected:

- UI/API 返回 `real_provider_status=configured_not_polling`。
- 不假装 real news polling 已完成。

- [x] **Step 2.5.2：mock/manual/real source 分清**

Expected:

- mock replay event、manual insert event、real ingestion event 的 source 不混用。

## 阶段 3：本地发布候选验证

**目标：** 形成一个可以上云测试的本地候选版本。本机不运行 Docker/Compose。

- [x] **Step 3.1：后端测试**

Run:

```powershell
python -m pytest -q
```

Expected:

- 所有默认单元测试通过。

- [x] **Step 3.2：插件导入检查**

Run:

```powershell
python -c "import importlib; importlib.import_module('plugins.builtin.news'); print('news import OK')"
python -c "import importlib; importlib.import_module('plugins.builtin.basic'); print('basic import OK')"
```

Expected:

- 两个插件导入成功。

- [x] **Step 3.3：前端构建**

Run:

```powershell
cd frontend
npm install
npm run build
```

Expected:

- Vite build 成功。

- [x] **Step 3.4：确认本机跳过 Docker 验证**

Run:

```powershell
Get-Command docker,docker-compose -ErrorAction SilentlyContinue
```

Expected:

- 允许为空；Windows 本机不要求安装 Docker/WSL。
- 如果命令存在，也不在本机执行 `docker compose build`，避免引入额外环境变量。

- [x] **Step 3.5：整理服务器部署前检查清单**

Check:

- 后端 `pytest` 已通过。
- 插件导入已通过。
- 前端 build 已通过，或本批没有前端改动。
- 涉及数据库字段时已明确 migration/runtime schema 策略。
- 本批变更和未验证风险已写入审计报告。

Expected:

- 可以进入服务器测试部署。

- [x] **Step 3.6：更新审计报告状态**

Modify:

- `docs/audits/fallback-logic-audit-2026-06-08.md`

Expected:

- 标记已修复、部分修复、暂缓。
- 保留未验证项。

## 阶段 4：云服务器测试部署与业务验收

**目标：** 只在阶段 3 通过后部署到 `root@43.165.64.62:/root/QuantAgent`，作为测试部署让服务器执行 Docker/Compose 验证，并让用户亲自检查业务链路。

### Task 4.1：部署前远程备份

- [x] **Step 4.1.1：确认远程容器状态**

Run on remote:

```bash
cd /root/QuantAgent
docker compose ps
```

Expected:

- 记录当前 engine/db/redis 状态。
- 2026-06-09 已记录：`quantagent-engine`、`quantagent-postgres`、`quantagent-redis`、`quantagent-docs` 均处于运行状态；部署前 engine 为 healthy。

- [x] **Step 4.1.2：备份远程源码和数据库**

Expected:

- 源码备份：`/root/QuantAgent.backup.<timestamp>`
- 数据库备份：`/root/quantagent_db.backup.<timestamp>.sql`
- 2026-06-09 已完成：源码备份 `/root/QuantAgent.backup.20260609191645`；数据库备份 `/root/quantagent_db.backup.20260609191645.sql`。

### Task 4.2：同步源码

- [x] **Step 4.2.1：同步源文件，不同步生成物**

Exclude:

- `node_modules`
- `frontend/dist`
- `__pycache__`
- `.pytest_cache`
- 本地 `.env`

Expected:

- 远程 `/root/QuantAgent` 拿到当前源码。
- 2026-06-09 已完成：排除本地 `.env`、`.venv`、`node_modules`、`frontend/dist`、缓存和本地 `data` 后同步；远程 `.env` 和 `data` 已保留。

### Task 4.3：远程构建与启动

- [x] **Step 4.3.1：构建 engine**

Run on remote:

```bash
cd /root/QuantAgent
docker compose build engine
```

Expected:

- build 成功。
- 2026-06-09 已完成：`docker compose build engine` 成功，前端 bundle 构建为 `index-BUjzK2LI.js` / `index-Dy3WH_M1.css`。

- [x] **Step 4.3.2：启动 engine**

Run on remote:

```bash
cd /root/QuantAgent
docker compose up -d engine
```

Expected:

- engine 容器启动。
- health 变为 healthy。
- 2026-06-09 已完成：首次启动暴露 Tortoise `generate_schemas` 与旧库迁移顺序冲突；已将远程测试部署 `.env` 设置为 `QUANTAGENT_GENERATE_SCHEMAS=false`、`QUANTAGENT_RUNTIME_SCHEMA_COMPAT=true`，重新启动后 engine health 为 `healthy`。

### Task 4.4：部署后检查

- [x] **Step 4.4.1：检查 HTTP**

Run:

```bash
curl -sS -o /dev/null -w "%{http_code}\n" http://127.0.0.1:7800/
```

Expected:

- `200`
- 2026-06-09 已完成：服务器本机 `http://127.0.0.1:7800/` 返回 `200`，外网 `http://43.165.64.62:7800/` 返回 `200`。

- [x] **Step 4.4.2：检查 Bot API**

Run:

```bash
curl -sS http://127.0.0.1:7800/api/bots/
```

Expected:

- 返回 JSON。
- 如果出现 `data_source_error`，记录具体 Bot，先不启动这些 Bot。
- 2026-06-09 已完成：`/api/bots/` 返回 `status=success`，当前 2 个 Bot 均为 `RUNNING / SIMULATION`，未暴露 `data_source_error`。

- [x] **Step 4.4.3：检查日志**

Run:

```bash
docker logs --tail 120 quantagent-engine
```

Expected:

- 没有启动异常。
- 没有 schema 错误。
- 2026-06-09 已完成：`docker logs --tail 220 quantagent-engine 2>&1 | grep -Ei 'Traceback|UndefinedColumn|OperationalError|Application startup failed|ERROR'` 无输出；启动日志显示 `Application startup complete`。

### Task 4.5：服务器业务验收

- [x] **Step 4.5.1：检查前端页面可访问**

Open:

```text
http://43.165.64.62:7800/
```

Expected:

- 页面能打开。
- 前端加载的是新版本 bundle。
- 控制台不出现阻塞性 API 错误。
- 2026-06-09 已完成自动检查：页面 HTTP `200`，HTML 引用新 bundle `assets/index-BUjzK2LI.js` 和 `assets/index-Dy3WH_M1.css`。浏览器控制台仍需人工检查。

- [x] **Step 4.5.2：检查 Bot 列表和数据源错误**

User action:

- 打开 Bot 页面。
- 检查每个 Bot 是否出现 `data_source_error`。

Expected:

- 有错误的 Bot 暂不启动。
- 先修复数据源绑定或切换为继承全局数据源。
- 2026-06-09 已完成 API 检查：`多因子bot`、`Mock` 均未返回 `data_source_error`。

- [ ] **Step 4.5.3：检查 OpenClaw/sandbox 信号来源**

User action:

- 启动一个 simulation Bot。
- 推进 mock 行情或等待一次 tick。
- 查看 Bot 事件日志和 runtime logs。

Expected:

- 如果 OpenClaw tick 决策未接入，事件应显示 `decision_source=system_blocked` 且 signal 为 `HOLD`。
- mock 信号必须显示 `decision_source=mock_runner`，不能伪装成 OpenClaw 真实决策。

- [ ] **Step 4.5.4：检查策略 artifact gate**

User action:

- 触发一次策略生成或修订请求。
- 查看策略事件日志。

Expected:

- `USE_OPENCLAW=false` 时返回 `strategy_authoring_blocked`。
- 缺失真实 artifact 文件时不得用 payload 内联源码创建策略版本。

- [x] **Step 4.5.5：检查 paper account 配置**

User action:

- 查看 Bot 详情 API 或页面中的 `paper_config`。
- 如果前端配置入口尚未实现，用 API 检查返回值。

Expected:

- `paper_config.initial_cash`、`paper_config.currency`、`paper_config.fee_rate` 可见。
- 新建 paper account 使用配置值初始化。
- 2026-06-09 已完成 API 检查：两个 Bot 均返回 `paper_config={"initial_cash":10000.0,"currency":"USDT","fee_rate":0.0005}`；新建账户初始化仍需后续业务操作验证。

- [ ] **Step 4.5.6：用户手工确认业务体验**

Expected:

- 用户能亲自完成页面访问、Bot 配置检查、mock replay 或 simulation Bot 验收。
- 发现的问题记录到下一批本地修复清单，不在服务器上临时乱改源码。

## 暂缓项

这些不进入下一次部署批次：

- News real provider 完整实现。
- 实盘 live start 解锁。
- 商业化/多用户权限系统完整化。
- OpenClaw Dreaming 后台任务。

## 执行原则

- 每一阶段完成后先回报，不直接进入下一阶段。
- 任何测试失败先修失败，不部署。
- 任何涉及数据库变更的部署先备份。
- 任何现有 Bot 因 fail-fast 暴露配置错误，优先修配置，不恢复静默兜底。
- 服务器部署必须是一次有检查点的批量部署，不零碎上传单个文件。
- Windows 本机不再作为 Docker 验证环境；Docker/Compose 问题只在服务器上处理。
- 本次上云定位为测试部署/业务验收，不视为最终稳定发布。
