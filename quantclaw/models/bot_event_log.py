from tortoise import fields, models


class BotEventLog(models.Model):
    id = fields.UUIDField(pk=True)
    bot = fields.ForeignKeyField(
        "models.BotInstance",
        related_name="events",
        null=True,
        on_delete=fields.SET_NULL,
    )
    event_type = fields.CharField(max_length=50)
    payload = fields.JSONField(default=dict)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "bot_event_logs"
