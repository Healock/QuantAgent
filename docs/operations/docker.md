# Docker

## Compose 服务

- `db`：PostgreSQL 15 Alpine。
- `redis`：Redis 7 Alpine。
- `engine`：FastAPI engine。
- `docs`：VitePress 静态文档站，Nginx 服务。

## 端口

- engine: `0.0.0.0:7800:7800`
- docs: `0.0.0.0:7891:80`
- PostgreSQL: `127.0.0.1:7532:5432`
- Redis: `127.0.0.1:7379:6379`

## Sandbox

Bot sandbox 镜像：

```powershell
docker build -t quantagent-sandbox:latest sandbox
```

策略 runner 默认也可使用 `quantagent-sandbox:latest`。

## Docker Socket

engine 挂载 `/var/run/docker.sock` 来启动 sandbox。这是高权限能力，生产部署前应重新评估隔离方式。
