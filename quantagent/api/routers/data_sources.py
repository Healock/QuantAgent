from __future__ import annotations

import uuid
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from quantagent.models.market_data_source import MarketDataSource, MarketDataSourceProvider
from quantagent.services.data_sources import (
    ensure_builtin_data_sources,
    serialize_data_source,
    set_default_data_source,
)
from quantagent.services.market_data import ensure_mock_candles, fetch_public_candles
from quantagent.services.mock_market import MOCK_PROVIDER, normalize_mock_scenario, normalize_mock_seed

router = APIRouter()


class DataSourcePayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    provider: str = Field(pattern="^(mock|ccxt)$")
    exchange: Optional[str] = None
    mock_scenario: Optional[str] = None
    seed: Optional[int] = None
    enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict)


class FetchCandlesPayload(BaseModel):
    symbol: str = "ETH_USDT"
    timeframe: str = "1h"
    limit: int = Field(default=5000, ge=1, le=10000)


def _apply_payload(source: MarketDataSource, payload: DataSourcePayload) -> None:
    provider = payload.provider.lower()
    source.name = payload.name
    source.provider = MarketDataSourceProvider.MOCK if provider == MOCK_PROVIDER else MarketDataSourceProvider.CCXT
    source.enabled = payload.enabled
    source.config = payload.config or {}
    if provider == MOCK_PROVIDER:
        source.exchange = MOCK_PROVIDER
        source.mock_scenario = normalize_mock_scenario(payload.mock_scenario)
        source.seed = normalize_mock_seed(payload.seed)
    else:
        source.exchange = str(payload.exchange or "okx").strip().lower()
        source.mock_scenario = None
        source.seed = None


@router.get("")
@router.get("/")
async def list_data_sources():
    await ensure_builtin_data_sources()
    rows = await MarketDataSource.all().order_by("-is_default", "provider", "exchange", "name")
    return {"status": "success", "data": [await serialize_data_source(row) for row in rows]}


@router.post("")
@router.post("/")
async def create_data_source(payload: DataSourcePayload):
    source = MarketDataSource(id=uuid.uuid4(), is_default=False)
    _apply_payload(source, payload)
    await source.save()
    return {"status": "success", "data": await serialize_data_source(source)}


@router.put("/{source_id}")
async def update_data_source(source_id: str, payload: DataSourcePayload):
    source = await MarketDataSource.get_or_none(id=source_id)
    if not source:
        raise HTTPException(status_code=404, detail="Data source not found.")
    _apply_payload(source, payload)
    await source.save()
    return {"status": "success", "data": await serialize_data_source(source)}


@router.post("/{source_id}/default")
async def make_default_data_source(source_id: str):
    source = await MarketDataSource.get_or_none(id=source_id)
    if not source:
        raise HTTPException(status_code=404, detail="Data source not found.")
    await set_default_data_source(source)
    return {"status": "success", "data": await serialize_data_source(source)}


@router.post("/{source_id}/refresh-status")
async def refresh_data_source_status(source_id: str):
    source = await MarketDataSource.get_or_none(id=source_id)
    if not source:
        raise HTTPException(status_code=404, detail="Data source not found.")
    return {"status": "success", "data": await serialize_data_source(source)}


@router.post("/{source_id}/fetch-candles")
async def fetch_data_source_candles(source_id: str, payload: FetchCandlesPayload):
    source = await MarketDataSource.get_or_none(id=source_id, enabled=True)
    if not source:
        raise HTTPException(status_code=404, detail="Data source not found or disabled.")
    provider = source.provider.value if hasattr(source.provider, "value") else str(source.provider)
    if provider == MOCK_PROVIDER:
        candles = await ensure_mock_candles(
            payload.symbol,
            payload.timeframe,
            payload.limit,
            scenario=source.mock_scenario,
            seed=source.seed,
        )
    else:
        candles = await fetch_public_candles(payload.symbol, payload.timeframe, payload.limit, exchange_id=source.exchange)
    return {
        "status": "success",
        "data": {
            "source": await serialize_data_source(source),
            "candles": len(candles),
            "symbol": payload.symbol.upper().replace("/", "_"),
            "timeframe": payload.timeframe,
        },
    }
