from tortoise import fields, models


class GroupExecutionConfig(models.Model):
    group = fields.OneToOneField("models.AgentGroup", pk=True, on_delete=fields.CASCADE)
    # Account IDs are Bot UUIDs (paper) or ExchangeAdapter UUIDs (read-only).
    account_id = fields.UUIDField(null=True, unique=True)
    account_kind = fields.CharField(max_length=12, default="")
    mode = fields.CharField(max_length=12, default="observe")
    revision = fields.IntField(default=1)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "group_execution_configs"


class TradingSignal(models.Model):
    id = fields.UUIDField(pk=True)
    group = fields.ForeignKeyField(
        "models.AgentGroup", related_name="trading_signals", on_delete=fields.RESTRICT
    )
    task_id = fields.UUIDField()
    origin = fields.CharField(max_length=16)
    symbol = fields.CharField(max_length=32)
    direction = fields.CharField(max_length=8, default="LONG")
    intent = fields.CharField(max_length=8)
    reason = fields.TextField()
    evidence_refs = fields.JSONField(default=list)
    status = fields.CharField(max_length=16, default="PENDING", db_index=True)
    block_reason = fields.CharField(max_length=80, default="")
    account_id = fields.UUIDField(null=True)
    account_kind = fields.CharField(max_length=12, default="")
    route_revision = fields.IntField(null=True)
    strategy_version_id = fields.UUIDField(null=True)
    valid_until = fields.DatetimeField()
    ready_at = fields.DatetimeField(null=True)
    route = fields.JSONField(default=dict)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "trading_signals"
        unique_together = (("group_id", "origin", "task_id"),)
        indexes = (("group_id", "created_at"),)


class SignalExecutionEvent(models.Model):
    id = fields.BigIntField(pk=True)
    signal = fields.ForeignKeyField(
        "models.TradingSignal",
        related_name="execution_events",
        on_delete=fields.RESTRICT,
    )
    kind = fields.CharField(max_length=24)
    payload = fields.JSONField(default=dict)
    created_at = fields.DatetimeField(auto_now_add=True)
    delivered_at = fields.DatetimeField(null=True)

    class Meta:
        table = "signal_execution_events"
        indexes = (("delivered_at", "id"),)
