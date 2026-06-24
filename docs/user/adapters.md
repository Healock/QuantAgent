# 交易所适配器

交易所适配器用于保存和测试交易所凭据。

## 凭据

新版本会迁移明文字段到加密字段：

- `api_key_encrypted`
- `api_secret_encrypted`
- `passphrase_encrypted`

前端展示时只能展示 masked secret。

## 实盘资格

适配器有实盘相关能力和资格字段：

- `supports_perpetual`
- `supports_isolated_margin`
- `supports_protective_orders`
- `tested_at`
- `testnet_verified_at`
- `live_verified_at`
- `eligible_for_live`

实盘门禁必须检查 adapter eligibility，不能只检查 API key 是否存在。
