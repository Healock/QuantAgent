from tortoise import BaseDBAsyncClient


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        CREATE TABLE IF NOT EXISTS agent_groups (
            id UUID PRIMARY KEY, name VARCHAR(100) NOT NULL UNIQUE,
            roles JSONB NOT NULL, manifest JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS agent_group_bindings (
            bot_id UUID PRIMARY KEY REFERENCES bot_instances(id) ON DELETE CASCADE,
            group_id UUID NOT NULL REFERENCES agent_groups(id) ON DELETE RESTRICT
        );
        CREATE TABLE IF NOT EXISTS agent_group_bars (
            id BIGSERIAL PRIMARY KEY, feed VARCHAR(64) NOT NULL,
            time TIMESTAMPTZ NOT NULL, ohlcv JSONB NOT NULL, UNIQUE (feed, time)
        );
        CREATE TABLE IF NOT EXISTS agent_group_runs (
            id UUID PRIMARY KEY, group_id UUID NOT NULL REFERENCES agent_groups(id) ON DELETE RESTRICT,
            bot_id UUID REFERENCES bot_instances(id) ON DELETE SET NULL, bot_ref UUID NOT NULL,
            strategy_version_id UUID NOT NULL, feed VARCHAR(64) NOT NULL, bar_time TIMESTAMPTZ NOT NULL,
            status VARCHAR(24) NOT NULL DEFAULT 'QUEUED', context JSONB NOT NULL,
            stages JSONB NOT NULL, reason VARCHAR(250) NOT NULL DEFAULT '', ready_after TIMESTAMPTZ,
            last_exit_bar TIMESTAMPTZ, trade_id UUID UNIQUE REFERENCES trade_logs(id) ON DELETE SET NULL,
            settlement JSONB NOT NULL, recap JSONB NOT NULL, recap_status VARCHAR(16) NOT NULL DEFAULT 'NONE',
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (bot_ref, feed, bar_time)
        );
        CREATE INDEX IF NOT EXISTS qa_group_run_status ON agent_group_runs (status);
        CREATE INDEX IF NOT EXISTS qa_group_run_recap ON agent_group_runs (recap_status);
        CREATE INDEX IF NOT EXISTS qa_group_run_group_time ON agent_group_runs (group_id, created_at);
        CREATE TABLE IF NOT EXISTS agent_group_lessons (
            id UUID PRIMARY KEY, run_id UUID NOT NULL REFERENCES agent_group_runs(id) ON DELETE RESTRICT,
            candidate_version_id UUID NOT NULL, experiment VARCHAR(64) NOT NULL UNIQUE, hypothesis VARCHAR(1000) NOT NULL,
            status VARCHAR(24) NOT NULL DEFAULT 'QUEUED', snapshot JSONB NOT NULL, metrics JSONB NOT NULL,
            freeze_at TIMESTAMPTZ, window_end TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (run_id, candidate_version_id)
        );
        CREATE INDEX IF NOT EXISTS qa_group_lesson_status ON agent_group_lessons (status);
        CREATE TABLE IF NOT EXISTS agent_group_actions (
            id UUID PRIMARY KEY, run_id UUID NOT NULL REFERENCES agent_group_runs(id) ON DELETE RESTRICT,
            role VARCHAR(16) NOT NULL, instruction TEXT NOT NULL,
            status VARCHAR(16) NOT NULL DEFAULT 'QUEUED', result JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE (run_id, role)
        );
        CREATE INDEX IF NOT EXISTS qa_group_action_status ON agent_group_actions (status);
    """


async def downgrade(db: BaseDBAsyncClient) -> str:
    return """
        DROP TABLE IF EXISTS agent_group_actions;
        DROP TABLE IF EXISTS agent_group_lessons;
        DROP TABLE IF EXISTS agent_group_runs;
        DROP TABLE IF EXISTS agent_group_bars;
        DROP TABLE IF EXISTS agent_group_bindings;
        DROP TABLE IF EXISTS agent_groups;
    """
