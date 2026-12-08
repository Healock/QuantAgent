# Agent 架构：登记与声明契约

「Agent 架构」是运行时管理页（`/agent-architectures`），不是模型配置或交易小组。平台通过 [Issue #2](https://github.com/Healock/QuantAgent/issues/2) 定义的契约对接运行时，不导入自定义 Agent 源码，也不把最终交易执行权交给 Agent。

- **内置架构**：DSH 可在启用 Worker 的部署中用于小组自动会议；仍须按小组配置行情与触发。Claude Code 待接入；OpenClaw 当前仅有旧版独立沙盒链路。
- **自定义架构**：在页面粘贴 `agent.yaml`，校验通过后按 `(id, version)` 保存。登记版本只读，修改声明需登记新版本，可单独移除旧版本。内置 ID 不允许覆盖。示例可直接从登记弹窗填入。
- **声明校验**：支持 UTF-8 单文档 YAML 或 JSON，最大 32 KiB；拒绝重复键、标签、别名、未知字段及 `executor`。`schema_version` 为 `1`，I/O 协议名为 `quantagent.task/v1`、`quantagent.signal/v1`。`container` 需要 `runtime.image`；`process` / `cli_agent` 需要 `entry` 或 `runtime.command`；`remote_http` 在 `entry` 声明 HTTP(S) 地址，不含凭据、查询串或片段。可省略描述等业务偏好；身份、资源、I/O、审核门槛必须明确。未声明的能力默认不请求。不要在声明中保存 API Key 或其他凭据。

登记通过后状态为 `registered`，**不是** `contract_ok`。不拉取镜像、不访问声明里的 URL、不执行命令，也不授予声明的工具/出网/记忆权限。`integrity.sha256` 在登记声明时可省略；即使填写也需要将来在安装包时验真。完整契约测试需要额外校验 Task / Signal、完成隔离空跑，不能以解析 manifest 代替。镜像或代码包安装、逐项授权、调度、信号回传和 Memory API 尚未接到此页面。

自定义声明保存在 engine 的持久数据目录 `data/agent_architectures/registry.sqlite3`，复用当前操作员登录和同源写入保护，无 PostgreSQL 迁移。备份时包含该文件。API：`GET/POST /api/agent-architectures`（`POST` 请求体是原始 YAML 文本）；`GET/DELETE /api/agent-architectures/{id}/{version}`。运行时 API 与此登记 API 分开演进。
