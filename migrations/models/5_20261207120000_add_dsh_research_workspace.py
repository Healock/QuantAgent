from tortoise import BaseDBAsyncClient


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        ALTER TABLE agent_groups ADD COLUMN IF NOT EXISTS watch_state JSONB NOT NULL DEFAULT '{}';
        ALTER TABLE agent_group_research ADD COLUMN IF NOT EXISTS work_kind VARCHAR(16) NOT NULL DEFAULT 'meeting';
        ALTER TABLE agent_group_research ADD COLUMN IF NOT EXISTS chat_role VARCHAR(16) NOT NULL DEFAULT '';
        ALTER TABLE agent_group_research ADD COLUMN IF NOT EXISTS work_key VARCHAR(64);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_group_research_work_key ON agent_group_research (work_key);
        CREATE TABLE IF NOT EXISTS agent_group_workspace_revisions (
            id BIGSERIAL PRIMARY KEY,
            group_id UUID NOT NULL REFERENCES agent_groups (id) ON DELETE RESTRICT,
            document_id UUID NOT NULL, revision INT NOT NULL, work_id UUID NOT NULL,
            author VARCHAR(16) NOT NULL, kind VARCHAR(16) NOT NULL, title VARCHAR(150) NOT NULL,
            body TEXT NOT NULL, provenance JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (group_id, document_id, revision)
        );
        CREATE INDEX IF NOT EXISTS idx_group_workspace_cursor ON agent_group_workspace_revisions (group_id, id);
        CREATE INDEX IF NOT EXISTS idx_group_workspace_work ON agent_group_workspace_revisions (group_id, work_id);
        UPDATE agent_groups SET meeting_config = meeting_config ||
            jsonb_build_object('mode', 'event', 'starts_at', to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'))
        WHERE architecture_id = 'dsh' AND meeting_config @> '{"enabled": true}' AND NOT meeting_config ? 'mode';
    """


async def downgrade(db: BaseDBAsyncClient) -> str:
    raise RuntimeError("Roll back the application without dropping workspace or activity history.")
