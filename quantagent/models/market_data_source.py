from enum import Enum

from tortoise import fields, models


class MarketDataSourceProvider(str, Enum):
    MOCK = "mock"
    CCXT = "ccxt"


class MarketDataSource(models.Model):
    id = fields.UUIDField(pk=True)
    name = fields.CharField(max_length=120, unique=True)
    provider = fields.CharEnumField(MarketDataSourceProvider, default=MarketDataSourceProvider.CCXT)
    exchange = fields.CharField(max_length=40, null=True)
    mock_scenario = fields.CharField(max_length=80, null=True)
    seed = fields.IntField(null=True)
    is_default = fields.BooleanField(default=False)
    enabled = fields.BooleanField(default=True)
    config = fields.JSONField(default=dict)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "market_data_sources"
