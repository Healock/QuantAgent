from enum import Enum

from tortoise import fields, models


class ExecutionEnvironment(str, Enum):
    TESTNET = "TESTNET"
    LIVE = "LIVE"


class LiveOrderIntent(models.Model):
    id = fields.UUIDField(pk=True)
    bot = fields.ForeignKeyField("models.BotInstance", related_name="live_order_intents", on_delete=fields.CASCADE)
    strategy_id = fields.UUIDField(null=True)
    signal_event_id = fields.UUIDField(null=True)
    environment = fields.CharEnumField(ExecutionEnvironment, default=ExecutionEnvironment.LIVE)
    symbol = fields.CharField(max_length=40)
    direction = fields.CharField(max_length=10)
    leverage = fields.FloatField()
    position_size = fields.DecimalField(max_digits=30, decimal_places=12)
    stop_loss = fields.DecimalField(max_digits=30, decimal_places=12)
    take_profit = fields.DecimalField(max_digits=30, decimal_places=12)
    status = fields.CharField(max_length=30, default="PENDING")
    rejection_reason = fields.TextField(null=True)
    payload = fields.JSONField(default=dict)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "live_order_intents"


class LiveOrder(models.Model):
    id = fields.UUIDField(pk=True)
    intent = fields.ForeignKeyField("models.LiveOrderIntent", related_name="orders", on_delete=fields.CASCADE)
    adapter = fields.ForeignKeyField("models.ExchangeAdapter", related_name="live_orders", null=True, on_delete=fields.SET_NULL)
    exchange_order_id = fields.CharField(max_length=160, null=True)
    client_order_id = fields.CharField(max_length=30, null=True, unique=True)
    venue_order_key = fields.CharField(max_length=64, null=True, unique=True)
    market_scope = fields.CharField(max_length=80, null=True)
    submission = fields.JSONField(default=dict)
    reconcile_pending = fields.BooleanField(default=False)
    reconcile_reason = fields.CharField(max_length=64, null=True)
    reported_filled = fields.DecimalField(max_digits=30, decimal_places=12, null=True)
    order_role = fields.CharField(max_length=20)
    side = fields.CharField(max_length=10)
    order_type = fields.CharField(max_length=30)
    amount = fields.DecimalField(max_digits=30, decimal_places=12)
    price = fields.DecimalField(max_digits=30, decimal_places=12, null=True)
    reduce_only = fields.BooleanField(default=False)
    status = fields.CharField(max_length=30, default="PENDING")
    raw_payload = fields.JSONField(default=dict)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "live_orders"


class LiveFill(models.Model):
    id = fields.UUIDField(pk=True)
    order = fields.ForeignKeyField("models.LiveOrder", related_name="fills", on_delete=fields.CASCADE)
    exchange_fill_id = fields.CharField(max_length=160, null=True)
    venue_fill_key = fields.CharField(max_length=64, null=True, unique=True)
    price = fields.DecimalField(max_digits=30, decimal_places=12)
    amount = fields.DecimalField(max_digits=30, decimal_places=12)
    fee = fields.DecimalField(max_digits=30, decimal_places=12, null=True)
    raw_payload = fields.JSONField(default=dict)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "live_fills"


class ExecutionAuditEvent(models.Model):
    id = fields.UUIDField(pk=True)
    bot = fields.ForeignKeyField("models.BotInstance", related_name="execution_audit_events", null=True, on_delete=fields.SET_NULL)
    event_type = fields.CharField(max_length=80)
    environment = fields.CharEnumField(ExecutionEnvironment, default=ExecutionEnvironment.LIVE)
    payload = fields.JSONField(default=dict)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "execution_audit_events"
