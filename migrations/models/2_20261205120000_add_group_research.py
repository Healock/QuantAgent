from tortoise import BaseDBAsyncClient


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        CREATE TABLE IF NOT EXISTS agent_group_research (
            id UUID PRIMARY KEY,
            group_id UUID NOT NULL REFERENCES agent_groups(id) ON DELETE RESTRICT,
            status VARCHAR(24) NOT NULL DEFAULT 'QUEUED',
            as_of TIMESTAMPTZ NOT NULL,
            context JSONB NOT NULL, stages JSONB NOT NULL, result JSONB NOT NULL,
            reason VARCHAR(250) NOT NULL DEFAULT '',
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_agent_group_research_status ON agent_group_research (status);
        CREATE INDEX IF NOT EXISTS idx_agent_group_research_recent ON agent_group_research (group_id, created_at);
    """


async def downgrade(db: BaseDBAsyncClient) -> str:
    return "DROP TABLE IF EXISTS agent_group_research;"
