from tortoise import BaseDBAsyncClient


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        ALTER TABLE agent_groups ADD COLUMN IF NOT EXISTS meeting_config JSONB NOT NULL DEFAULT '{}';
        ALTER TABLE agent_group_research ADD COLUMN IF NOT EXISTS runtime VARCHAR(24) NOT NULL DEFAULT 'model_api';
        CREATE INDEX IF NOT EXISTS idx_group_research_runtime ON agent_group_research (runtime);
    """


async def downgrade(db: BaseDBAsyncClient) -> str:
    return """
        ALTER TABLE agent_group_research DROP COLUMN IF EXISTS runtime;
        ALTER TABLE agent_groups DROP COLUMN IF EXISTS meeting_config;
    """
