from tortoise import fields, models


class AgentGroup(models.Model):
    id = fields.UUIDField(pk=True)
    name = fields.CharField(max_length=100, unique=True)
    roles = fields.JSONField()
    manifest = fields.JSONField(default=dict)
    architecture_id = fields.CharField(max_length=120, null=True)
    meeting_config = fields.JSONField(default=dict)
    watch_state = fields.JSONField(default=dict)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "agent_groups"


class AgentGroupConversationEvent(models.Model):
    id = fields.BigIntField(primary_key=True)
    group = fields.ForeignKeyField("models.AgentGroup", related_name="conversation_events", on_delete=fields.RESTRICT)
    meeting_id = fields.UUIDField()
    role = fields.CharField(max_length=16)
    kind = fields.CharField(max_length=24)
    data = fields.JSONField(default=dict)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "agent_group_conversation_events"
        indexes = (("group_id", "id"), ("group_id", "meeting_id", "id"))


class AgentGroupResearch(models.Model):
    id = fields.UUIDField(pk=True)
    group = fields.ForeignKeyField("models.AgentGroup", related_name="research", on_delete=fields.RESTRICT)
    status = fields.CharField(max_length=24, default="QUEUED", db_index=True)
    runtime = fields.CharField(max_length=24, default="model_api", db_index=True)
    work_kind = fields.CharField(max_length=16, default="meeting")
    chat_role = fields.CharField(max_length=16, default="")
    work_key = fields.CharField(max_length=64, null=True, unique=True)
    as_of = fields.DatetimeField()
    context = fields.JSONField(default=dict)
    stages = fields.JSONField(default=dict)
    result = fields.JSONField(default=dict)
    reason = fields.CharField(max_length=250, default="")
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "agent_group_research"
        indexes = (("group_id", "created_at"),)


class AgentGroupWorkspaceRevision(models.Model):
    id = fields.BigIntField(primary_key=True)
    group = fields.ForeignKeyField("models.AgentGroup", related_name="workspace_revisions", on_delete=fields.RESTRICT)
    document_id = fields.UUIDField()
    revision = fields.IntField()
    work_id = fields.UUIDField()
    author = fields.CharField(max_length=16)
    kind = fields.CharField(max_length=16)
    title = fields.CharField(max_length=150)
    body = fields.TextField()
    provenance = fields.JSONField(default=dict)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "agent_group_workspace_revisions"
        unique_together = (("group_id", "document_id", "revision"),)
        indexes = (("group_id", "id"), ("group_id", "work_id"))


class AgentGroupBinding(models.Model):
    bot = fields.OneToOneField(
        "models.BotInstance", related_name="agent_group_binding", pk=True, on_delete=fields.CASCADE
    )
    group = fields.ForeignKeyField("models.AgentGroup", related_name="bindings", on_delete=fields.RESTRICT)

    class Meta:
        table = "agent_group_bindings"


class AgentGroupBar(models.Model):
    id = fields.BigIntField(pk=True)
    feed = fields.CharField(max_length=64)
    time = fields.DatetimeField()
    ohlcv = fields.JSONField()

    class Meta:
        table = "agent_group_bars"
        unique_together = (("feed", "time"),)


class AgentGroupRun(models.Model):
    id = fields.UUIDField(pk=True)
    group = fields.ForeignKeyField("models.AgentGroup", related_name="runs", on_delete=fields.RESTRICT)
    bot = fields.ForeignKeyField(
        "models.BotInstance", related_name="agent_group_runs", null=True, on_delete=fields.SET_NULL
    )
    # Retain the original identity in historical runs after a Bot is deleted.
    bot_ref = fields.UUIDField()
    strategy_version_id = fields.UUIDField()
    feed = fields.CharField(max_length=64)
    bar_time = fields.DatetimeField()
    status = fields.CharField(max_length=24, default="QUEUED", db_index=True)
    context = fields.JSONField(default=dict)
    stages = fields.JSONField(default=dict)
    reason = fields.CharField(max_length=250, default="")
    ready_after = fields.DatetimeField(null=True)
    last_exit_bar = fields.DatetimeField(null=True)
    trade = fields.OneToOneField(
        "models.TradeLog", related_name="agent_group_run", null=True, on_delete=fields.SET_NULL
    )
    settlement = fields.JSONField(default=dict)
    recap = fields.JSONField(default=dict)
    recap_status = fields.CharField(max_length=16, default="NONE", db_index=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "agent_group_runs"
        unique_together = (("bot_ref", "feed", "bar_time"),)


class AgentGroupLesson(models.Model):
    id = fields.UUIDField(pk=True)
    run = fields.ForeignKeyField("models.AgentGroupRun", related_name="lessons", on_delete=fields.RESTRICT)
    candidate_version_id = fields.UUIDField()
    experiment = fields.CharField(max_length=64, unique=True)
    hypothesis = fields.CharField(max_length=1000)
    status = fields.CharField(max_length=24, default="QUEUED", db_index=True)
    snapshot = fields.JSONField(default=dict)
    metrics = fields.JSONField(default=dict)
    freeze_at = fields.DatetimeField(null=True)
    window_end = fields.DatetimeField(null=True)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "agent_group_lessons"
        unique_together = (("run", "candidate_version_id"),)


class AgentGroupAction(models.Model):
    id = fields.UUIDField(pk=True)
    run = fields.ForeignKeyField("models.AgentGroupRun", related_name="recap_actions", on_delete=fields.RESTRICT)
    role = fields.CharField(max_length=16)
    instruction = fields.TextField()
    status = fields.CharField(max_length=16, default="QUEUED", db_index=True)
    result = fields.JSONField(default=dict)
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "agent_group_actions"
        unique_together = (("run", "role"),)
