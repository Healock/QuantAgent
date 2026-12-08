from tortoise import BaseDBAsyncClient


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        CREATE TABLE IF NOT EXISTS factors (
            id UUID PRIMARY KEY,
            name VARCHAR(120) NOT NULL UNIQUE,
            description TEXT NOT NULL DEFAULT '',
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS factor_versions (
            id UUID PRIMARY KEY,
            factor_id UUID NOT NULL REFERENCES factors(id) ON DELETE RESTRICT,
            version VARCHAR(40) NOT NULL,
            language VARCHAR(8) NOT NULL,
            definition JSONB NOT NULL,
            source_hash VARCHAR(64) NOT NULL,
            status VARCHAR(12) NOT NULL,
            validation_errors JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (factor_id, version)
        );
        CREATE TABLE IF NOT EXISTS factor_computations (
            id UUID PRIMARY KEY,
            factor_version_id UUID NOT NULL REFERENCES factor_versions(id) ON DELETE RESTRICT,
            scope VARCHAR(200),
            evidence_key VARCHAR(200),
            input_hash VARCHAR(64) NOT NULL,
            input_ohlcv JSONB NOT NULL,
            parameters JSONB NOT NULL,
            dependencies JSONB NOT NULL,
            status VARCHAR(12) NOT NULL,
            runner_image VARCHAR(160),
            output JSONB NOT NULL,
            errors JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_factor_computation_history
            ON factor_computations (factor_version_id, created_at DESC);
        ALTER TABLE factors ADD COLUMN IF NOT EXISTS owner_group_id UUID;
        CREATE INDEX IF NOT EXISTS idx_factors_owner_group_id ON factors (owner_group_id);
        ALTER TABLE bot_strategies ADD COLUMN IF NOT EXISTS owner_group_id UUID;
        CREATE INDEX IF NOT EXISTS idx_bot_strategies_owner_group_id ON bot_strategies (owner_group_id);
    """


async def downgrade(db: BaseDBAsyncClient) -> str:
    raise RuntimeError("Roll back the application with the factor registry preserved.")
