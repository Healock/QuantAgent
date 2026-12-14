import asyncio
import logging
import os

import uvicorn
from tortoise.contrib.fastapi import register_tortoise

from quantagent.api.core import create_app
from quantagent.core.gate_execution_schema import GATE_EXECUTION_DDL
from quantagent.core.logger import configure_engine_logging
from quantagent.core.result_bridge import result_bridge
from quantagent.core.tortoise_config import TORTOISE_ORM
from quantagent.api.routers.models import ensure_builtin_model_data
from quantagent.services.data_sources import ensure_builtin_data_sources
from quantagent.services.news_context import ensure_builtin_news_profiles
from quantagent.services.gate_book_archive import archive_maintenance, collect_books, configured_pairs
from quantagent.services.market_data import market_data_service
from quantagent.services.macro_archive import start_macro_archive, stop_macro_archive
from quantagent.services.agent_group_service import run_service as run_agent_groups
from quantagent.api.routers.market import ensure_bot_display_colors
from quantagent.services.plugin.manager import plugin_manager
from quantagent.models.exchange import ExchangeAdapter
from quantagent.services.secret_box import encrypt_secret
from tortoise import connections

app = create_app()
configure_engine_logging()
logger = logging.getLogger("quantagent.engine")


def _is_production_runtime() -> bool:
    return os.getenv("QUANTAGENT_ENV", "").strip().lower() in {"prod", "production", "staging"}


def runtime_schema_compat_enabled() -> bool:
    raw = os.getenv("QUANTAGENT_RUNTIME_SCHEMA_COMPAT")
    if raw is not None:
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    return not _is_production_runtime()


def schema_autogenerate_enabled() -> bool:
    raw = os.getenv("QUANTAGENT_GENERATE_SCHEMAS")
    if raw is not None:
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    return runtime_schema_compat_enabled()


register_tortoise(
    app,
    config=TORTOISE_ORM,
    generate_schemas=schema_autogenerate_enabled(),
    add_exception_handlers=True,
)


async def load_plugins():
    logger.info("Scanning and loading plugins.")
    await plugin_manager.init_plugins()
    logger.info("Loaded %s plugins.", len(plugin_manager.loaded_plugins))


async def start_result_bridge():
    app.state.result_bridge_task = asyncio.create_task(result_bridge.run())
    logger.info("Result bridge started.")


async def start_market_data_service():
    app.state.market_data_task = asyncio.create_task(market_data_service.run())
    logger.info("Market data service started.")


async def start_agent_group_service():
    app.state.agent_group_task = asyncio.create_task(run_agent_groups())


async def stop_agent_group_service():
    task = getattr(app.state, "agent_group_task", None)
    if task:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


async def start_gate_research_archive():
    app.state.gate_research_tasks = [asyncio.create_task(archive_maintenance())]
    if pairs := configured_pairs():
        app.state.gate_research_tasks.append(asyncio.create_task(collect_books(pairs)))


async def stop_gate_research_archive():
    tasks = getattr(app.state, "gate_research_tasks", [])
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def init_model_registry():
    await ensure_builtin_model_data()
    await ensure_builtin_data_sources()
    await ensure_builtin_news_profiles()
    logger.info("Model provider scenes, data sources, and default hybrid group initialized.")


async def ensure_runtime_schema():
    connection = connections.get("default")
    await connection.execute_query(
        """
        ALTER TABLE bot_instances
        ADD COLUMN IF NOT EXISTS market_config JSONB NOT NULL DEFAULT '{}'::jsonb,
        ADD COLUMN IF NOT EXISTS news_config JSONB NOT NULL DEFAULT '{}'::jsonb,
        ADD COLUMN IF NOT EXISTS paper_config JSONB NOT NULL DEFAULT '{}'::jsonb,
        ADD COLUMN IF NOT EXISTS data_source_id UUID,
        ADD COLUMN IF NOT EXISTS exchange_adapter_id UUID REFERENCES exchange_adapters(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS live_gate_status VARCHAR(40) NOT NULL DEFAULT 'UNCONFIGURED',
        ADD COLUMN IF NOT EXISTS armed_at TIMESTAMP,
        ADD COLUMN IF NOT EXISTS armed_by VARCHAR(100)
        """
    )
    await connection.execute_query(
        """
        CREATE TABLE IF NOT EXISTS market_data_sources (
            id UUID PRIMARY KEY,
            name VARCHAR(120) NOT NULL UNIQUE,
            provider VARCHAR(20) NOT NULL DEFAULT 'ccxt',
            exchange VARCHAR(40),
            mock_scenario VARCHAR(80),
            seed INT,
            is_default BOOLEAN NOT NULL DEFAULT FALSE,
            enabled BOOLEAN NOT NULL DEFAULT TRUE,
            config JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    await connection.execute_query(
        """
        CREATE TABLE IF NOT EXISTS news_profiles (
            id UUID PRIMARY KEY,
            name VARCHAR(100) NOT NULL UNIQUE,
            mode VARCHAR(20) NOT NULL DEFAULT 'mock',
            provider VARCHAR(80) NOT NULL DEFAULT 'mock',
            description TEXT,
            config JSONB NOT NULL DEFAULT '{}'::jsonb,
            is_default BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    await connection.execute_query(
        """
        CREATE TABLE IF NOT EXISTS news_events (
            id UUID PRIMARY KEY,
            profile_id UUID REFERENCES news_profiles(id) ON DELETE SET NULL,
            symbol VARCHAR(20) NOT NULL,
            headline VARCHAR(300) NOT NULL,
            source VARCHAR(100) NOT NULL,
            published_at TIMESTAMP NOT NULL,
            summary TEXT,
            sentiment DOUBLE PRECISION,
            tags JSONB NOT NULL DEFAULT '[]'::jsonb,
            raw_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT news_event_unique UNIQUE (profile_id, symbol, published_at, headline)
        )
        """
    )
    await connection.execute_query(
        """
        ALTER TABLE bot_strategies
        ADD COLUMN IF NOT EXISTS archived_at TIMESTAMP,
        ADD COLUMN IF NOT EXISTS current_version_id UUID
        """
    )
    await connection.execute_query(
        """
        UPDATE bot_strategies strategy
        SET current_version_id = version.id
        FROM (
            SELECT DISTINCT ON (strategy_id) strategy_id, id
            FROM bot_strategy_versions
            WHERE strategy_id IS NOT NULL
            ORDER BY strategy_id, created_at DESC
        ) version
        WHERE strategy.current_version_id IS NULL
          AND strategy.id = version.strategy_id
        """
    )
    await connection.execute_query(
        """
        ALTER TABLE exchange_adapters
        ADD COLUMN IF NOT EXISTS api_key_encrypted TEXT,
        ADD COLUMN IF NOT EXISTS api_secret_encrypted TEXT,
        ADD COLUMN IF NOT EXISTS passphrase_encrypted TEXT,
        ADD COLUMN IF NOT EXISTS supports_perpetual BOOLEAN NOT NULL DEFAULT FALSE,
        ADD COLUMN IF NOT EXISTS supports_isolated_margin BOOLEAN NOT NULL DEFAULT FALSE,
        ADD COLUMN IF NOT EXISTS supports_protective_orders BOOLEAN NOT NULL DEFAULT FALSE,
        ADD COLUMN IF NOT EXISTS tested_at TIMESTAMP,
        ADD COLUMN IF NOT EXISTS testnet_verified_at TIMESTAMP,
        ADD COLUMN IF NOT EXISTS testnet_verification_evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
        ADD COLUMN IF NOT EXISTS verified_by_testnet_adapter_id UUID,
        ADD COLUMN IF NOT EXISTS live_verified_at TIMESTAMP,
        ADD COLUMN IF NOT EXISTS eligible_for_live BOOLEAN NOT NULL DEFAULT FALSE,
        ALTER COLUMN api_key DROP NOT NULL,
        ALTER COLUMN api_secret DROP NOT NULL
        """
    )
    migrated_secrets = 0
    for adapter in await ExchangeAdapter.all():
        changed = False
        if adapter.api_key and not adapter.api_key_encrypted:
            adapter.api_key_encrypted = encrypt_secret(adapter.api_key)
            adapter.api_key = None
            changed = True
        if adapter.api_secret and not adapter.api_secret_encrypted:
            adapter.api_secret_encrypted = encrypt_secret(adapter.api_secret)
            adapter.api_secret = None
            changed = True
        if adapter.passphrase and not adapter.passphrase_encrypted:
            adapter.passphrase_encrypted = encrypt_secret(adapter.passphrase)
            adapter.passphrase = None
            changed = True
        if changed:
            adapter.eligible_for_live = False
            await adapter.save()
            migrated_secrets += 1
    await connection.execute_query(
        """
        ALTER TABLE bot_strategy_versions
        ADD COLUMN IF NOT EXISTS source_language VARCHAR(20) NOT NULL DEFAULT 'json_dsl',
        ADD COLUMN IF NOT EXISTS source_code TEXT,
        ADD COLUMN IF NOT EXISTS artifact_path TEXT,
        ADD COLUMN IF NOT EXISTS artifact_hash VARCHAR(64),
        ADD COLUMN IF NOT EXISTS sdk_version VARCHAR(40),
        ADD COLUMN IF NOT EXISTS parent_version_id UUID,
        ADD COLUMN IF NOT EXISTS change_origin VARCHAR(30) NOT NULL DEFAULT 'generated',
        ADD COLUMN IF NOT EXISTS change_note TEXT,
        ADD COLUMN IF NOT EXISTS validation_status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
        ADD COLUMN IF NOT EXISTS backtest_status VARCHAR(30) NOT NULL DEFAULT 'NOT_RUN'
        """
    )
    await connection.execute_query(
        """
        CREATE TABLE IF NOT EXISTS live_order_intents (
            id UUID PRIMARY KEY,
            bot_id UUID NOT NULL REFERENCES bot_instances(id) ON DELETE CASCADE,
            strategy_id UUID,
            signal_event_id UUID,
            environment VARCHAR(20) NOT NULL DEFAULT 'LIVE',
            symbol VARCHAR(40) NOT NULL,
            direction VARCHAR(10) NOT NULL,
            leverage DOUBLE PRECISION NOT NULL,
            position_size DECIMAL(30,12) NOT NULL,
            stop_loss DECIMAL(30,12) NOT NULL,
            take_profit DECIMAL(30,12) NOT NULL,
            status VARCHAR(30) NOT NULL DEFAULT 'PENDING',
            rejection_reason TEXT,
            payload JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    await connection.execute_query(
        """
        CREATE TABLE IF NOT EXISTS live_orders (
            id UUID PRIMARY KEY,
            intent_id UUID NOT NULL REFERENCES live_order_intents(id) ON DELETE CASCADE,
            adapter_id UUID REFERENCES exchange_adapters(id) ON DELETE SET NULL,
            exchange_order_id VARCHAR(160),
            order_role VARCHAR(20) NOT NULL,
            side VARCHAR(10) NOT NULL,
            order_type VARCHAR(30) NOT NULL,
            amount DECIMAL(30,12) NOT NULL,
            price DECIMAL(30,12),
            reduce_only BOOLEAN NOT NULL DEFAULT FALSE,
            status VARCHAR(30) NOT NULL DEFAULT 'PENDING',
            raw_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    await connection.execute_query(
        """
        CREATE TABLE IF NOT EXISTS live_fills (
            id UUID PRIMARY KEY,
            order_id UUID NOT NULL REFERENCES live_orders(id) ON DELETE CASCADE,
            exchange_fill_id VARCHAR(160),
            price DECIMAL(30,12) NOT NULL,
            amount DECIMAL(30,12) NOT NULL,
            fee DECIMAL(30,12),
            raw_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    for statement in GATE_EXECUTION_DDL:
        await connection.execute_query(statement)
    await connection.execute_query(
        """
        CREATE TABLE IF NOT EXISTS execution_audit_events (
            id UUID PRIMARY KEY,
            bot_id UUID REFERENCES bot_instances(id) ON DELETE SET NULL,
            event_type VARCHAR(80) NOT NULL,
            environment VARCHAR(20) NOT NULL DEFAULT 'LIVE',
            payload JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    await connection.execute_query(
        """
        CREATE TABLE IF NOT EXISTS agent_runs (
            id UUID PRIMARY KEY,
            bot_id UUID REFERENCES bot_instances(id) ON DELETE SET NULL,
            scene VARCHAR(80) NOT NULL DEFAULT 'conversation',
            status VARCHAR(30) NOT NULL DEFAULT 'PENDING',
            executor VARCHAR(30) NOT NULL DEFAULT 'docker',
            code TEXT NOT NULL,
            stdout TEXT,
            stderr TEXT,
            returncode INT,
            duration_ms DOUBLE PRECISION,
            error TEXT,
            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    await connection.execute_query(
        """
        CREATE TABLE IF NOT EXISTS agent_tool_calls (
            id UUID PRIMARY KEY,
            run_id UUID NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
            tool_name VARCHAR(120) NOT NULL,
            arguments JSONB NOT NULL DEFAULT '{}'::jsonb,
            result_summary JSONB NOT NULL DEFAULT '{}'::jsonb,
            status VARCHAR(30) NOT NULL DEFAULT 'COMPLETED',
            elapsed_ms DOUBLE PRECISION,
            error TEXT,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    await connection.execute_query(
        """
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
        )
        """
    )
    logger.info("Runtime schema compatibility checks completed; migrated %s adapter credential record(s).", migrated_secrets)
    await ensure_bot_display_colors()


async def stop_result_bridge():
    result_bridge.stop()
    task = getattr(app.state, "result_bridge_task", None)
    if task:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    logger.info("Result bridge stopped.")


async def stop_market_data_service():
    market_data_service.stop()
    task = getattr(app.state, "market_data_task", None)
    if task:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    logger.info("Market data service stopped.")


app.router.on_startup.append(load_plugins)
if runtime_schema_compat_enabled():
    app.router.on_startup.append(ensure_runtime_schema)
else:
    logger.info("Runtime schema compatibility DDL is disabled; apply Aerich migrations before startup.")
app.router.on_startup.append(init_model_registry)
app.router.on_startup.append(start_result_bridge)
app.router.on_startup.append(start_market_data_service)
app.router.on_startup.append(start_agent_group_service)
app.router.on_startup.append(start_macro_archive)
app.router.on_startup.append(start_gate_research_archive)
app.router.on_shutdown.append(stop_result_bridge)
app.router.on_shutdown.append(stop_market_data_service)
app.router.on_shutdown.append(stop_agent_group_service)
app.router.on_shutdown.append(stop_macro_archive)
app.router.on_shutdown.append(stop_gate_research_archive)


if __name__ == "__main__":
    reload_enabled = os.getenv("QUANTAGENT_RELOAD", "false").lower() == "true"
    uvicorn.run("run:app", host="0.0.0.0", port=7800, reload=reload_enabled)
