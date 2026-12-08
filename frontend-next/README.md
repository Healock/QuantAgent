# QuantAgent 新前端

Docker 构建将新版设为首页，旧版 `frontend-legacy/` 保留在 `/legacy/`。新版使用用户提供的 NapCat WebUI 模板，包含工作台、交易员与运行日志、系统日志、AI 模型管理，以及三角色小组配置、模拟 Bot 绑定与启停、评审记录与复盘验证。没有演示登录、静态业务假数据或真实交易指令。

在 `frontend-next/` 运行：

```sh
npm ci
npm run dev
npm run build
npm test
npm run preview
```

Node 版本见 `package.json`。浏览器冒烟测试需 Python、Playwright 和 Chrome；使用本地拦截的 HTTP 测试数据，不需要启动真实后端。开发和预览服务将 `/api` 转发至本机 `127.0.0.1:7800`，需要自行启动 QuantAgent 后端。未连接时界面显示失败与重试，而不是伪造数据。独立运行 Vite 时仅提供新工作台；使用 Docker 镜像时，右上角「旧控制台」可进入仍未迁入的策略和数据源管理页面。

| 页面 | 后端接口 |
| --- | --- |
| 概览 | `GET /api/bots/`、`GET /api/sys/runtime` |
| 交易员 | `GET /api/bots/`、`GET /api/bots/{id}` |
| QuantAgent 事件 | `GET /api/bots/{id}/events` |
| Sandbox | `GET /api/bots/{id}/runtime-logs` |
| OpenClaw | `GET /api/bots/{id}/openclaw-transcripts` |
| AI 模型管理 | `/api/models/providers`、`/api/models/scenes`、`/api/models/groups` |
| 系统日志 | `GET /api/sys/logs?limit=300`、`GET /api/sys/logs/live?after=…` |

交易员旧页面仍以查询为主；小组页只对小组、显式绑定的模拟 Bot、复盘待办与验证提交写操作。AI 模型管理支持供应商、Key、拉取模型、场景与模型组；小组角色必须显式选择模型绑定。新版工作台与旧控制台共用登录会话，无需在表单中重复输入 Token。完整启用说明见项目文档的「三角色小组」。

Bot 日志只轮询当前可见来源。系统日志复用 NapCat 实时/历史标签和终端，历史取引擎内存中的最近 300 条，不是持久归档。API 请求的状态码可在 `quantagent.http` 来源查看；访问日志使用路由模板，不记录实际路径参数、查询参数、请求头或请求体，也不记录健康检查、静态资源、会话检查或日志读取请求。实时标签先显示最近 50 条记录，再通过同域 HTTP 每约 1.5 秒增量更新，不依赖 WebSocket。请求失败会自动重试，离开标签或页面时停止更新；清空实时视图不会删除服务端记录。旧版 WebSocket 接口保留。日志文本不会作为 HTML 解释。当前界面为中文，「系统管理」可退出登录或重置登录 Token。

不同页面的内容区使用轻量切换动画；查询参数变化（例如 Bot 日志标签）不会重新播放，开启「减少动态效果」时不播放切页动画。

模板来源、复用位置以及许可证见 `public/assets/notices/`。
