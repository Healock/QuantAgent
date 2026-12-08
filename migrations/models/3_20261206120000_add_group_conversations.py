from tortoise import BaseDBAsyncClient


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        ALTER TABLE agent_groups ADD COLUMN IF NOT EXISTS architecture_id VARCHAR(120);
        CREATE TABLE IF NOT EXISTS agent_group_conversation_events (
            id BIGSERIAL PRIMARY KEY,
            group_id UUID NOT NULL REFERENCES agent_groups(id) ON DELETE RESTRICT,
            meeting_id UUID NOT NULL,
            role VARCHAR(16) NOT NULL,
            kind VARCHAR(24) NOT NULL,
            data JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_group_conversation_recent ON agent_group_conversation_events (group_id, id);
        CREATE INDEX IF NOT EXISTS idx_group_conversation_meeting ON agent_group_conversation_events (group_id, meeting_id, id);
    """


async def downgrade(db: BaseDBAsyncClient) -> str:
    return """
        DROP TABLE IF EXISTS agent_group_conversation_events;
        ALTER TABLE agent_groups DROP COLUMN IF EXISTS architecture_id;
    """
