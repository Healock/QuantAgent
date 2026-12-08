from tortoise import fields, models


class MacroObservation(models.Model):
    id = fields.BigIntField(primary_key=True)
    source = fields.CharField(max_length=24)
    source_key = fields.CharField(max_length=128)
    event_day = fields.DateField()
    observed_ms = fields.BigIntField()
    revision = fields.CharField(max_length=64)
    payload = fields.JSONField()

    class Meta:
        table = "macro_observations"
        indexes = (("event_day", "observed_ms"), ("source", "source_key", "observed_ms"))
