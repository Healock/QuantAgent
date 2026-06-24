# API

## Bot

Bot API 管理实例、生命周期、tick、策略、performance 和 token usage。Bot 启动会创建 sandbox，停止会清理 sandbox。

## Strategies

`/api/strategies` 支持：

- 列表过滤。
- 创建 Python 策略。
- 获取详情和源码。
- 新建版本。
- 恢复版本。
- 克隆。
- 归档。
- 安全删除未使用 draft。
- 获取回测图表数据。

## Market

`/api/market` 支持 candles、sources、mock reset/advance、overlays。

## Models

`/api/models` 管理 providers、scenes、groups 和 provider test。API key 使用 `secret_box` 加密。

## Data Sources

`/api/data-sources` 管理 mock/ccxt 数据源、默认数据源和 candle 拉取。

## News

`/api/news` 管理新闻 profile 和新闻上下文。mock market 推进时可以释放 mock news。

## Response

当前多数接口返回：

```json
{
  "status": "success",
  "data": {}
}
```

错误主要通过 FastAPI `HTTPException` 返回。后续应统一错误 code 和前端提示映射。
