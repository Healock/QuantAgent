from tortoise import BaseDBAsyncClient


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        CREATE TABLE IF NOT EXISTS macro_observations (
            id BIGSERIAL PRIMARY KEY,
            source VARCHAR(24) NOT NULL,
            source_key VARCHAR(128) NOT NULL,
            event_day DATE NOT NULL,
            observed_ms BIGINT NOT NULL,
            revision VARCHAR(64) NOT NULL,
            payload JSONB NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_macro_observation_window ON macro_observations (event_day, observed_ms);
        CREATE INDEX IF NOT EXISTS idx_macro_observation_source ON macro_observations (source, source_key, observed_ms DESC);
    """


async def downgrade(db: BaseDBAsyncClient) -> str:
    raise RuntimeError("Roll back the application without dropping macro observations.")
