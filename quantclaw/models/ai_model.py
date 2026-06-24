from tortoise import fields, models


class ModelProvider(models.Model):
    id = fields.UUIDField(pk=True)
    name = fields.CharField(max_length=80, unique=True)
    base_url = fields.CharField(max_length=300)
    api_key_encrypted = fields.TextField(null=True)
    description = fields.TextField(null=True)
    last_models = fields.JSONField(default=list)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "model_providers"


class ModelScene(models.Model):
    id = fields.UUIDField(pk=True)
    name = fields.CharField(max_length=80, unique=True)
    description = fields.TextField(null=True)
    is_builtin = fields.BooleanField(default=False)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "model_scenes"


class ModelGroup(models.Model):
    id = fields.UUIDField(pk=True)
    name = fields.CharField(max_length=100, unique=True)
    description = fields.TextField(null=True)
    is_default = fields.BooleanField(default=False)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "model_groups"


class SceneModelBinding(models.Model):
    id = fields.UUIDField(pk=True)
    group = fields.ForeignKeyField("models.ModelGroup", related_name="bindings", on_delete=fields.CASCADE)
    scene = fields.ForeignKeyField("models.ModelScene", related_name="bindings", on_delete=fields.CASCADE)
    provider = fields.ForeignKeyField("models.ModelProvider", related_name="bindings", on_delete=fields.RESTRICT)
    model_name = fields.CharField(max_length=160)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "scene_model_bindings"
        unique_together = (("group", "scene"),)


class SceneModelFallback(models.Model):
    id = fields.UUIDField(pk=True)
    group = fields.ForeignKeyField("models.ModelGroup", related_name="fallbacks", on_delete=fields.CASCADE)
    scene = fields.ForeignKeyField("models.ModelScene", related_name="fallbacks", on_delete=fields.CASCADE)
    provider = fields.ForeignKeyField("models.ModelProvider", related_name="fallbacks", on_delete=fields.RESTRICT)
    model_name = fields.CharField(max_length=160)
    priority = fields.IntField(default=1)
    enabled = fields.BooleanField(default=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "scene_model_fallbacks"
        unique_together = (("group", "scene", "priority"),)
