# QuantAgent 单 Token 登录

Docker 运行启用登录；生产模式不可关闭。首次启动会自动初始化 Token 状态。应用不把 Token 写入网页、日志、环境变量或浏览器存储，只将 Token 和会话的哈希保存在挂载的 `data/auth/state.sqlite3`。请保留 `data/` 持久卷。

首次登录或忘记 Token，在可信终端运行 `docker exec -it quantagent-engine token`。每次执行立即生成并显示一个新 Token，撤销旧 Token 及所有已有会话。

在工作台「系统管理」可重置 Token 或退出登录。重置后的新值只返回一次。退出登录仅撤销当前会话。

反向代理使用 HTTPS，同源代理 UI、API 和 WebSocket，不再叠加 Basic Auth。将 `QUANTAGENT_PUBLIC_ORIGIN` 配置为用户访问的 HTTPS 源（不带路径），并确保代理不过滤 Cookie、不缓存 API 响应。`/healthz` 仅用于存活探测，不返回系统状态。不要公开引擎的 HTTP 回环端口。
