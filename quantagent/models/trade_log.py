from tortoise import fields, models
from enum import Enum

class TradeResult(str, Enum):
    WIN = "WIN"
    LOSS = "LOSS"
    PENDING = "PENDING"
    FLAT = "FLAT"

class TradeLog(models.Model):
    id = fields.UUIDField(pk=True)
    bot = fields.ForeignKeyField('models.BotInstance', related_name='trades', description="归属的机器人实例")
    
    symbol = fields.CharField(max_length=20, description="交易对 (如 BTC_USDT)")
    direction = fields.CharField(max_length=10, description="LONG 或 SHORT")
    
    # 财务数据
    entry_price = fields.DecimalField(max_digits=20, decimal_places=8)
    exit_price = fields.DecimalField(max_digits=20, decimal_places=8, null=True)
    pnl_percent = fields.FloatField(null=True, description="盈亏百分比")
    result = fields.CharEnumField(TradeResult, default=TradeResult.PENDING)
    
    # AI 的思考过程与当时的市场快照
    reasoning = fields.TextField(description="OpenClaw 开仓时的思考日志与理由")
    market_context = fields.JSONField(description="开仓时的宏观消息面与时间上下文")
    indicators = fields.JSONField(description="开仓时的技术指标快照 (如 RSI, MACD)")
    
    created_at = fields.DatetimeField(auto_now_add=True, description="开仓时间")
    closed_at = fields.DatetimeField(null=True, description="平仓时间")

    class Meta:
        table = "trade_logs"
