from __future__ import annotations

import hashlib
import os
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from quantagent.models.bot_event_log import BotEventLog
from quantagent.models.agent_group import AgentGroupBinding
from quantagent.models.bot_instance import BotInstance, BotStatus
from quantagent.models.market_candle import MarketCandle
from quantagent.models.trade_log import TradeLog
from quantagent.models.live_execution import LiveFill, LiveOrder
from quantagent.services.market_data import available_market_sources, ensure_mock_candles, fetch_public_candles, market_data_service
from quantagent.services.mock_market import MOCK_PROVIDER, normalize_mock_scenario
from quantagent.services.data_sources import ensure_builtin_data_sources, resolve_data_source, serialize_data_source, source_exchange
from quantagent.models.market_data_source import MarketDataSource

router = APIRouter()


class MockResetPayload(BaseModel):
    bot_id: Optional[str] = None
    symbol: str = "ETH_USDT"
    timeframe: str = "1h"
    scenario: str = "clean_macd_long"
    seed: int = 42


class MockAdvancePayload(BaseModel):
    bot_id: str
    bars: int = Field(default=1, ge=1, le=500)
    symbol: Optional[str] = None
    timeframe: Optional[str] = None
    scenario: Optional[str] = None
    seed: Optional[int] = None


def bot_color(bot_id: str) -> str:
    palette = BOT_COLOR_PALETTE
    digest = int(hashlib.sha1(bot_id.encode("utf-8")).hexdigest()[:8], 16)
    return palette[digest % len(palette)]


BOT_COLOR_PALETTE = [
    "#d84f4f",
    "#2f9e71",
    "#2f7dd3",
    "#c47f20",
    "#7b61d1",
    "#149aa8",
    "#c33d8f",
    "#5f7f3a",
    "#b54f2f",
    "#4760b8",
    "#8a6f22",
    "#1f8f88",
]


async def assign_bot_color(bot_id: Optional[str] = None) -> str:
    used = {bot_display_color(row) for row in await BotInstance.all() if bot_display_color(row)}
    for color in BOT_COLOR_PALETTE:
        if color not in used:
            return color
    index = 0
    while True:
        hue = (index * 137) % 360
        color = _hsl_to_hex(hue, 58, 46)
        if color not in used:
            return color
        index += 1


def _hsl_to_hex(hue: int, saturation: int, lightness: int) -> str:
    saturation_float = saturation / 100
    lightness_float = lightness / 100
    chroma = (1 - abs(2 * lightness_float - 1)) * saturation_float
    x = chroma * (1 - abs((hue / 60) % 2 - 1))
    match hue // 60:
        case 0:
            red, green, blue = chroma, x, 0
        case 1:
            red, green, blue = x, chroma, 0
        case 2:
            red, green, blue = 0, chroma, x
        case 3:
            red, green, blue = 0, x, chroma
        case 4:
            red, green, blue = x, 0, chroma
        case _:
            red, green, blue = chroma, 0, x
    m = lightness_float - chroma / 2
    return "#{:02x}{:02x}{:02x}".format(
        round((red + m) * 255),
        round((green + m) * 255),
        round((blue + m) * 255),
    )


async def ensure_bot_display_colors() -> None:
    for bot in await BotInstance.all().order_by("created_at"):
        if bot_display_color(bot):
            continue
        risk_config = bot.risk_config if isinstance(bot.risk_config, dict) else {}
        risk_config["display_color"] = await assign_bot_color(str(bot.id))
        bot.risk_config = risk_config
        await bot.save(update_fields=["risk_config"])


def color_for_bot(bot: Optional[BotInstance], fallback: str) -> str:
    color = bot_display_color(bot) if bot else None
    if color:
        return color
    return bot_color(fallback)


def bot_display_color(bot: Optional[BotInstance]) -> Optional[str]:
    if not bot or not isinstance(bot.risk_config, dict):
        return None
    color = bot.risk_config.get("display_color")
    return str(color) if color else None


def utc_iso(value: Optional[datetime]) -> Optional[str]:
    if not value:
        return None
    return _as_utc(value).isoformat().replace("+00:00", "Z")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return _as_utc(parsed)


@router.get("/candles")
async def list_candles(
    symbol: str = Query("ETH_USDT"),
    timeframe: str = Query("1m"),
    exchange: Optional[str] = None,
    source: Optional[str] = None,
    scenario: Optional[str] = None,
    seed: Optional[int] = None,
    data_source_id: Optional[str] = None,
    limit: int = Query(300, ge=1, le=5000),
    from_: Optional[str] = Query(None, alias="from"),
    to: Optional[str] = None,
):
    normalized_symbol = symbol.upper().replace("/", "_")
    data_source = await resolve_data_source(data_source_id) if data_source_id else None
    if data_source:
        selected_source = data_source.provider.value if hasattr(data_source.provider, "value") else str(data_source.provider)
        selected_exchange = source_exchange(data_source)
        if selected_source == MOCK_PROVIDER:
            scenario = scenario or data_source.mock_scenario
            seed = seed or data_source.seed
    else:
        selected_source = (source or os.getenv("QUANTAGENT_MARKET_PROVIDER", "ccxt")).lower()
        selected_exchange = MOCK_PROVIDER if selected_source == MOCK_PROVIDER else (exchange or os.getenv("QUANTAGENT_MARKET_EXCHANGE", "okx"))
    if selected_source == MOCK_PROVIDER and not from_ and not to:
        await ensure_mock_candles(
            normalized_symbol,
            timeframe,
            limit,
            scenario=scenario or os.getenv("QUANTAGENT_MOCK_SCENARIO"),
            seed=seed or os.getenv("QUANTAGENT_MOCK_SEED"),
        )
    query = MarketCandle.filter(symbol=normalized_symbol, timeframe=timeframe)
    if selected_exchange and selected_exchange != "all":
        query = query.filter(exchange=selected_exchange)
    start = parse_dt(from_)
    end = parse_dt(to)
    if start:
        query = query.filter(timestamp__gte=start)
    if end:
        query = query.filter(timestamp__lte=end)
    rows = await query.order_by("-timestamp").limit(limit)
    if len(rows) < min(limit, 5000) and not from_ and not to:
        try:
            await fetch_public_candles(normalized_symbol, timeframe, limit, exchange_id=selected_exchange if selected_exchange != "all" else None)
            query = MarketCandle.filter(symbol=normalized_symbol, timeframe=timeframe)
            if selected_exchange and selected_exchange != "all":
                query = query.filter(exchange=selected_exchange)
            rows = await query.order_by("-timestamp").limit(limit)
        except Exception:
            pass
    rows = list(reversed(rows))
    return {
        "status": "success",
        "data": [
            {
                "id": str(row.id),
                "exchange": row.exchange,
                "symbol": row.symbol,
                "timeframe": row.timeframe,
                "time": utc_iso(row.timestamp),
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close),
                "volume": float(row.volume),
                "source": row.source,
            }
            for row in rows
        ],
    }


@router.get("/sources")
async def list_market_sources():
    await ensure_builtin_data_sources()
    compat = available_market_sources()
    sources = await MarketDataSource.all().order_by("-is_default", "provider", "exchange", "name")
    compat["data_sources"] = [await serialize_data_source(row, include_stats=False) for row in sources]
    return {"status": "success", "data": compat}


@router.post("/mock/reset")
async def reset_mock_market(payload: MockResetPayload):
    bot = None
    if payload.bot_id:
        bot = await BotInstance.get_or_none(id=payload.bot_id)
        if not bot:
            raise HTTPException(status_code=404, detail="Bot not found")
    if bot and await AgentGroupBinding.filter(bot_id=bot.id).exists():
        raise HTTPException(409, "The group replay clock is persistent and cannot be reset.")
    result = await market_data_service.reset_mock_cursor(
        bot=bot,
        symbol=payload.symbol,
        timeframe=payload.timeframe,
        scenario=payload.scenario,
        seed=payload.seed,
    )
    await ensure_mock_candles(
        payload.symbol,
        payload.timeframe,
        int(os.getenv("QUANTAGENT_MARKET_CANDLE_LIMIT", "5000")),
        scenario=normalize_mock_scenario(payload.scenario),
        seed=payload.seed,
    )
    return {"status": "success", "data": result}


@router.post("/mock/advance")
async def advance_mock_market(payload: MockAdvancePayload):
    bot = await BotInstance.get_or_none(id=payload.bot_id)
    if not bot:
        raise HTTPException(status_code=404, detail="Bot not found")
    if await AgentGroupBinding.filter(bot_id=bot.id).exists():
        raise HTTPException(409, "Group Mock replay advances through the group worker.")
    try:
        result = await market_data_service.advance_mock_market(
            bot=bot,
            bars=payload.bars,
            symbol=payload.symbol,
            timeframe=payload.timeframe,
            scenario=payload.scenario,
            seed=payload.seed,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "success", "data": result}


@router.get("/overlays")
async def list_market_overlays(
    symbol: str = Query("ETH_USDT"),
    from_: Optional[str] = Query(None, alias="from"),
    to: Optional[str] = None,
):
    normalized_symbol = symbol.upper().replace("/", "_")
    start = parse_dt(from_)
    end = parse_dt(to)

    trade_query = TradeLog.filter(symbol=normalized_symbol)
    if start:
        trade_query = trade_query.filter(created_at__gte=start)
    if end:
        trade_query = trade_query.filter(created_at__lte=end)
    trades = await trade_query.order_by("created_at").limit(500)

    trade_markers = []
    for trade in trades:
        bot = await trade.bot
        side = "BUY" if trade.direction == "LONG" else "SELL"
        bot_id = str(bot.id) if bot else ""
        bot_name = bot.name if bot else "Unknown Bot"
        trade_markers.append(
            {
                "id": str(trade.id),
                "bot_id": bot_id,
                "bot_name": bot_name,
                "bot_color": color_for_bot(bot, bot_id or bot_name),
                "time": utc_iso(trade.created_at),
                "side": side,
                "price": float(trade.entry_price),
                "label": f"{bot_name} {side}",
                "result": trade.result.value if hasattr(trade.result, "value") else trade.result,
                "environment": "PAPER",
            }
        )

    signal_markers = []
    signal_query = BotEventLog.filter(event_type="signal")
    if start:
        signal_query = signal_query.filter(created_at__gte=start)
    if end:
        signal_query = signal_query.filter(created_at__lte=end)
    for event in await signal_query.order_by("created_at").limit(500):
        payload = event.payload or {}
        inner = payload.get("payload") if isinstance(payload.get("payload"), dict) else payload
        event_symbol = str(inner.get("symbol") or "").upper().replace("/", "_")
        if event_symbol != normalized_symbol:
            continue
        action = str(inner.get("action") or "HOLD").upper()
        if action not in {"BUY", "SELL"}:
            continue
        bot = await event.bot if event.bot_id else None
        signal_markers.append(
            {
                "id": str(event.id),
                "bot_id": str(bot.id) if bot else "",
                "bot_name": bot.name if bot else "Unknown Bot",
                "bot_color": color_for_bot(bot, str(bot.id) if bot else "signal"),
                "time": utc_iso(event.created_at),
                "side": action,
                "price": inner.get("price"),
                "label": f"{bot.name if bot else 'Bot'} {action} signal",
                "environment": "SIGNAL",
            }
        )

    protective_order_markers = []
    live_orders = await LiveOrder.filter(intent__symbol=normalized_symbol, order_role__in=["STOP_LOSS", "TAKE_PROFIT"]).order_by("created_at").limit(500)
    for order in live_orders:
        intent = await order.intent
        bot = await intent.bot
        protective_order_markers.append(
            {
                "id": str(order.id),
                "bot_id": str(bot.id),
                "bot_name": bot.name,
                "bot_color": color_for_bot(bot, str(bot.id)),
                "time": utc_iso(order.created_at),
                "side": order.side,
                "price": float(order.price) if order.price is not None else None,
                "label": f"{bot.name} {order.order_role}",
                "environment": intent.environment.value if hasattr(intent.environment, "value") else intent.environment,
            }
        )
    fills = await LiveFill.filter(order__intent__symbol=normalized_symbol).order_by("created_at").limit(500)
    for fill in fills:
        order = await fill.order
        intent = await order.intent
        bot = await intent.bot
        trade_markers.append(
            {
                "id": str(fill.id),
                "bot_id": str(bot.id),
                "bot_name": bot.name,
                "bot_color": color_for_bot(bot, str(bot.id)),
                "time": utc_iso(fill.created_at),
                "side": order.side,
                "price": float(fill.price),
                "label": f"{bot.name} {order.side} fill",
                "result": order.status,
                "environment": intent.environment.value if hasattr(intent.environment, "value") else intent.environment,
            }
        )

    bots = await BotInstance.all()
    runtime_bands = []
    for bot in bots:
        events = await BotEventLog.filter(
            bot=bot,
            event_type__in=["start_requested", "stop_requested"],
        ).order_by("created_at")
        open_start = None
        for event in events:
            if event.event_type == "start_requested":
                open_start = event.created_at
            elif event.event_type == "stop_requested" and open_start:
                band_start = open_start
                band_end = event.created_at
                open_start = None
                if _band_overlaps(band_start, band_end, start, end):
                    runtime_bands.append(_runtime_band(bot, band_start, band_end))
        status = bot.status.value if hasattr(bot.status, "value") else bot.status
        if open_start and status == BotStatus.RUNNING.value:
            band_end = end or datetime.now(timezone.utc)
            if _band_overlaps(open_start, band_end, start, end):
                runtime_bands.append(_runtime_band(bot, open_start, band_end, active=True))

    return {
        "status": "success",
        "data": {
            "signal_markers": signal_markers,
            "trade_markers": trade_markers,
            "protective_order_markers": protective_order_markers,
            "runtime_bands": runtime_bands,
        },
    }


def _band_overlaps(band_start: datetime, band_end: datetime, start: Optional[datetime], end: Optional[datetime]) -> bool:
    band_start = _as_utc(band_start)
    band_end = _as_utc(band_end)
    start = _as_utc(start) if start else None
    end = _as_utc(end) if end else None
    if start and band_end < start:
        return False
    if end and band_start > end:
        return False
    return True


def _runtime_band(bot: BotInstance, start: datetime, end: datetime, active: bool = False) -> dict:
    bot_id = str(bot.id)
    return {
        "bot_id": bot_id,
        "bot_name": bot.name,
        "bot_color": bot_display_color(bot) or bot_color(bot_id),
        "start": utc_iso(start),
        "end": utc_iso(end),
        "status": "RUNNING" if active else "STOPPED",
    }
