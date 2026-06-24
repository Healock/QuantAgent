from __future__ import annotations

import os
import uuid
from datetime import datetime
from typing import Any

from tortoise.functions import Count, Max

from quantagent.models.market_candle import MarketCandle
from quantagent.models.market_data_source import MarketDataSource, MarketDataSourceProvider
from quantagent.services.market_source import global_market_config, normalize_market_config
from quantagent.services.mock_market import DEFAULT_MOCK_SCENARIO, MOCK_PROVIDER, normalize_mock_scenario, normalize_mock_seed, serialize_mock_scenarios


DEFAULT_CCXT_EXCHANGES = ["okx", "gate", "bybit", "kucoin"]


class DataSourceResolutionError(RuntimeError):
    pass


def provider_value(value: Any) -> str:
    return value.value if hasattr(value, "value") else str(value or "")


def source_exchange(source: MarketDataSource | None) -> str | None:
    if not source:
        return None
    return MOCK_PROVIDER if provider_value(source.provider) == MOCK_PROVIDER else source.exchange


def source_to_market_config(source: MarketDataSource | None) -> dict[str, Any]:
    if not source:
        return global_market_config()
    provider = provider_value(source.provider)
    if provider == MOCK_PROVIDER:
        return {
            "inherit_global": False,
            "provider": MOCK_PROVIDER,
            "scenario": normalize_mock_scenario(source.mock_scenario),
            "seed": normalize_mock_seed(source.seed),
            "symbol": str((source.config or {}).get("symbol") or os.getenv("QUANTAGENT_MOCK_SYMBOL", "ETH_USDT")).upper().replace("/", "_"),
            "timeframe": str((source.config or {}).get("timeframe") or os.getenv("QUANTAGENT_MARKET_TIMEFRAME", "1h")),
            "data_source_id": str(source.id),
            "data_source_name": source.name,
        }
    return {
        "inherit_global": False,
        "provider": "ccxt",
        "exchange": str(source.exchange or os.getenv("QUANTAGENT_MARKET_EXCHANGE", "okx")).lower(),
        "timeframe": str((source.config or {}).get("timeframe") or os.getenv("QUANTAGENT_MARKET_TIMEFRAME", "1h")),
        "data_source_id": str(source.id),
        "data_source_name": source.name,
    }


async def ensure_builtin_data_sources() -> None:
    global_config = global_market_config()
    selected_provider = global_config.get("provider", "ccxt")
    selected_exchange = str(global_config.get("exchange") or "okx").lower()
    selected_scenario = normalize_mock_scenario(global_config.get("scenario") or DEFAULT_MOCK_SCENARIO)

    mock = await MarketDataSource.get_or_none(provider=MarketDataSourceProvider.MOCK, mock_scenario=selected_scenario)
    if not mock:
        mock = await MarketDataSource.create(
            id=uuid.uuid4(),
            name=f"Mock {selected_scenario}",
            provider=MarketDataSourceProvider.MOCK,
            exchange=MOCK_PROVIDER,
            mock_scenario=selected_scenario,
            seed=normalize_mock_seed(global_config.get("seed")),
            is_default=selected_provider == MOCK_PROVIDER,
            enabled=True,
            config={"symbol": global_config.get("symbol", "ETH_USDT"), "timeframe": global_config.get("timeframe", "1h")},
        )
    elif selected_provider == MOCK_PROVIDER and not mock.is_default:
        await set_default_data_source(mock)

    for exchange in DEFAULT_CCXT_EXCHANGES:
        row = await MarketDataSource.get_or_none(provider=MarketDataSourceProvider.CCXT, exchange=exchange)
        if not row:
            row = await MarketDataSource.create(
                id=uuid.uuid4(),
                name=f"CCXT {exchange.upper()}",
                provider=MarketDataSourceProvider.CCXT,
                exchange=exchange,
                is_default=selected_provider != MOCK_PROVIDER and exchange == selected_exchange,
                enabled=True,
                config={"timeframe": global_config.get("timeframe", "1h")},
            )
        elif selected_provider != MOCK_PROVIDER and exchange == selected_exchange and not row.is_default:
            await set_default_data_source(row)

    if not await MarketDataSource.filter(is_default=True).exists():
        fallback = await MarketDataSource.filter(provider=MarketDataSourceProvider.CCXT, exchange=selected_exchange).first()
        fallback = fallback or await MarketDataSource.filter(enabled=True).first()
        if fallback:
            await set_default_data_source(fallback)


async def set_default_data_source(source: MarketDataSource) -> None:
    await MarketDataSource.filter(is_default=True).update(is_default=False)
    source.is_default = True
    source.enabled = True
    await source.save()


async def default_data_source() -> MarketDataSource | None:
    await ensure_builtin_data_sources()
    return await MarketDataSource.filter(is_default=True, enabled=True).first()


async def resolve_data_source(source_id: str | uuid.UUID | None) -> MarketDataSource | None:
    if source_id:
        return await MarketDataSource.get_or_none(id=source_id, enabled=True)
    return await default_data_source()


async def resolve_bot_data_source(bot: Any) -> MarketDataSource | None:
    data_source_id = getattr(bot, "data_source_id", None)
    if data_source_id:
        source = await MarketDataSource.get_or_none(id=data_source_id, enabled=True)
        if source:
            return source
        raise DataSourceResolutionError(f"Bot data source {data_source_id} was not found or is disabled.")

    raw_config = getattr(bot, "market_config", None) or {}
    config = normalize_market_config(raw_config)
    if config.get("inherit_global", True):
        return await default_data_source()
    if config.get("provider") == MOCK_PROVIDER:
        scenario = normalize_mock_scenario(config.get("scenario"))
        source = await MarketDataSource.get_or_none(provider=MarketDataSourceProvider.MOCK, mock_scenario=scenario, enabled=True)
        if source:
            return source
        raise DataSourceResolutionError(f"Mock data source for scenario {scenario} was not found or is disabled.")
    exchange = str(config.get("exchange") or "okx").lower()
    source = await MarketDataSource.get_or_none(provider=MarketDataSourceProvider.CCXT, exchange=exchange, enabled=True)
    if source:
        return source
    raise DataSourceResolutionError(f"CCXT data source for exchange {exchange} was not found or is disabled.")


async def resolve_bot_market_config_async(bot: Any) -> dict[str, Any]:
    source = await resolve_bot_data_source(bot)
    return source_to_market_config(source)


def dataset_key_from_metrics(metrics: dict[str, Any] | None) -> str | None:
    dataset = (metrics or {}).get("dataset") or {}
    data_source_id = dataset.get("data_source_id")
    symbol = dataset.get("symbol")
    timeframe = dataset.get("timeframe")
    if not data_source_id or not symbol or not timeframe:
        return None
    return f"{data_source_id}:{str(symbol).upper().replace('/', '_')}:{timeframe}"


def dataset_key(data_source_id: str, symbol: str, timeframe: str) -> str:
    return f"{data_source_id}:{str(symbol).upper().replace('/', '_')}:{timeframe}"


async def candle_stats(source: MarketDataSource) -> dict[str, Any]:
    exchange = source_exchange(source)
    query = MarketCandle.filter(exchange=exchange) if exchange else MarketCandle.all()
    rows = await query.group_by("symbol", "timeframe").annotate(count=Count("id"), latest=Max("timestamp")).values("symbol", "timeframe", "count", "latest")
    total = sum(int(row.get("count") or 0) for row in rows)
    latest_values = [row.get("latest") for row in rows if row.get("latest")]
    latest = max(latest_values) if latest_values else None
    return {
        "candle_count": total,
        "latest_candle_time": latest.isoformat() if isinstance(latest, datetime) else None,
        "markets": [
            {
                "symbol": row.get("symbol"),
                "timeframe": row.get("timeframe"),
                "count": int(row.get("count") or 0),
                "latest": row.get("latest").isoformat() if row.get("latest") else None,
            }
            for row in rows
        ],
    }


async def serialize_data_source(source: MarketDataSource, include_stats: bool = True) -> dict[str, Any]:
    payload = {
        "id": str(source.id),
        "name": source.name,
        "provider": provider_value(source.provider),
        "exchange": source.exchange,
        "mock_scenario": source.mock_scenario,
        "seed": source.seed,
        "is_default": source.is_default,
        "enabled": source.enabled,
        "config": source.config or {},
        "created_at": source.created_at.isoformat() if source.created_at else None,
        "updated_at": source.updated_at.isoformat() if source.updated_at else None,
        "mock_scenarios": serialize_mock_scenarios() if provider_value(source.provider) == MOCK_PROVIDER else [],
    }
    if include_stats:
        payload.update(await candle_stats(source))
    return payload
