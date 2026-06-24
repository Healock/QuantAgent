from enum import Enum

from tortoise import fields, models


class LedgerEntryType(str, Enum):
    INITIALIZE = "INITIALIZE"
    BUY = "BUY"
    SELL = "SELL"
    FEE = "FEE"
    REJECTED = "REJECTED"
    ADJUSTMENT = "ADJUSTMENT"


class BotPaperAccount(models.Model):
    id = fields.UUIDField(pk=True)
    bot = fields.ForeignKeyField(
        "models.BotInstance",
        related_name="paper_accounts",
        null=True,
        on_delete=fields.SET_NULL,
    )
    currency = fields.CharField(max_length=12, default="USDT")
    initial_cash = fields.DecimalField(max_digits=20, decimal_places=8)
    current_cash = fields.DecimalField(max_digits=20, decimal_places=8)
    realized_pnl = fields.DecimalField(max_digits=20, decimal_places=8, default=0)
    total_fees = fields.DecimalField(max_digits=20, decimal_places=8, default=0)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "bot_paper_accounts"


class BotPaperLedgerEntry(models.Model):
    id = fields.UUIDField(pk=True)
    account = fields.ForeignKeyField(
        "models.BotPaperAccount",
        related_name="ledger_entries",
        null=True,
        on_delete=fields.SET_NULL,
    )
    bot = fields.ForeignKeyField(
        "models.BotInstance",
        related_name="paper_ledger_entries",
        null=True,
        on_delete=fields.SET_NULL,
    )
    trade = fields.ForeignKeyField(
        "models.TradeLog",
        related_name="paper_ledger_entries",
        null=True,
        on_delete=fields.SET_NULL,
    )
    entry_type = fields.CharEnumField(LedgerEntryType)
    symbol = fields.CharField(max_length=20, null=True)
    side = fields.CharField(max_length=10, null=True)
    quantity = fields.DecimalField(max_digits=28, decimal_places=12, null=True)
    price = fields.DecimalField(max_digits=20, decimal_places=8, null=True)
    amount = fields.DecimalField(max_digits=20, decimal_places=8, default=0)
    fee = fields.DecimalField(max_digits=20, decimal_places=8, default=0)
    cash_after = fields.DecimalField(max_digits=20, decimal_places=8)
    reason = fields.TextField(null=True)
    metadata = fields.JSONField(default=dict)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "bot_paper_ledger_entries"


class BotPaperPosition(models.Model):
    id = fields.UUIDField(pk=True)
    account = fields.ForeignKeyField(
        "models.BotPaperAccount",
        related_name="positions",
        null=True,
        on_delete=fields.SET_NULL,
    )
    bot = fields.ForeignKeyField(
        "models.BotInstance",
        related_name="paper_positions",
        null=True,
        on_delete=fields.SET_NULL,
    )
    symbol = fields.CharField(max_length=20)
    side = fields.CharField(max_length=10, default="FLAT")
    quantity = fields.DecimalField(max_digits=28, decimal_places=12, default=0)
    average_price = fields.DecimalField(max_digits=20, decimal_places=8, default=0)
    realized_pnl = fields.DecimalField(max_digits=20, decimal_places=8, default=0)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "bot_paper_positions"
        unique_together = (("account", "symbol"),)
