# 测试

## 后端

```powershell
pytest
```

当前测试覆盖：

- market time。
- market data。
- data sources API。
- live execution security。
- Python strategy runtime。
- strategy engine。
- token usage parser。

## 前端

```powershell
cd frontend
npm test
```

前端使用 Vitest、jsdom 和 Testing Library。已有组件和 service 测试。

## 文档站

```powershell
cd docs
npm run build
```

Docker 验证：

```powershell
docker compose config
docker compose build docs
docker compose up -d docs
```
