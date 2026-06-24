from tortoise import fields, models


class BotTokenUsage(models.Model):
    id = fields.UUIDField(pk=True)
    bot = fields.ForeignKeyField(
        "models.BotInstance",
        related_name="token_usage_records",
        null=True,
        on_delete=fields.SET_NULL,
    )
    session_key = fields.CharField(max_length=255, null=True)
    session_id = fields.CharField(max_length=255, null=True)
    model = fields.CharField(max_length=255, null=True)
    input_tokens = fields.IntField(default=0)
    output_tokens = fields.IntField(default=0)
    cache_read_tokens = fields.IntField(default=0)
    cache_write_tokens = fields.IntField(default=0)
    total_tokens = fields.IntField(default=0)
    cost_usd = fields.DecimalField(max_digits=18, decimal_places=8, null=True)
    source = fields.CharField(max_length=80, default="unknown")
    raw_payload = fields.JSONField(default=dict)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "bot_token_usage"
