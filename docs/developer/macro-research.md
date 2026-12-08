# 宏观研究（`qa_macro`）

`qa_macro` 是平台提供的只读 MCP 工具。`qa_market` 查询特定交易所与交易对的行情，`qa_news` 查询媒体与公告。宏观查询不触发下单、风控修改、自动行情归因或会议唤醒。

## 查询与覆盖

- MCP `sources` 返回来源目录。HTTP `GET /api/macro/sources` 另外返回每个来源的启用状态。HTTP `POST /api/macro/query` 与 MCP `query` 使用相同的请求字段和结果结构。
- `start_date`、`end_date` 是首尾均包含的 UTC 日历日期，单次最多 31 天。`event_type` 可传 `CPI`、`EMPLOYMENT`、`PCE` 或 `FOMC`，也可沿用 Gate 的事件类型。`region=US` 仅保留地区已确认的美国条目。
- `mode=research` 采集当前能够取得的资料，再查询档案。历史结果可能是在本次请求中首次发现的。`mode=as_of` 查询截至 `cutoff_at` 已经观察到的版本，全程只读档案。省略 `cutoff_at` 时用任务证据时间，HTTP 使用请求时间。Mock/replay 只允许 `as_of`。
- MCP `read` 用完整的 `macro:` 证据键打开工作区冻结的快照。复核员锁定独立初判后才能读研究报告引用的快照。揭盲与终审沿用冻结数据。HTTP 查询返回同形状的数据和证据键，但冻结快照仍由 MCP 研究工作区管理。
- `sources` 字段报告各来源的覆盖状态。`ok` 表示采集器在其支持范围内完成请求，`partial` 表示覆盖受限、解析不全或结果截断，`unavailable` 表示采集失败。其余状态是 `disabled`、`not_applicable` 和 `archive_only`。空档案无法证明没有发生事件。

## 默认来源

| 来源 | 规范与范围 | 官方参考 |
| --- | --- | --- |
| `gate_info` | 默认经济日历。保留事件 ID 和源状态。日期按源提供的日历日解释，明确且无歧义的美东时钟才转换为 UTC。 | [Gate Info MCP 服务](https://api.gatemcp.ai/mcp/info)，通过 MCP `tools/list` 查看 `info_macro_get_economic_calendar` 契约 |
| `bls_cpi` | 美国 CPI-U 原始稿，解析总体季调环比与未季调同比。继续使用 BLS 原稿及 FRASER 副本。 | [BLS CPI 存档](https://www.bls.gov/bls/news-release/cpi.htm) · [FRASER CPI 新闻稿](https://fraser.stlouisfed.org/title/consumer-price-index-6838) |
| `bls_employment` | 美国 Employment Situation 原始稿，解析季调非农就业月变动和季调失业率。BLS 原站不可用时尝试 FRASER 对应报告期的副本。 | [BLS 就业新闻稿存档](https://www.bls.gov/bls/news-release/empsit.htm) · [FRASER 所载 BLS 2025 年 1 月原稿](https://fraser.stlouisfed.org/title/employment-situation-144/january-2025-681980/fulltext) |
| `bea_pce` | BEA Personal Income and Outlays 原始稿，解析总体与核心 PCE 价格指数的环比和同比。以 BEA 新闻库和有界的历史链接搜索发现新闻稿。组合月份、历史格式或特殊发布可能只有部分覆盖。 | [BEA 新闻库](https://www.bea.gov/news/archive) · [2024 年 12 月原稿](https://www.bea.gov/news/2025/personal-income-and-outlays-december-2024) |
| `fed_fomc` | 美联储日历中的会议最后一天和对应的声明。声明中可解析时保留联邦基金利率目标区间。日历只有日期时保留日级精度。页面历史范围外报告覆盖不足。 | [美联储 FOMC 日历](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm) · [2025 年 1 月 29 日声明](https://www.federalreserve.gov/newsevents/pressreleases/monetary20250129a.htm) |

## 可选来源

- OKX 设置 `QUANTAGENT_MACRO_OKX_KEY`、`QUANTAGENT_MACRO_OKX_SECRET`、`QUANTAGENT_MACRO_OKX_PASSPHRASE` 后启用签名 GET 日历。`QUANTAGENT_MACRO_OKX_HOST` 默认 `openapi.okx.com`，代码限制为预置 OKX 域名。使用独立只读凭据。采集范围为美国日历，受上游历史保留和单页上限限制。[OKX 经济日历 API](https://tr.okx.com/docs-v5/en/#rest-api-public-data-get-economic-calendar-data) · [OKX REST 鉴权](https://www.okx.com/docs-v5/en/#rest-api-authentication)
- Trading Economics 设置 `QUANTAGENT_MACRO_TE_KEY` 后启用美国日历，覆盖取决于订阅和上游返回上限。[Trading Economics 按国家和日期查询](https://docs.tradingeconomics.com/economic_calendar/country/) · [API 鉴权](https://docs.tradingeconomics.com/get_started/authentication/)
- 这些变量由 engine 进程环境提供。供应商凭据不会写入事件出处、存档 payload 或 `sources` 响应。可选源的数值保持供应商原字符串和原单位，事件与官方数据各自保留身份。

## 时间、修订与存档

- `scheduled_at` 是源日程中有时分的计划时刻。官方新闻稿声明的解禁时刻写为 `release_not_before_at`。`provider_updated_at` 是供应商记录更新时间。只有上游提供可信的实际发布时刻才填 `actual_release_at`。`observed_at` 是 QuantAgent 写档所用的观察时刻。无数据的字段返回 `null`。
- 美国 CPI 继续使用既有的地区、报告期和发布日匹配 Gate 与 BLS，保留来源、原 ID、时钟及冲突。其他来源单独保存。Gate 的 `completed` 状态不提供公布值。
- 就业新闻稿明确列出的前值和修订值按各自参考月份保存在该份新闻稿的 `values.previous` 和 `values.revised`。供应商的前值和修订字段保留原始出处。档案观察版本与统计机构修订是两套记录，旧观察版本仍能通过 `as_of` 重现。当前 CPI 和 PCE 解析范围不包含完整的历史数据修订表。
- 应用启动后默认立即采集 UTC 前两天到未来七天的窗口，随后每 900 秒轮询。用 `QUANTAGENT_MACRO_ARCHIVE_INTERVAL_SECONDS=0` 关闭轮询，其它数值最低 60 秒。重复内容不会创建新观察行。响应按事件最多返回三个可见版本，数据库保留完整观察版本。后台遗漏的历史数据可由 `research` 回查，观察时间记为实际采集时刻。
- 扩展来源时，在 `macro_research.PROVIDERS` 注册 `Provider`，并沿用统一事件字段和 `Batch` 覆盖状态。适配器应提供稳定的上游 `source_key`，保留出处，标注时间精度，限制网络请求，并添加离线 fixture。

## 中央接入

- `quantagent.api.routers.macro.router` 由主应用以 `/api/macro` 挂载，沿用现有 API 登录校验。
- 在 ORM 初始化后调用 `quantagent.services.macro_archive.start_macro_archive`，在关闭 ORM 前调用 `stop_macro_archive`。两个函数均为无参协程。
- 复用已注册的 `MacroObservation` 和迁移 `7_20261208180000_add_macro_observations.py`。
