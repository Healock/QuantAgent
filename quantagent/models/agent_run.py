from tortoise import fields, models


class AgentRun(models.Model):
    id = fields.UUIDField(pk=True)
    bot = fields.ForeignKeyField(
        "models.BotInstance",
        related_name="agent_runs",
        null=True,
        on_delete=fields.SET_NULL,
    )
    scene = fields.CharField(max_length=80, default="conversation")
    status = fields.CharField(max_length=30, default="PENDING")
    executor = fields.CharField(max_length=30, default="docker")
    code = fields.TextField()
    stdout = fields.TextField(null=True)
    stderr = fields.TextField(null=True)
    returncode = fields.IntField(null=True)
    duration_ms = fields.FloatField(null=True)
    error = fields.TextField(null=True)
    metadata = fields.JSONField(default=dict)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "agent_runs"


class AgentToolCall(models.Model):
    id = fields.UUIDField(pk=True)
    run = fields.ForeignKeyField("models.AgentRun", related_name="tool_calls", on_delete=fields.CASCADE)
    tool_name = fields.CharField(max_length=120)
    arguments = fields.JSONField(default=dict)
    result_summary = fields.JSONField(default=dict)
    status = fields.CharField(max_length=30, default="COMPLETED")
    elapsed_ms = fields.FloatField(null=True)
    error = fields.TextField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "agent_tool_calls"
