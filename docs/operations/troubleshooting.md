# 故障排查

## Bot 启动失败

检查：

- Docker daemon 是否可用。
- `quantagent-sandbox:latest` 是否存在。
- `quantagent_default` 网络是否存在。
- engine 是否能访问 Docker socket。

## 没有行情触发

检查：

- Bot 是否 RUNNING。
- 是否有 active simulation strategy。
- data source 是否 enabled。
- mock cursor 是否推进。
- market data service 是否被 `QUANTAGENT_MARKET_DATA_ENABLED=false` 禁用。

## Python 策略失败

检查：

- runner 输出的 validation errors。
- strategy artifact 是否为 `.py`。
- Docker strategy image 是否存在。
- 是否错误开启本地执行。

## 文档站打不开

检查：

```powershell
docker compose ps docs
docker compose logs docs
```

确认端口是 `7891`，不是后端 `7800`。
