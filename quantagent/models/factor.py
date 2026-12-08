from tortoise import fields, models


class Factor(models.Model):
    id = fields.UUIDField(pk=True)
    name = fields.CharField(max_length=120, unique=True)
    description = fields.TextField(default="")
    owner_group_id = fields.UUIDField(null=True, db_index=True)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "factors"


class FactorVersion(models.Model):
    id = fields.UUIDField(pk=True)
    factor = fields.ForeignKeyField("models.Factor", related_name="versions", on_delete=fields.RESTRICT)
    version = fields.CharField(max_length=40)
    language = fields.CharField(max_length=8)
    definition = fields.JSONField()
    source_hash = fields.CharField(max_length=64)
    status = fields.CharField(max_length=12)
    validation_errors = fields.JSONField(default=list)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "factor_versions"
        unique_together = (("factor", "version"),)


class FactorComputation(models.Model):
    id = fields.UUIDField(pk=True)
    factor_version = fields.ForeignKeyField("models.FactorVersion", related_name="computations", on_delete=fields.RESTRICT)
    scope = fields.CharField(max_length=200, null=True)
    evidence_key = fields.CharField(max_length=200, null=True)
    input_hash = fields.CharField(max_length=64)
    input_ohlcv = fields.JSONField()
    parameters = fields.JSONField()
    dependencies = fields.JSONField()
    status = fields.CharField(max_length=12)
    runner_image = fields.CharField(max_length=160, null=True)
    output = fields.JSONField(default=list)
    errors = fields.JSONField(default=list)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "factor_computations"
        indexes = (("factor_version", "created_at"),)
