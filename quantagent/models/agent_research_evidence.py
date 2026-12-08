from tortoise import fields, models


class AgentResearchEvidence(models.Model):
    id = fields.BigIntField(pk=True)
    group_id = fields.UUIDField()
    work_id = fields.UUIDField()
    key = fields.CharField(max_length=160)
    query_signature = fields.CharField(max_length=64, default="")
    observed_us = fields.BigIntField()
    metadata = fields.JSONField()
    payload = fields.JSONField()

    class Meta:
        table = "agent_research_evidence"
        unique_together = (("work_id", "key"),)
        indexes = (("group_id", "query_signature", "observed_us"),)
