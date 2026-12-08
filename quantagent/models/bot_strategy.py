from enum import Enum

from tortoise import fields, models


class StrategyStatus(str, Enum):
    DRAFT = "DRAFT"
    VALIDATED = "VALIDATED"
    BACKTESTING = "BACKTESTING"
    ACTIVE_SIMULATION = "ACTIVE_SIMULATION"
    NEEDS_REVISION = "NEEDS_REVISION"
    REJECTED = "REJECTED"
    ARCHIVED = "ARCHIVED"


class BacktestStatus(str, Enum):
    COMPLETED = "COMPLETED"
    PASSED = "PASSED"
    FAILED = "FAILED"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    ERROR = "ERROR"


class BotStrategy(models.Model):
    id = fields.UUIDField(pk=True)
    bot = fields.ForeignKeyField(
        "models.BotInstance",
        related_name="strategies",
        null=True,
        on_delete=fields.SET_NULL,
    )
    name = fields.CharField(max_length=120)
    owner_group_id = fields.UUIDField(null=True, db_index=True)
    status = fields.CharEnumField(StrategyStatus, default=StrategyStatus.DRAFT)
    is_active = fields.BooleanField(default=False)
    source = fields.CharField(max_length=50, default="template_generator")
    current_version_id = fields.UUIDField(null=True)
    archived_at = fields.DatetimeField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "bot_strategies"


class BotStrategyVersion(models.Model):
    id = fields.UUIDField(pk=True)
    strategy = fields.ForeignKeyField(
        "models.BotStrategy",
        related_name="versions",
        null=True,
        on_delete=fields.SET_NULL,
    )
    version = fields.CharField(max_length=40)
    purpose = fields.TextField()
    timeframe = fields.CharField(max_length=20)
    symbols = fields.JSONField(default=list)
    strategy_json = fields.JSONField(default=dict)
    source_language = fields.CharField(max_length=20, default="json_dsl")
    source_code = fields.TextField(null=True)
    artifact_path = fields.TextField(null=True)
    artifact_hash = fields.CharField(max_length=64, null=True)
    sdk_version = fields.CharField(max_length=40, null=True)
    author_reasoning = fields.TextField(null=True)
    validation_errors = fields.JSONField(default=list)
    parent_version_id = fields.UUIDField(null=True)
    change_origin = fields.CharField(max_length=30, default="generated")
    change_note = fields.TextField(null=True)
    validation_status = fields.CharField(max_length=20, default="PENDING")
    backtest_status = fields.CharField(max_length=30, default="NOT_RUN")
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "bot_strategy_versions"


class IndicatorDefinition(models.Model):
    id = fields.UUIDField(pk=True)
    strategy_version = fields.ForeignKeyField(
        "models.BotStrategyVersion",
        related_name="indicator_definitions",
        null=True,
        on_delete=fields.SET_NULL,
    )
    name = fields.CharField(max_length=80)
    kind = fields.CharField(max_length=40)
    inputs = fields.JSONField(default=list)
    params = fields.JSONField(default=dict)
    expression = fields.JSONField(default=dict)
    output = fields.CharField(max_length=80)
    warmup_bars = fields.IntField(default=0)

    class Meta:
        table = "indicator_definitions"


class BacktestRun(models.Model):
    id = fields.UUIDField(pk=True)
    strategy = fields.ForeignKeyField(
        "models.BotStrategy",
        related_name="backtest_runs",
        null=True,
        on_delete=fields.SET_NULL,
    )
    strategy_version = fields.ForeignKeyField(
        "models.BotStrategyVersion",
        related_name="backtest_runs",
        null=True,
        on_delete=fields.SET_NULL,
    )
    status = fields.CharEnumField(BacktestStatus, default=BacktestStatus.ERROR)
    total_return = fields.FloatField(default=0)
    max_drawdown = fields.FloatField(default=0)
    win_rate = fields.FloatField(null=True)
    trade_count = fields.IntField(default=0)
    risk_violations = fields.IntField(default=0)
    reason = fields.TextField(null=True)
    metrics = fields.JSONField(default=dict)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "backtest_runs"


class BacktestTrade(models.Model):
    id = fields.UUIDField(pk=True)
    backtest = fields.ForeignKeyField(
        "models.BacktestRun",
        related_name="trades",
        null=True,
        on_delete=fields.SET_NULL,
    )
    symbol = fields.CharField(max_length=20)
    direction = fields.CharField(max_length=10)
    entry_price = fields.DecimalField(max_digits=20, decimal_places=8)
    exit_price = fields.DecimalField(max_digits=20, decimal_places=8, null=True)
    stop_loss_price = fields.DecimalField(max_digits=20, decimal_places=8, null=True)
    take_profit_price = fields.DecimalField(max_digits=20, decimal_places=8, null=True)
    pnl_percent = fields.FloatField(default=0)
    reason = fields.TextField(null=True)
    opened_at = fields.DatetimeField(null=True)
    closed_at = fields.DatetimeField(null=True)

    class Meta:
        table = "backtest_trades"
