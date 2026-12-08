from tortoise import BaseDBAsyncClient


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        CREATE TABLE IF NOT EXISTS market_research_samples (
            id BIGSERIAL PRIMARY KEY,
            symbol VARCHAR(25) NOT NULL,
            kind VARCHAR(24) NOT NULL,
            scope VARCHAR(64) NOT NULL,
            bucket_ms BIGINT NOT NULL,
            revision VARCHAR(64) NOT NULL DEFAULT '',
            observed_ms BIGINT NOT NULL,
            payload JSONB NOT NULL,
            UNIQUE (symbol, kind, scope, bucket_ms, revision)
        );
        CREATE INDEX IF NOT EXISTS idx_market_research_kind_bucket ON market_research_samples (kind, bucket_ms);
        CREATE INDEX IF NOT EXISTS idx_market_research_observed ON market_research_samples (observed_ms);
    """


async def downgrade(db: BaseDBAsyncClient) -> str:
    raise RuntimeError("Roll back the application without dropping market research observations.")
