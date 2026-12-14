# Shared by the migration and the legacy startup schema compatibility path.
GATE_EXECUTION_DDL = (
    """
    ALTER TABLE live_orders
        ADD COLUMN IF NOT EXISTS client_order_id VARCHAR(30),
        ADD COLUMN IF NOT EXISTS venue_order_key VARCHAR(64),
        ADD COLUMN IF NOT EXISTS market_scope VARCHAR(80),
        ADD COLUMN IF NOT EXISTS submission JSONB NOT NULL DEFAULT '{}'::jsonb,
        ADD COLUMN IF NOT EXISTS reconcile_pending BOOLEAN NOT NULL DEFAULT FALSE,
        ADD COLUMN IF NOT EXISTS reconcile_reason VARCHAR(64),
        ADD COLUMN IF NOT EXISTS reported_filled DECIMAL(30,12)
    """,
    """
    ALTER TABLE live_fills ADD COLUMN IF NOT EXISTS venue_fill_key VARCHAR(64)
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_live_order_client_id ON live_orders (client_order_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_live_order_venue_key ON live_orders (venue_order_key)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_live_fill_venue_key ON live_fills (venue_fill_key)",
)
