from enum import Enum

from tortoise import fields, models


class BotMode(str, Enum):
    SIMULATION = "SIMULATION"
    LIVE = "LIVE"


class BotStatus(str, Enum):
    STOPPED = "STOPPED"
    RUNNING = "RUNNING"
    COOLDOWN = "COOLDOWN"
    ERROR = "ERROR"


class LiveGateStatus(str, Enum):
    UNCONFIGURED = "UNCONFIGURED"
    BACKTEST_PENDING = "BACKTEST_PENDING"
    PAPER_PENDING = "PAPER_PENDING"
    TESTNET_PENDING = "TESTNET_PENDING"
    READY_FOR_CONFIRMATION = "READY_FOR_CONFIRMATION"
    ARMED = "ARMED"
    BLOCKED = "BLOCKED"


class BotInstance(models.Model):
    id = fields.UUIDField(pk=True)
    name = fields.CharField(max_length=100, unique=True, description="Bot name")
    description = fields.TextField(null=True, description="Strategy description")
    mode = fields.CharEnumField(BotMode, default=BotMode.SIMULATION, description="Run mode")
    status = fields.CharEnumField(BotStatus, default=BotStatus.STOPPED, description="Runtime status")
    active_plugins = fields.JSONField(default=list, description="Enabled plugin module names")

    system_prompt = fields.TextField(description="System prompt for the OpenClaw trader")
    learned_rules = fields.TextField(null=True, description="Reflection rules learned from reviews")
    model_group_id = fields.UUIDField(null=True, description="Optional AI model group binding")
    exchange_adapter = fields.ForeignKeyField(
        "models.ExchangeAdapter",
        related_name="bots",
        null=True,
        on_delete=fields.SET_NULL,
    )
    # Kept as a string so runtime compatibility ALTERs can add this column on old databases
    # before application code starts using LIVE gate status values.
    live_gate_status = fields.CharField(max_length=40, default=LiveGateStatus.UNCONFIGURED.value)
    armed_at = fields.DatetimeField(null=True)
    armed_by = fields.CharField(max_length=100, null=True)

    allowed_symbols = fields.JSONField(default=list, description="Allowed trading symbols")
    data_source = fields.ForeignKeyField(
        "models.MarketDataSource",
        related_name="bots",
        null=True,
        on_delete=fields.SET_NULL,
    )
    market_config = fields.JSONField(default=dict, description="Optional per-bot market data source override")
    news_config = fields.JSONField(default=dict, description="Optional per-bot news profile override")
    paper_config = fields.JSONField(default=dict, description="Optional per-bot paper account settings")
    risk_config = fields.JSONField(
        default={"max_position_pct": 0.1, "max_daily_loss_pct": 0.2, "max_consecutive_losses": 3},
        description="Risk guard parameters",
    )

    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "bot_instances"
