from tortoise import fields, models


class MarketResearchSample(models.Model):
    id = fields.BigIntField(primary_key=True)
    symbol = fields.CharField(max_length=25)
    kind = fields.CharField(max_length=24)
    scope = fields.CharField(max_length=64)
    revision = fields.CharField(max_length=64, default="")
    bucket_ms = fields.BigIntField()
    observed_ms = fields.BigIntField()
    payload = fields.JSONField()

    class Meta:
        table = "market_research_samples"
        unique_together = (("symbol", "kind", "scope", "bucket_ms", "revision"),)
        indexes = (("kind", "bucket_ms"), ("observed_ms",))
