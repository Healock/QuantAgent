# 快速启动

## 后端

```powershell
Copy-Item .env.example .env
pip install -e .
pip install -e ".[dev]"
python run.py
```

默认地址：

```text
http://127.0.0.1:7800
```

`run.py` 会创建 FastAPI app，注册 Tortoise ORM，加载插件，初始化模型/数据源/新闻内置数据，并启动 result bridge 与 market data service。

## 前端

```powershell
cd frontend-next
npm install
npm run dev
```

Docker 构建将新版工作台挂载到 `/`，旧版 `frontend-legacy/` 挂载到 `/legacy/`。

## 文档站

```powershell
cd docs
npm install
npm run dev
```

生产构建：

```powershell
cd docs
npm run build
```

Docker 文档站：

```powershell
docker compose up -d docs
```

访问：

```text
http://127.0.0.1:7891
```

## Compose

```powershell
docker compose up -d --build
```

核心端口：

- engine: `7800`
- docs: `7891`
- PostgreSQL: `7532`
- Redis: `7379`
