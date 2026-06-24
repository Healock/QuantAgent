from tortoise import fields, models


class NewsProfile(models.Model):
    id = fields.UUIDField(pk=True)
    name = fields.CharField(max_length=100, unique=True)
    mode = fields.CharField(max_length=20, default="mock")
    provider = fields.CharField(max_length=80, default="mock")
    description = fields.TextField(null=True)
    config = fields.JSONField(default=dict)
    is_default = fields.BooleanField(default=False)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "news_profiles"


class NewsEvent(models.Model):
    id = fields.UUIDField(pk=True)
    profile = fields.ForeignKeyField("models.NewsProfile", related_name="events", null=True, on_delete=fields.SET_NULL)
    symbol = fields.CharField(max_length=20)
    headline = fields.CharField(max_length=300)
    source = fields.CharField(max_length=100)
    published_at = fields.DatetimeField()
    summary = fields.TextField(null=True)
    sentiment = fields.FloatField(null=True)
    tags = fields.JSONField(default=list)
    raw_payload = fields.JSONField(default=dict)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "news_events"
        unique_together = (("profile", "symbol", "published_at", "headline"),)
