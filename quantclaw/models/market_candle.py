from tortoise import fields, models


class MarketCandle(models.Model):
    id = fields.UUIDField(pk=True)
    exchange = fields.CharField(max_length=40, default="binance")
    symbol = fields.CharField(max_length=20)
    timeframe = fields.CharField(max_length=10, default="1m")
    timestamp = fields.DatetimeField()
    open = fields.DecimalField(max_digits=20, decimal_places=8)
    high = fields.DecimalField(max_digits=20, decimal_places=8)
    low = fields.DecimalField(max_digits=20, decimal_places=8)
    close = fields.DecimalField(max_digits=20, decimal_places=8)
    volume = fields.DecimalField(max_digits=28, decimal_places=8)
    is_closed = fields.BooleanField(default=True)
    source = fields.CharField(max_length=50, default="ccxt_ohlcv")
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "market_candles"
        unique_together = (("exchange", "symbol", "timeframe", "timestamp"),)
