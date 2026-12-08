from tortoise import BaseDBAsyncClient


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        CREATE TABLE IF NOT EXISTS group_execution_configs (
            group_id UUID PRIMARY KEY REFERENCES agent_groups(id) ON DELETE CASCADE,
            account_id UUID UNIQUE,
            account_kind VARCHAR(12) NOT NULL DEFAULT '',
            mode VARCHAR(12) NOT NULL DEFAULT 'observe',
            revision INT NOT NULL DEFAULT 1,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS trading_signals (
            id UUID PRIMARY KEY,
            group_id UUID NOT NULL REFERENCES agent_groups(id) ON DELETE RESTRICT,
            task_id UUID NOT NULL,
            origin VARCHAR(16) NOT NULL,
            symbol VARCHAR(32) NOT NULL,
            direction VARCHAR(8) NOT NULL DEFAULT 'LONG',
            intent VARCHAR(8) NOT NULL,
            reason TEXT NOT NULL,
            evidence_refs JSONB NOT NULL DEFAULT '[]',
            status VARCHAR(16) NOT NULL DEFAULT 'PENDING',
            block_reason VARCHAR(80) NOT NULL DEFAULT '',
            account_id UUID,
            account_kind VARCHAR(12) NOT NULL DEFAULT '',
            route_revision INT,
            strategy_version_id UUID,
            valid_until TIMESTAMPTZ NOT NULL,
            ready_at TIMESTAMPTZ,
            route JSONB NOT NULL DEFAULT '{}',
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (group_id, origin, task_id)
        );
        CREATE INDEX IF NOT EXISTS ix_trading_signals_status ON trading_signals (status);
        CREATE INDEX IF NOT EXISTS ix_trading_signals_group_time ON trading_signals (group_id, created_at);
        CREATE TABLE IF NOT EXISTS signal_execution_events (
            id BIGSERIAL PRIMARY KEY,
            signal_id UUID NOT NULL REFERENCES trading_signals(id) ON DELETE RESTRICT,
            kind VARCHAR(24) NOT NULL,
            payload JSONB NOT NULL DEFAULT '{}',
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            delivered_at TIMESTAMPTZ
        );
        CREATE INDEX IF NOT EXISTS ix_signal_events_delivery ON signal_execution_events (delivered_at, id);
        CREATE INDEX IF NOT EXISTS ix_signal_events_signal ON signal_execution_events (signal_id);
        UPDATE agent_group_runs SET status = 'BLOCKED', reason = 'LEGACY_CANDIDATE'
        WHERE status IN ('QUEUED', 'ANALYZING', 'READY');
    """


async def downgrade(db: BaseDBAsyncClient) -> str:
    raise RuntimeError(
        "Roll back the application without discarding execution history."
    )
