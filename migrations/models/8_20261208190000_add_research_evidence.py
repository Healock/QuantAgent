from tortoise import BaseDBAsyncClient


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        CREATE TABLE IF NOT EXISTS agent_research_evidence (
            id BIGSERIAL PRIMARY KEY,
            group_id UUID NOT NULL REFERENCES agent_groups(id) ON DELETE CASCADE,
            work_id UUID NOT NULL REFERENCES agent_group_research(id) ON DELETE CASCADE,
            key VARCHAR(160) NOT NULL,
            query_signature VARCHAR(64) NOT NULL DEFAULT '',
            observed_us BIGINT NOT NULL,
            metadata JSONB NOT NULL,
            payload JSONB NOT NULL,
            UNIQUE (work_id, key)
        );
        CREATE INDEX IF NOT EXISTS idx_agent_evidence_archive
            ON agent_research_evidence (group_id, query_signature, observed_us);
    """


async def downgrade(db: BaseDBAsyncClient) -> str:
    raise RuntimeError("Roll back the application without dropping research evidence.")
