from tortoise import BaseDBAsyncClient


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        ALTER TABLE bot_instances
        ADD COLUMN IF NOT EXISTS paper_config JSONB NOT NULL DEFAULT '{}'::jsonb;

        ALTER TABLE exchange_adapters
        ADD COLUMN IF NOT EXISTS testnet_verification_evidence JSONB NOT NULL DEFAULT '{}'::jsonb;

        CREATE TABLE IF NOT EXISTS bot_paper_positions (
            id UUID PRIMARY KEY,
            account_id UUID REFERENCES bot_paper_accounts(id) ON DELETE SET NULL,
            bot_id UUID REFERENCES bot_instances(id) ON DELETE SET NULL,
            symbol VARCHAR(20) NOT NULL,
            side VARCHAR(10) NOT NULL DEFAULT 'FLAT',
            quantity DECIMAL(28,12) NOT NULL DEFAULT 0,
            average_price DECIMAL(20,8) NOT NULL DEFAULT 0,
            realized_pnl DECIMAL(20,8) NOT NULL DEFAULT 0,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT bot_paper_positions_account_symbol_unique UNIQUE (account_id, symbol)
        );
    """


async def downgrade(db: BaseDBAsyncClient) -> str:
    return """
        DROP TABLE IF EXISTS bot_paper_positions;
        ALTER TABLE exchange_adapters DROP COLUMN IF EXISTS testnet_verification_evidence;
        ALTER TABLE bot_instances DROP COLUMN IF EXISTS paper_config;
    """
