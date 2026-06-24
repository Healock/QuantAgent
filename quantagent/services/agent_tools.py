from __future__ import annotations

import json
import os
import secrets
import textwrap
import time
import uuid
import asyncio
import inspect
import math
import re
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import docker
from requests.exceptions import ReadTimeout

from quantagent.models.agent_run import AgentRun, AgentToolCall
from quantagent.models.bot_event_log import BotEventLog
from quantagent.models.bot_instance import BotInstance
from quantagent.models.market_candle import MarketCandle
from quantagent.models.market_data_source import MarketDataSource
from quantagent.models.news import NewsEvent
from quantagent.services.data_sources import resolve_bot_data_source, resolve_data_source, source_exchange
from quantagent.services.market_data import ensure_mock_candles, fetch_public_candles, normalize_symbol
from quantagent.services.mock_market import MOCK_PROVIDER
from quantagent.services.display_time import format_display_time, get_display_timezone
from quantagent.services.news_context import news_context_for_bot, serialize_news_event
from quantagent.services.openclaw_workspace import append_workspace_dream, append_workspace_memory
from quantagent.services.paper_account import ensure_paper_account, serialize_paper_account


AGENT_SDK_PACKAGE_DIR = ("quantagent", "agent")
AGENT_LEGACY_SDK_FILENAME = "quantagent_agent.py"
AGENT_RUN_FILENAME = "run_agent_code.py"


class AgentToolError(ValueError):
    pass


@dataclass
class AgentToolRunContext:
    run_id: str
    token: str
    bot_id: str | None = None
    permissions: set[str] = field(default_factory=set)
    created_at: float = field(default_factory=time.time)
    expires_at: float = field(default_factory=lambda: time.time() + 300)
    max_calls: int = 20
    calls: int = 0
    tool_calls: list[dict[str, Any]] = field(default_factory=list)

    def assert_can_call(self, tool_name: str) -> None:
        if time.time() > self.expires_at:
            raise AgentToolError("Agent tool token expired.")
        if tool_name not in self.permissions:
            raise AgentToolError(f"Tool is not allowed for this run: {tool_name}")
        if self.calls >= self.max_calls:
            raise AgentToolError("Agent tool call limit exceeded.")
        self.calls += 1


_RUN_CONTEXTS: dict[str, AgentToolRunContext] = {}
_TOOL_REGISTRY: dict[str, Callable[..., Any]] = {}
_TOOL_METADATA: dict[str, dict[str, Any]] = {}
_CURRENT_RUN_CONTEXT: ContextVar[AgentToolRunContext | None] = ContextVar("agent_tool_run_context", default=None)


def agent_tool(
    name: str,
    *,
    layer: str = "fact",
    capability: str = "",
    preferred_when: str = "",
    avoid_when: str = "",
    intent_examples: list[str] | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        _TOOL_REGISTRY[name] = func
        _TOOL_METADATA[name] = {
            "layer": layer,
            "capability": capability or name,
            "preferred_when": preferred_when or "Use when this tool directly matches the user's request.",
            "avoid_when": avoid_when or "Avoid when a more specific tool already answers the request.",
            "intent_examples": intent_examples or [],
        }
        setattr(func, "_agent_tool_name", name)
        return func

    return decorator


def build_agent_tool_manifest() -> dict[str, Any]:
    tools = []
    for name, func in sorted(_TOOL_REGISTRY.items()):
        signature = str(inspect.signature(func))
        parameters = []
        for param in inspect.signature(func).parameters.values():
            parameters.append(
                {
                    "name": param.name,
                    "default": None if param.default is inspect.Parameter.empty else param.default,
                    "annotation": "" if param.annotation is inspect.Parameter.empty else _annotation_to_text(param.annotation),
                    "required": param.default is inspect.Parameter.empty,
                }
            )
        metadata = _TOOL_METADATA.get(name, {})
        tools.append(
            {
                "name": name,
                "signature": f"{name.split('.')[-1]}{signature}",
                "docstring": inspect.getdoc(func) or "",
                "parameters": parameters,
                "layer": metadata.get("layer", "fact"),
                "capability": metadata.get("capability", name),
                "preferred_when": metadata.get("preferred_when", "Use when this tool directly matches the user's request."),
                "avoid_when": metadata.get("avoid_when", "Avoid when a more specific tool already answers the request."),
                "intent_examples": metadata.get("intent_examples", []),
            }
        )
    tools.append(
        {
            "name": "market.get_candles_frame",
            "signature": "get_candles_frame(symbol: str = 'ETH_USDT', timeframe: str = '1h', lookback=None, start_at=None, end_at=None, limit=None, data_source_id=None, force_refresh: bool = True)",
            "docstring": (
                "Return OHLCV candles as a pandas DataFrame. Use this when you need raw market data "
                "for custom calculations. If data_source_id is omitted, QuantAgent uses the current Bot/default data source. "
                "Prefer lookback=\"7d\" for natural windows such as \"this week\"."
            ),
            "layer": "fact",
            "capability": "raw candle DataFrame for custom pandas calculations",
            "preferred_when": "Use after analysis tools when the user needs a custom calculation not covered by high-level tools.",
            "avoid_when": "Prefer analysis tools first for ordinary trend, volatility, volume, or indicator questions.",
            "intent_examples": [
                "find all MACD divergence cases with custom logic",
                "run a bespoke pandas calculation over raw candles",
            ],
            "parameters": [
                {"name": "symbol", "default": "ETH_USDT", "annotation": "str", "required": False},
                {"name": "timeframe", "default": "1h", "annotation": "str", "required": False},
                {"name": "lookback", "default": None, "annotation": "str | None", "required": False},
                {"name": "start_at", "default": None, "annotation": "str | None", "required": False},
                {"name": "end_at", "default": None, "annotation": "str | None", "required": False},
                {"name": "limit", "default": None, "annotation": "int | None", "required": False},
                {"name": "data_source_id", "default": None, "annotation": "str | None", "required": False},
                {"name": "force_refresh", "default": True, "annotation": "bool", "required": False},
            ],
        }
    )
    tools = sorted(tools, key=lambda item: item["name"])
    return {
        "import": "from quantagent.agent import market, news, portfolio, report",
        "tool_layers": {
            "analysis": "Compressed calculations that usually answer market questions directly.",
            "fact": "Raw facts or snapshots for custom research and verification.",
            "validation": "Strategy validation and backtest checks.",
            "report": "Helpers for returning structured metrics, tables, and conclusions.",
        },
        "tool_selection": [
            "Infer the user's analysis intent first, then choose the most semantically specific tool.",
            "Prefer analysis tools for common market questions; use raw data tools when the user asks for custom calculations or when no analysis tool fits.",
            "For trend,走势,趋势,this week,YTD,今年以来, use market.analyze_trend.",
            "For 波动,振幅,最大单根涨跌幅, use market.volatility_stats.",
            "For 放量,成交量异动,liquidity spike, use market.volume_spikes.",
            "For EMA,MACD,RSI,Bollinger, use market.indicator_snapshot.",
            "If a first tool result is insufficient, use suggested_next_tools or choose another tool deliberately.",
        ],
        "predefined_methods": "These tools are predefined methods available in Agent code via `from quantagent.agent import market, data, news, portfolio, report`.",
        "tools": tools,
        "safety": [
            "Tools provide research data and calculations only.",
            "Do not request orders, secret access, Docker, database, or filesystem operations.",
            "Use Bot defaults unless the user explicitly asks for another allowed symbol/timeframe/window.",
        ],
    }


def create_agent_tool_context(bot_id: str | None = None, permissions: set[str] | None = None) -> AgentToolRunContext:
    run_id = str(uuid.uuid4())
    context = AgentToolRunContext(
        run_id=run_id,
        token=secrets.token_urlsafe(32),
        bot_id=bot_id,
        permissions=permissions or set(_TOOL_REGISTRY),
    )
    _RUN_CONTEXTS[run_id] = context
    return context


def get_agent_tool_context(run_id: str, token: str) -> AgentToolRunContext:
    context = _RUN_CONTEXTS.get(run_id)
    if not context or not secrets.compare_digest(context.token, token):
        raise AgentToolError("Invalid agent tool token.")
    if time.time() > context.expires_at:
        _RUN_CONTEXTS.pop(run_id, None)
        raise AgentToolError("Agent tool token expired.")
    return context


async def execute_agent_tool(run_id: str, token: str, tool_name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    context = get_agent_tool_context(run_id, token)
    context.assert_can_call(tool_name)
    args = arguments or {}
    started = time.perf_counter()
    tool = _TOOL_REGISTRY.get(tool_name)
    if not tool:
        raise AgentToolError(f"Unknown agent tool: {tool_name}")
    token_var = _CURRENT_RUN_CONTEXT.set(context)
    try:
        result = await tool(**args)
    except TypeError as exc:
        allowed = ", ".join(inspect.signature(tool).parameters)
        raise AgentToolError(f"{tool_name} received invalid arguments: {exc}. Allowed parameters: {allowed}") from exc
    finally:
        _CURRENT_RUN_CONTEXT.reset(token_var)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    context.tool_calls.append(
        {
            "tool_name": tool_name,
            "arguments": _sanitize_arguments(args),
            "elapsed_ms": elapsed_ms,
            "summary": summarize_tool_result(tool_name, result),
        }
    )
    return result


def tool_call_summaries(run_id: str) -> list[dict[str, Any]]:
    context = _RUN_CONTEXTS.get(run_id)
    return list(context.tool_calls) if context else []


@agent_tool(
    "memory.append",
    layer="report",
    capability="append controlled stable memory",
    preferred_when="Use only for stable user preferences, confirmed facts, conversation summaries, or reviewed reflection conclusions.",
    avoid_when="Avoid for temporary market guesses, secrets, order ids, raw credentials, or unconfirmed price conclusions.",
    intent_examples=[
        "remember that the user prefers answers with evidence first",
        "store a confirmed stable preference from the conversation",
    ],
)
async def agent_memory_append(
    category: str = "general",
    text: str = "",
    source: str = "agent_code",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Append a stable controlled memory entry to MEMORY.md.

    Use for stable preferences, confirmed facts, and reviewed summaries. Do not
    store secrets, raw order data, temporary market guesses, or unconfirmed
    trading conclusions. Sensitive metadata keys are stripped by QuantAgent.
    """
    context = _CURRENT_RUN_CONTEXT.get()
    if not context or not context.bot_id:
        raise AgentToolError("memory.append requires a Bot-scoped Agent tool context.")
    return append_workspace_memory(
        context.bot_id,
        category=category,
        text=text,
        source=source,
        metadata=metadata,
    )


@agent_tool(
    "dreams.append",
    layer="report",
    capability="append controlled reflection",
    preferred_when="Use for after-action reflection, candidate memory, or post-session lessons that need later review.",
    avoid_when="Avoid for real-time decision evidence, direct risk changes, orders, or secrets.",
    intent_examples=[
        "write a post-analysis reflection candidate",
        "record a lesson for later review after a failed analysis",
    ],
)
async def agent_dreams_append(
    title: str = "Reflection",
    text: str = "",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Append a reflection entry to DREAMS.md.

    DREAMS is for reflection and candidate memory. It is not authoritative
    real-time trading evidence and must not modify risk or execution behavior.
    """
    context = _CURRENT_RUN_CONTEXT.get()
    if not context or not context.bot_id:
        raise AgentToolError("dreams.append requires a Bot-scoped Agent tool context.")
    return append_workspace_dream(context.bot_id, title=title, text=text, metadata=metadata)


@agent_tool(
    "market.get_candles",
    layer="fact",
    capability="raw OHLCV candle rows",
    preferred_when="Use after analysis tools when the user needs raw candles or a custom calculation.",
    avoid_when="Prefer analysis tools first for trend, volatility, volume, or indicator questions.",
    intent_examples=[
        "load raw candles for a custom pandas study",
        "inspect exact OHLCV rows for a narrow time range",
    ],
)
async def agent_market_get_candles(
    symbol: str = "ETH_USDT",
    timeframe: str = "1h",
    lookback: str | None = None,
    start_at: str | None = None,
    end_at: str | None = None,
    limit: int | None = None,
    data_source_id: str | None = None,
    force_refresh: bool = True,
) -> dict[str, Any]:
    """Return OHLCV candles as structured data.

    Use this for factual market data. If data_source_id is omitted, QuantAgent
    uses the current Bot/default data source. Prefer lookback="7d" for natural
    windows such as "this week"; use start_at/end_at for exact UTC ranges.
    """
    safe_limit = _resolve_candle_limit(limit, lookback, timeframe, default=120, maximum=5000)
    normalized_symbol = normalize_symbol(symbol)
    source = await _resolve_context_data_source(data_source_id)
    exchange = source_exchange(source) if source else None
    provider = (source.provider.value if source and hasattr(source.provider, "value") else str(source.provider)) if source else "ccxt"
    if source and provider == MOCK_PROVIDER:
        await ensure_mock_candles(
            normalized_symbol,
            timeframe,
            safe_limit,
            scenario=source.mock_scenario,
            seed=source.seed,
        )
    elif force_refresh or not await _has_fresh_stored_candles(normalized_symbol, timeframe, exchange, safe_limit):
        await fetch_public_candles(normalized_symbol, timeframe, safe_limit, exchange_id=exchange)

    query = MarketCandle.filter(symbol=normalized_symbol, timeframe=timeframe)
    if exchange:
        query = query.filter(exchange=exchange)
    start_dt = _parse_iso_datetime(start_at)
    end_dt = _parse_iso_datetime(end_at)
    if start_dt:
        query = query.filter(timestamp__gte=start_dt)
    if end_dt:
        query = query.filter(timestamp__lte=end_dt)
    rows = list(reversed(await query.order_by("-timestamp").limit(safe_limit)))
    return {
        "data_source": {
            "id": str(source.id) if source else None,
            "name": source.name if source else None,
            "provider": provider,
            "exchange": exchange,
            "mock_scenario": source.mock_scenario if source else None,
        },
        "symbol": normalized_symbol,
        "timeframe": timeframe,
        "lookback": lookback,
        "count": len(rows),
        "start": _iso(rows[0].timestamp) if rows else None,
        "end": _iso(rows[-1].timestamp) if rows else None,
        "candles": [
            {
                "time": _iso(row.timestamp),
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close),
                "volume": float(row.volume),
            }
            for row in rows
        ],
    }


@agent_tool(
    "market.snapshot",
    layer="fact",
    capability="compact market snapshot",
    preferred_when="Use for quick current status, latest close, and short-window context.",
    avoid_when="Avoid using this alone for broad trend or year-to-date analysis.",
    intent_examples=["current BTC price snapshot", "quick latest ETH 1h context"],
)
async def agent_market_snapshot(
    symbol: str = "ETH_USDT",
    timeframe: str = "1h",
    lookback: str | None = None,
    limit: int | None = 120,
    data_source_id: str | None = None,
) -> dict[str, Any]:
    """Return a compact market snapshot without raw candle arrays."""
    candles = await agent_market_get_candles(symbol=symbol, timeframe=timeframe, lookback=lookback, limit=limit, data_source_id=data_source_id)
    rows = candles["candles"]
    latest = rows[-1] if rows else {}
    first = rows[0] if rows else {}
    change_pct = None
    if first and latest and first.get("close"):
        change_pct = round(((latest["close"] - first["close"]) / first["close"]) * 100, 6)
    return {
        **{key: value for key, value in candles.items() if key != "candles"},
        "latest": latest,
        "close_change_pct": change_pct,
        "window_high": max((row["high"] for row in rows), default=None),
        "window_low": min((row["low"] for row in rows), default=None),
    }


@agent_tool(
    "market.list_data_sources",
    layer="fact",
    capability="available market data sources",
    preferred_when="Use when the user asks what data sources are available or when choosing a source.",
    intent_examples=["which exchanges can I analyze", "list available data sources"],
)
async def agent_market_list_data_sources() -> dict[str, Any]:
    """List enabled market data sources that Agent code may reference by id."""
    rows = await MarketDataSource.filter(enabled=True).order_by("-is_default", "provider", "exchange", "name")
    return {
        "data_sources": [
            {
                "id": str(row.id),
                "name": row.name,
                "provider": row.provider.value if hasattr(row.provider, "value") else str(row.provider),
                "exchange": row.exchange,
                "mock_scenario": row.mock_scenario,
                "is_default": row.is_default,
            }
            for row in rows
        ]
    }


@agent_tool(
    "market.list_symbols",
    layer="fact",
    capability="stored symbols and timeframes",
    preferred_when="Use when the user asks what symbols/timeframes are available.",
    intent_examples=["what symbols can this bot query", "list stored markets"],
)
async def agent_market_list_symbols(data_source_id: str | None = None) -> dict[str, Any]:
    """List symbols and timeframes currently stored for a data source."""
    source = await _resolve_context_data_source(data_source_id)
    exchange = source_exchange(source) if source else None
    query = MarketCandle.all()
    if exchange:
        query = query.filter(exchange=exchange)
    rows = await query.distinct().values("symbol", "timeframe")
    return {
        "data_source": {
            "id": str(source.id) if source else None,
            "name": source.name if source else None,
        },
        "symbols": sorted({str(row["symbol"]) for row in rows if row.get("symbol")}),
        "markets": sorted(
            [{"symbol": row.get("symbol"), "timeframe": row.get("timeframe")} for row in rows],
            key=lambda item: (str(item.get("symbol")), str(item.get("timeframe"))),
        ),
    }


@agent_tool(
    "market.analyze_trend",
    layer="analysis",
    capability="trend, direction, high/low range, average amplitude, and volume evidence",
    preferred_when="Use before raw candle access for走势,趋势,this week,YTD,今年以来,year-to-date,long-term trend questions.",
    avoid_when="Avoid for single-candle statistics, indicator-only snapshots, or fully custom research.",
    intent_examples=[
        "analyze BTC this week",
        "SOL year-to-date market trend",
        "总结一下 ETH 日线长线趋势",
    ],
)
async def agent_market_analyze_trend(
    symbol: str = "ETH_USDT",
    lookback: str = "7d",
    timeframe: str = "4h",
    start_at: str | None = None,
    end_at: str | None = None,
    limit: int | None = None,
    data_source_id: str | None = None,
    force_refresh: bool = True,
) -> dict[str, Any]:
    """Analyze trend over a market window and return compressed metrics.

    Use this for questions like "analyze BTC this week" or "SOL year to date".
    Pass lookback="ytd" for year-to-date, or start_at/end_at for exact UTC
    ranges. It calculates close change, high/low range, average candle
    amplitude, volume spike, and a short evidence summary without returning raw
    candles.
    """
    if str(lookback or "").strip().lower() == "ytd" and not start_at:
        end_dt = _parse_iso_datetime(end_at) or datetime.now(timezone.utc)
        start_at = datetime(end_dt.year, 1, 1, tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
    candles = await agent_market_get_candles(
        symbol=symbol,
        timeframe=timeframe,
        lookback=lookback,
        start_at=start_at,
        end_at=end_at,
        limit=limit,
        data_source_id=data_source_id,
        force_refresh=force_refresh,
    )
    rows = candles.get("candles") or []
    if len(rows) < 2:
        raise AgentToolError(f"market.analyze_trend needs at least 2 candles, got {len(rows)}.")
    first, latest = rows[0], rows[-1]
    change_pct = _pct(latest["close"], first["close"])
    high_row = max(rows, key=lambda row: row["high"])
    low_row = min(rows, key=lambda row: row["low"])
    amplitudes = [_range_pct(row["high"], row["low"], row["open"]) for row in rows if row.get("open")]
    volume_row = max(rows, key=lambda row: row["volume"])
    direction = "up" if change_pct > 0 else "down" if change_pct < 0 else "flat"
    return {
        **{key: value for key, value in candles.items() if key != "candles"},
        "change_pct": round(change_pct, 6),
        "direction": direction,
        "window_high": high_row["high"],
        "window_high_time": high_row["time"],
        "window_low": low_row["low"],
        "window_low_time": low_row["time"],
        "average_amplitude_pct": round(sum(amplitudes) / len(amplitudes), 6) if amplitudes else None,
        "highest_volume_candle": volume_row,
        "summary": f"{normalize_symbol(symbol)} {lookback or str(len(rows)) + ' candles'} {timeframe} trend is {direction}; close change {round(change_pct, 4)}%.",
    }


@agent_tool(
    "market.volatility_stats",
    layer="analysis",
    capability="volatility statistics, largest single-candle gain/loss, average amplitude, highest-volume candle",
    preferred_when="Use for 波动,振幅,最大单根涨跌幅,violent move,or recent N-candle statistics.",
    avoid_when="Avoid for broad directional trend unless paired with market.analyze_trend.",
    intent_examples=[
        "统计最近200根1h K线最大单根涨跌幅",
        "largest single-candle move this week",
        "average candle amplitude",
    ],
)
async def agent_market_volatility_stats(
    symbol: str = "ETH_USDT",
    lookback: str | None = None,
    timeframe: str = "1h",
    limit: int | None = 200,
    data_source_id: str | None = None,
    force_refresh: bool = True,
) -> dict[str, Any]:
    """Calculate candle volatility statistics.

    Use this for requests like "analyze the recent 200 1h candles". It returns
    max single-candle gain/loss, average amplitude, and the highest-volume
    candle as structured metrics.
    """
    candles = await agent_market_get_candles(
        symbol=symbol,
        timeframe=timeframe,
        lookback=lookback,
        limit=limit,
        data_source_id=data_source_id,
        force_refresh=force_refresh,
    )
    rows = candles.get("candles") or []
    if not rows:
        raise AgentToolError("market.volatility_stats received no candles.")
    changes = [
        {
            "time": row["time"],
            "change_pct": _pct(row["close"], row["open"]),
            "amplitude_pct": _range_pct(row["high"], row["low"], row["open"]),
            "volume": row["volume"],
            "open": row["open"],
            "close": row["close"],
            "high": row["high"],
            "low": row["low"],
        }
        for row in rows
        if row.get("open")
    ]
    max_gain = max(changes, key=lambda row: row["change_pct"]) if changes else None
    max_loss = min(changes, key=lambda row: row["change_pct"]) if changes else None
    max_volume = max(changes, key=lambda row: row["volume"]) if changes else None
    avg_amplitude = sum(row["amplitude_pct"] for row in changes) / len(changes) if changes else None
    return {
        **{key: value for key, value in candles.items() if key != "candles"},
        "max_gain_candle": max_gain,
        "max_loss_candle": max_loss,
        "average_amplitude_pct": round(avg_amplitude, 6) if avg_amplitude is not None else None,
        "highest_volume_candle": max_volume,
    }


@agent_tool(
    "market.volume_spikes",
    layer="analysis",
    capability="unusual volume candles and volume spike detection",
    preferred_when="Use for 放量,成交量异动,volume spike,liquidity event questions.",
    avoid_when="Avoid for price-only trend questions.",
    intent_examples=["find volume spikes this week", "昨天晚上是不是放量了"],
)
async def agent_market_volume_spikes(
    symbol: str = "ETH_USDT",
    lookback: str = "7d",
    timeframe: str = "1h",
    threshold_multiplier: float = 2.0,
    data_source_id: str | None = None,
) -> dict[str, Any]:
    """Find candles whose volume is unusually high versus the window average."""
    candles = await agent_market_get_candles(symbol=symbol, timeframe=timeframe, lookback=lookback, data_source_id=data_source_id)
    rows = candles.get("candles") or []
    avg_volume = sum(row["volume"] for row in rows) / len(rows) if rows else 0
    spikes = [
        {**row, "volume_multiple": round(row["volume"] / avg_volume, 4) if avg_volume else None}
        for row in rows
        if avg_volume and row["volume"] >= avg_volume * float(threshold_multiplier)
    ]
    return {
        **{key: value for key, value in candles.items() if key != "candles"},
        "average_volume": round(avg_volume, 6) if avg_volume else None,
        "threshold_multiplier": threshold_multiplier,
        "spike_count": len(spikes),
        "spikes": spikes[:20],
    }


@agent_tool(
    "market.indicator_snapshot",
    layer="analysis",
    capability="latest EMA, RSI, MACD, and Bollinger indicator values",
    preferred_when="Use for indicator-specific questions about EMA,MACD,RSI,Bollinger bands.",
    avoid_when="Avoid when the user asks for a custom backtest or raw candle pattern search.",
    intent_examples=["MACD 现在是什么状态", "RSI 是否超卖", "布林带位置如何"],
)
async def agent_market_indicator_snapshot(
    symbol: str = "ETH_USDT",
    lookback: str = "30d",
    timeframe: str = "1h",
    indicators: list[str] | None = None,
    data_source_id: str | None = None,
) -> dict[str, Any]:
    """Return latest indicator values for EMA, RSI, MACD, and Bollinger bands."""
    candles = await agent_market_get_candles(symbol=symbol, timeframe=timeframe, lookback=lookback, data_source_id=data_source_id)
    rows = candles.get("candles") or []
    closes = [float(row["close"]) for row in rows]
    selected = {str(item).lower() for item in (indicators or ["ema", "rsi", "macd"])}
    values: dict[str, Any] = {}
    if "ema" in selected:
        values["ema_12"] = _ema(closes, 12)
        values["ema_26"] = _ema(closes, 26)
    if "rsi" in selected:
        values["rsi_14"] = _rsi(closes, 14)
    if "macd" in selected:
        macd_line = _ema_series(closes, 12)
        slow = _ema_series(closes, 26)
        diff = [a - b for a, b in zip(macd_line[-len(slow) :], slow)] if slow else []
        signal = _ema(diff, 9) if diff else None
        values["macd"] = round(diff[-1], 6) if diff else None
        values["macd_signal"] = signal
        values["macd_histogram"] = round(diff[-1] - signal, 6) if diff and signal is not None else None
    if "bbands" in selected or "bollinger" in selected:
        window = closes[-20:]
        if len(window) >= 2:
            mean = sum(window) / len(window)
            variance = sum((price - mean) ** 2 for price in window) / len(window)
            std = math.sqrt(variance)
            values["bbands"] = {"middle": round(mean, 6), "upper": round(mean + 2 * std, 6), "lower": round(mean - 2 * std, 6)}
    return {
        **{key: value for key, value in candles.items() if key != "candles"},
        "indicators": values,
    }


@agent_tool(
    "news.get_recent",
    layer="fact",
    capability="recent news events from the selected news profile",
    preferred_when="Use when the user asks why a move happened or requests news/risk context.",
    intent_examples=["有什么新闻导致波动", "recent BTC news"],
)
async def agent_news_get_recent(symbol: str | None = None, lookback: str = "7d", profile_id: str | None = None) -> dict[str, Any]:
    """Return recent news events from the Bot/default news profile."""
    bot = await _bot_for_current_context()
    if bot:
        context = await news_context_for_bot(bot, symbol=symbol, limit=20)
        events = context.get("events") or []
    else:
        query = NewsEvent.all()
        if symbol:
            query = query.filter(symbol=normalize_symbol(symbol))
        if profile_id:
            query = query.filter(profile_id=profile_id)
        since = datetime.now(timezone.utc).replace(tzinfo=None) - _lookback_delta(lookback)
        rows = await query.filter(published_at__gte=since).order_by("-published_at").limit(20)
        events = [serialize_news_event(row) for row in rows]
        context = {"profile": None, "status": "available" if rows else "no_news_available"}
    return {"lookback": lookback, "profile": context.get("profile"), "count": len(events), "events": events}


@agent_tool(
    "portfolio.get_state",
    layer="fact",
    capability="paper account cash, PnL, and portfolio state",
    preferred_when="Use when the user asks about account, position, PnL, or available paper cash.",
    avoid_when="Does not execute orders and should not be used as an execution tool.",
    intent_examples=["当前模拟账户怎么样", "paper account PnL"],
)
async def agent_portfolio_get_state() -> dict[str, Any]:
    """Return the current Bot paper portfolio state. Does not execute orders."""
    bot = await _bot_for_current_context()
    if not bot:
        return {"status": "no_bot_context", "account": None}
    account = await ensure_paper_account(bot)
    return {"status": "available", "account": serialize_paper_account(account)}


def summarize_tool_result(tool_name: str, result: dict[str, Any]) -> dict[str, Any]:
    if tool_name in {"market.get_candles", "market.get_candles_frame"}:
        candles = result.get("candles") or []
        latest = candles[-1] if candles else {}
        suggested_next_tools = [
            {
                "tool": "market.analyze_trend",
                "reason": "Use this if the user wants trend, direction, YTD, weekly, or long-window interpretation.",
            },
            {
                "tool": "market.volatility_stats",
                "reason": "Use this if the user wants volatility, amplitude, largest single-candle move, or highest-volume candle statistics.",
            },
            {
                "tool": "market.indicator_snapshot",
                "reason": "Use this if the user wants EMA, MACD, RSI, or Bollinger indicator values.",
            },
        ]
        return {
            "symbol": result.get("symbol"),
            "timeframe": result.get("timeframe"),
            "count": result.get("count"),
            "start": result.get("start"),
            "end": result.get("end"),
            "start_utc": result.get("start"),
            "end_utc": result.get("end"),
            "start_local": _local_time(result.get("start")),
            "end_local": _local_time(result.get("end")),
            "timezone": get_display_timezone(),
            "latest_close": latest.get("close"),
            "suggested_next_tools": suggested_next_tools,
        }
    if tool_name == "market.snapshot":
        return {
            "symbol": result.get("symbol"),
            "timeframe": result.get("timeframe"),
            "count": result.get("count"),
            "end_utc": result.get("end"),
            "end_local": _local_time(result.get("end")),
            "timezone": get_display_timezone(),
            "latest_close": (result.get("latest") or {}).get("close"),
            "close_change_pct": result.get("close_change_pct"),
            "window_high": result.get("window_high"),
            "window_low": result.get("window_low"),
        }
    if tool_name in {"market.analyze_trend", "market.volatility_stats", "market.volume_spikes", "market.indicator_snapshot"}:
        payload = {
            "symbol": result.get("symbol"),
            "timeframe": result.get("timeframe"),
            "lookback": result.get("lookback"),
            "count": result.get("count"),
            "start_utc": result.get("start"),
            "end_utc": result.get("end"),
            "start_local": _local_time(result.get("start")),
            "end_local": _local_time(result.get("end")),
            "timezone": get_display_timezone(),
            "data_source": result.get("data_source"),
        }
        for key in (
            "change_pct",
            "direction",
            "window_high",
            "window_low",
            "average_amplitude_pct",
            "highest_volume_candle",
            "max_gain_candle",
            "max_loss_candle",
            "spike_count",
            "indicators",
            "summary",
        ):
            if key in result:
                payload[key] = result.get(key)
        payload["evidence_sections"] = _market_evidence_sections(tool_name, payload)
        return payload
    if tool_name == "news.get_recent":
        return {
            "count": result.get("count"),
            "lookback": result.get("lookback"),
            "profile": result.get("profile"),
            "latest": (result.get("events") or [{}])[0],
        }
    if tool_name == "portfolio.get_state":
        account = result.get("account") or {}
        return {
            "status": result.get("status"),
            "currency": account.get("currency"),
            "current_cash": account.get("current_cash"),
            "realized_pnl": account.get("realized_pnl"),
        }
    if tool_name == "analysis.report":
        tables = result.get("tables") if isinstance(result.get("tables"), dict) else {}
        return {
            "metrics": result.get("metrics") if isinstance(result.get("metrics"), dict) else {},
            "table_names": sorted(str(name) for name in tables.keys()),
            "table_rows": {
                str(name): len(rows) if isinstance(rows, list) else 1
                for name, rows in tables.items()
            },
            "observations": result.get("observations") if isinstance(result.get("observations"), list) else [],
            "conclusion": result.get("conclusion"),
        }
    return {"keys": sorted(result.keys())}


def _market_evidence_sections(tool_name: str, payload: dict[str, Any]) -> dict[str, list[str]]:
    symbol = payload.get("symbol") or "market"
    timeframe = payload.get("timeframe") or "unknown timeframe"
    lookback = payload.get("lookback") or f"{payload.get('count') or 'unknown'} candles"
    source = payload.get("data_source") or {}
    source_label = source.get("name") or source.get("exchange") or source.get("provider") or "configured data source"
    facts = [
        f"{symbol} {lookback} {timeframe} data came from {source_label}; window {payload.get('start_utc')} to {payload.get('end_utc')}; candles={payload.get('count')}."
    ]
    hints: list[str] = []
    missing = [
        "Model interpretation should be separated from tool facts.",
        "For stronger trading conclusions, check current shorter-timeframe price, recent volume continuation, news, liquidity, and risk constraints.",
    ]

    if tool_name == "market.analyze_trend":
        if payload.get("change_pct") is not None:
            facts.append(f"Close change over the window was {payload.get('change_pct')}%.")
        if payload.get("direction"):
            facts.append(f"Computed direction was {payload.get('direction')}.")
        if payload.get("window_high") is not None and payload.get("window_low") is not None:
            facts.append(f"Window high was {payload.get('window_high')} and window low was {payload.get('window_low')}.")
            hints.append("High/low levels can be treated as candidate resistance/support zones, not confirmed support/resistance by themselves.")
        if payload.get("average_amplitude_pct") is not None:
            facts.append(f"Average candle amplitude was {payload.get('average_amplitude_pct')}%.")
        hints.append("Directional labels describe the analyzed window; they do not guarantee future continuation.")
    elif tool_name == "market.volatility_stats":
        if payload.get("average_amplitude_pct") is not None:
            facts.append(f"Average amplitude was {payload.get('average_amplitude_pct')}%.")
        gain = payload.get("max_gain_candle") or {}
        loss = payload.get("max_loss_candle") or {}
        high_volume = payload.get("highest_volume_candle") or {}
        if gain:
            facts.append(f"Max gain candle was {gain.get('time')} with change {gain.get('change_pct')}%.")
        if loss:
            facts.append(f"Max loss candle was {loss.get('time')} with change {loss.get('change_pct')}%.")
        if high_volume:
            facts.append(f"Highest-volume candle was {high_volume.get('time')} with volume {high_volume.get('volume')}.")
        hints.append("A sharp rebound after a high-volatility low can suggest candidate support, but support still needs retest/confirmation.")
        missing.append("News, funding, open interest, and order-book/liquidity context are needed before assigning a cause to volatility.")
    elif tool_name == "market.volume_spikes":
        facts.append(f"Detected spike count was {payload.get('spike_count')}.")
        hints.append("Volume spikes identify abnormal participation; price direction and follow-through decide whether they are accumulation or distribution.")
    elif tool_name == "market.indicator_snapshot":
        facts.append(f"Indicator snapshot returned: {payload.get('indicators')}.")
        hints.append("Indicators summarize current technical state; use price structure and risk rules before forming a trading plan.")

    return {
        "tool_facts": [item for item in facts if item],
        "inference_hints": hints,
        "missing_evidence": missing,
    }


def build_agent_sdk_code(engine_url: str, run_id: str, token: str) -> str:
    manifest = json.dumps(build_agent_tool_manifest(), ensure_ascii=False, indent=2)
    return textwrap.dedent(
        f"""
        import atexit
        import json
        import urllib.request

        _ENGINE_URL = {engine_url.rstrip('/')!r}
        _RUN_ID = {run_id!r}
        _TOKEN = {token!r}
        TOOL_MANIFEST = {manifest!r}

        def _call_tool(tool_name, arguments=None):
            payload = json.dumps({{"run_id": _RUN_ID, "tool_name": tool_name, "arguments": arguments or {{}}}}).encode("utf-8")
            req = urllib.request.Request(
                _ENGINE_URL + "/api/agent-tools/rpc",
                data=payload,
                headers={{"Content-Type": "application/json", "X-Agent-Tool-Token": _TOKEN}},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as response:
                body = json.loads(response.read().decode("utf-8"))
            if body.get("status") != "success":
                raise RuntimeError(body.get("detail") or body.get("error") or "Agent tool failed")
            return body["data"]

        class _CandleResult(list):
            def __init__(self, result):
                super().__init__((result or {{}}).get("candles") or [])
                self.result = result or {{}}

            def get(self, key, default=None):
                return self.result.get(key, default)

            def __getitem__(self, key):
                if isinstance(key, str):
                    if key == "candles":
                        return list(self)
                    return self.result[key]
                return super().__getitem__(key)

            def keys(self):
                return self.result.keys()

            def items(self):
                return self.result.items()

            def values(self):
                return self.result.values()

            def to_dict(self):
                return dict(self.result)

        class _Market:
            def list_data_sources(self):
                \"\"\"List enabled market data sources that Agent code may reference by id.\"\"\"
                return _call_tool("market.list_data_sources", {{}})

            def list_symbols(self, data_source_id=None):
                \"\"\"List symbols and timeframes currently stored for a data source.\"\"\"
                return _call_tool("market.list_symbols", {{"data_source_id": data_source_id}})

            def get_candles(self, symbol: str = "ETH_USDT", timeframe: str = "1h", lookback=None, start_at=None, end_at=None, limit=None, data_source_id=None, force_refresh: bool = True):
                \"\"\"Return OHLCV candles as structured data.

                Use this when you need factual market data for custom calculations.
                If data_source_id is omitted, QuantAgent uses the current Bot/default data source.
                Prefer lookback="7d" for natural windows such as "this week".
                Timestamps are returned in UTC, with local timezone metadata in tool summaries.
                \"\"\"
                return _CandleResult(_call_tool("market.get_candles", {{
                    "symbol": symbol,
                    "timeframe": timeframe,
                    "lookback": lookback,
                    "start_at": start_at,
                    "end_at": end_at,
                    "limit": limit,
                    "data_source_id": data_source_id,
                    "force_refresh": force_refresh,
                }}))

            def get_candles_frame(self, symbol: str = "ETH_USDT", timeframe: str = "1h", lookback=None, start_at=None, end_at=None, limit=None, data_source_id=None, force_refresh: bool = True):
                \"\"\"Return OHLCV candles as a pandas DataFrame.

                Use this when you need raw market data for custom calculations.
                Prefer lookback="7d" for natural windows such as "this week".
                \"\"\"
                import pandas as pd
                result = self.get_candles(symbol, timeframe, lookback, start_at, end_at, limit, data_source_id, force_refresh)
                frame = pd.DataFrame(result.get("candles") or [])
                if "time" in frame.columns:
                    frame["time"] = pd.to_datetime(frame["time"], utc=True)
                return frame

            def snapshot(self, symbol: str = "ETH_USDT", timeframe: str = "1h", lookback=None, limit=None, data_source_id=None):
                \"\"\"Return a compact market snapshot without raw candle arrays.\"\"\"
                return _call_tool("market.snapshot", {{
                    "symbol": symbol,
                    "timeframe": timeframe,
                    "lookback": lookback,
                    "limit": limit,
                    "data_source_id": data_source_id,
                }})

            def analyze_trend(self, symbol: str = "ETH_USDT", lookback: str = "7d", timeframe: str = "4h", start_at=None, end_at=None, limit=None, data_source_id=None, force_refresh: bool = True):
                \"\"\"Analyze trend over a market window and return compressed metrics.

                Use this for questions like "analyze BTC this week".
                Use lookback="ytd" for "今年以来" / year-to-date questions.
                For exact ranges, pass UTC start_at/end_at ISO strings.
                You may pass limit=50 when you want a fixed number of candles.
                \"\"\"
                return _call_tool("market.analyze_trend", {{
                    "symbol": symbol,
                    "lookback": lookback,
                    "timeframe": timeframe,
                    "start_at": start_at,
                    "end_at": end_at,
                    "limit": limit,
                    "data_source_id": data_source_id,
                    "force_refresh": force_refresh,
                }})

            def volatility_stats(self, symbol: str = "ETH_USDT", lookback=None, timeframe: str = "1h", limit=None, data_source_id=None, force_refresh: bool = True):
                \"\"\"Calculate candle volatility statistics such as max gain/loss and average amplitude.\"\"\"
                return _call_tool("market.volatility_stats", {{
                    "symbol": symbol,
                    "lookback": lookback,
                    "timeframe": timeframe,
                    "limit": limit,
                    "data_source_id": data_source_id,
                    "force_refresh": force_refresh,
                }})

            def volume_spikes(self, symbol: str = "ETH_USDT", lookback: str = "7d", timeframe: str = "1h", threshold_multiplier: float = 2.0, data_source_id=None):
                \"\"\"Find candles whose volume is unusually high versus the window average.\"\"\"
                return _call_tool("market.volume_spikes", {{
                    "symbol": symbol,
                    "lookback": lookback,
                    "timeframe": timeframe,
                    "threshold_multiplier": threshold_multiplier,
                    "data_source_id": data_source_id,
                }})

            def indicator_snapshot(self, symbol: str = "ETH_USDT", lookback: str = "30d", timeframe: str = "1h", indicators=None, data_source_id=None):
                \"\"\"Return latest indicator values for EMA, RSI, MACD, and Bollinger bands.\"\"\"
                return _call_tool("market.indicator_snapshot", {{
                    "symbol": symbol,
                    "lookback": lookback,
                    "timeframe": timeframe,
                    "indicators": indicators,
                    "data_source_id": data_source_id,
                }})

        class _Data:
            def candles(self, symbol="ETH_USDT", timeframe="1h", lookback=None, limit=5000, data_source_id=None, force_refresh=True, max_rows=20000):
                \"\"\"Return raw candle rows for custom pandas calculations.\"\"\"
                safe_limit = max(1, min(int(limit or 5000), int(max_rows or 20000)))
                result = _call_tool("market.get_candles", {{
                    "symbol": symbol,
                    "timeframe": timeframe,
                    "lookback": lookback,
                    "limit": safe_limit,
                    "data_source_id": data_source_id,
                    "force_refresh": force_refresh,
                }})
                return result.get("candles") or []

        class _News:
            def get_recent(self, symbol=None, lookback: str = "7d", profile_id=None):
                \"\"\"Return recent news events from the Bot/default news profile.\"\"\"
                return _call_tool("news.get_recent", {{"symbol": symbol, "lookback": lookback, "profile_id": profile_id}})

        class _Portfolio:
            def get_state(self):
                \"\"\"Return the current Bot paper portfolio state. Does not execute orders.\"\"\"
                return _call_tool("portfolio.get_state", {{}})

        class _Report:
            def __init__(self):
                self.metrics = {{}}
                self.tables = {{}}
                self.observations = []
                self.conclusion_text = None
                self._printed = False

            def metric(self, name, value):
                self.metrics[str(name)] = value
                return value

            def table(self, name, rows, limit=50):
                if hasattr(rows, "to_dict"):
                    payload = rows.head(int(limit or 50)).to_dict(orient="records")
                else:
                    payload = list(rows or [])[: int(limit or 50)]
                self.tables[str(name)] = payload
                return payload

            def observation(self, text):
                self.observations.append(str(text))
                return text

            def log(self, text):
                return self.observation(text)

            def conclusion(self, text):
                self.conclusion_text = str(text)
                return text

            def remember(self, text, category="general", source="agent_code", metadata=None):
                \"\"\"Append stable memory through QuantAgent's controlled MEMORY.md path.\"\"\"
                return _call_tool("memory.append", {{
                    "category": category,
                    "text": text,
                    "source": source,
                    "metadata": metadata or {{}},
                }})

            def dream(self, title, text, metadata=None):
                \"\"\"Append reflection through QuantAgent's controlled DREAMS.md path.\"\"\"
                return _call_tool("dreams.append", {{
                    "title": title,
                    "text": text,
                    "metadata": metadata or {{}},
                }})

            def build(self):
                return {{
                    "metrics": self.metrics,
                    "tables": self.tables,
                    "observations": self.observations,
                    "conclusion": self.conclusion_text,
                }}

            def print_json(self):
                self._printed = True
                print(json.dumps(self.build(), ensure_ascii=False, default=str))

            def print_json_if_not_empty(self):
                if self._printed:
                    return
                if self.metrics or self.tables or self.observations or self.conclusion_text:
                    self.print_json()

        market = _Market()
        data = _Data()
        news = _News()
        portfolio = _Portfolio()
        report = _Report()
        atexit.register(report.print_json_if_not_empty)
        """
    ).strip()


def write_agent_sdk_files(workdir: Path, engine_url: str, run_id: str, token: str) -> None:
    sdk_code = build_agent_sdk_code(engine_url, run_id, token)
    package_dir = workdir
    for part in AGENT_SDK_PACKAGE_DIR:
        package_dir = package_dir / part
        package_dir.mkdir(exist_ok=True)
        init_file = package_dir / "__init__.py"
        if not init_file.exists():
            init_file.write_text("", encoding="utf-8")
    (package_dir / "__init__.py").write_text(sdk_code + "\n", encoding="utf-8")
    (workdir / AGENT_LEGACY_SDK_FILENAME).write_text(sdk_code + "\n", encoding="utf-8")


def run_agent_code_docker(code: str, context: AgentToolRunContext, engine_url: str | None = None, timeout_seconds: int = 45) -> dict[str, Any]:
    engine = engine_url or os.getenv("QUANTAGENT_ENGINE_DOCKER_URL", "http://quantagent-engine:7800")
    host_root = os.getenv("QUANTAGENT_HOST_ROOT", os.getcwd())
    container_root = Path(os.getenv("QUANTAGENT_CONTAINER_ROOT", os.getcwd()))
    relative_run_dir = Path("data") / "agent_runs" / context.run_id
    container_runs_root = container_root / relative_run_dir
    host_runs_root = Path(host_root) / relative_run_dir
    container_runs_root.mkdir(parents=True, exist_ok=True)
    write_agent_sdk_files(container_runs_root, engine, context.run_id, context.token)
    (container_runs_root / AGENT_RUN_FILENAME).write_text(code, encoding="utf-8")
    image = os.getenv("QUANTAGENT_AGENT_CODE_IMAGE", "quantagent-sandbox:latest")
    client = docker.from_env()
    started = time.perf_counter()
    container = None
    try:
        container = client.containers.run(
            image=image,
            command=["python", AGENT_RUN_FILENAME],
            working_dir="/workspace",
            volumes={str(host_runs_root): {"bind": "/workspace", "mode": "ro"}},
            detach=True,
            network=os.getenv("QUANTAGENT_DOCKER_NETWORK", "quantagent_default"),
            mem_limit="256m",
            cpu_quota=50000,
            user=os.getenv("QUANTAGENT_AGENT_CODE_USER", "claw_sandbox"),
            labels={"quantagent.role": "agent-code-sandbox", "quantagent.run_id": context.run_id},
        )
        try:
            result = container.wait(timeout=timeout_seconds + 5)
        except ReadTimeout:
            return {
                "status": "TIMEOUT",
                "returncode": None,
                "stdout": "",
                "stderr": f"Agent code sandbox timed out after {timeout_seconds}s.",
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                "tool_calls": context.tool_calls,
                "executor": "docker",
            }
        raw_logs = container.logs(stdout=True, stderr=True, timestamps=False, tail=200)
        output = raw_logs.decode("utf-8", errors="replace") if isinstance(raw_logs, bytes) else str(raw_logs)
        return_code = int(result.get("StatusCode", 1))
        return {
            "status": "COMPLETED" if return_code == 0 else "ERROR",
            "returncode": return_code,
            "stdout": _limit_text(output),
            "stderr": "",
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            "tool_calls": context.tool_calls,
            "executor": "docker",
        }
    except Exception as exc:
        return {
            "status": "ERROR",
            "returncode": 1,
            "stdout": "",
            "stderr": str(exc),
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            "tool_calls": context.tool_calls,
            "executor": "docker",
        }
    finally:
        if container is not None:
            try:
                container.remove(force=True)
            except Exception:
                pass


def _sanitize_arguments(args: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(args, ensure_ascii=False, default=str))


def _limit_text(value: str | None, limit: int = 8000) -> str:
    text = value or ""
    return text[-limit:] if len(text) > limit else text


def extract_analysis_report_from_stdout(stdout: str | None) -> dict[str, Any] | None:
    for line in reversed((stdout or "").splitlines()):
        text = line.strip()
        if not (text.startswith("{") and text.endswith("}")):
            continue
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, dict):
            continue
        if any(key in payload for key in ("metrics", "tables", "observations", "conclusion")):
            return {
                "metrics": payload.get("metrics") if isinstance(payload.get("metrics"), dict) else {},
                "tables": payload.get("tables") if isinstance(payload.get("tables"), dict) else {},
                "observations": payload.get("observations") if isinstance(payload.get("observations"), list) else [],
                "conclusion": payload.get("conclusion"),
            }
    return None


def classify_analysis_status(result: dict[str, Any]) -> dict[str, Any]:
    execution_status = str(result.get("status") or "ERROR")
    result["execution_status"] = execution_status
    if execution_status != "COMPLETED":
        result["analysis_status"] = "FAILED"
        result["analysis_error"] = result.get("stderr") or f"Agent code execution status was {execution_status}."
        return result
    report = result.get("analysis_report")
    if not isinstance(report, dict):
        result["analysis_status"] = "FAILED"
        result["analysis_error"] = "Agent code completed but did not produce an analysis report."
        return result
    has_metrics = bool(report.get("metrics"))
    has_tables = bool(report.get("tables"))
    has_conclusion = bool(report.get("conclusion"))
    if not (has_metrics or has_tables or has_conclusion):
        result["analysis_status"] = "FAILED"
        result["analysis_error"] = "Agent analysis report has no metrics, tables, or conclusion."
        return result
    result["analysis_status"] = "PASSED"
    result["analysis_error"] = None
    return result


def _iso(value: datetime | None) -> str | None:
    if not value:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


async def _has_fresh_stored_candles(symbol: str, timeframe: str, exchange: str | None, limit: int) -> bool:
    query = MarketCandle.filter(symbol=symbol, timeframe=timeframe)
    if exchange:
        query = query.filter(exchange=exchange)
    if await query.count() < min(limit, 100):
        return False
    latest = await query.order_by("-timestamp").first()
    return not _candle_window_is_stale(latest.timestamp if latest else None, timeframe)


def _timeframe_timedelta(timeframe: str) -> timedelta:
    text = str(timeframe or "1h").lower()
    unit = text[-1:] or "h"
    try:
        value = int(text[:-1])
    except ValueError:
        value = 1
    if unit == "m":
        return timedelta(minutes=value)
    if unit == "h":
        return timedelta(hours=value)
    if unit == "d":
        return timedelta(days=value)
    if unit == "w":
        return timedelta(weeks=value)
    return timedelta(hours=1)


def _candle_window_is_stale(latest_timestamp: datetime | None, timeframe: str) -> bool:
    if latest_timestamp is None:
        return True
    latest = latest_timestamp
    if latest.tzinfo is None:
        latest = latest.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - latest > (_timeframe_timedelta(timeframe) * 2)


def _local_time(value: str | None) -> str | None:
    return format_display_time(value)


def _annotation_to_text(annotation: Any) -> str:
    if isinstance(annotation, str):
        return annotation
    return getattr(annotation, "__name__", str(annotation).replace("typing.", ""))


def parse_lookback_to_limit(lookback: str | None, timeframe: str, now_utc: str | datetime | None = None) -> int | None:
    if not lookback:
        return None
    if str(lookback).strip().lower() == "ytd":
        now = _parse_now_utc(now_utc)
        start = datetime(now.year, 1, 1, tzinfo=timezone.utc)
        frame = _timeframe_timedelta(timeframe)
        seconds = max(0.0, (now - start).total_seconds())
        return max(1, math.floor(seconds / frame.total_seconds()) + 1)
    delta = _lookback_delta(lookback)
    frame = _timeframe_timedelta(timeframe)
    seconds = max(delta.total_seconds(), frame.total_seconds())
    return max(1, math.ceil(seconds / frame.total_seconds()))


def _parse_now_utc(value: str | datetime | None) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif value:
        parsed = _parse_iso_datetime(str(value))
    else:
        parsed = datetime.now(timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _lookback_delta(lookback: str | None) -> timedelta:
    text = str(lookback or "").strip().lower()
    match = re.fullmatch(r"(\d+)\s*([mhdw])", text)
    if not match:
        raise AgentToolError(f"Invalid lookback {lookback!r}. Use forms like '24h', '7d', '4w', or 'ytd'.")
    value = int(match.group(1))
    unit = match.group(2)
    if unit == "m":
        return timedelta(minutes=value)
    if unit == "h":
        return timedelta(hours=value)
    if unit == "d":
        return timedelta(days=value)
    if unit == "w":
        return timedelta(weeks=value)
    raise AgentToolError(f"Unsupported lookback unit: {unit}")


def _resolve_candle_limit(limit: int | None, lookback: str | None, timeframe: str, default: int, maximum: int) -> int:
    derived = parse_lookback_to_limit(lookback, timeframe) if lookback else None
    selected = int(limit or derived or default)
    return max(1, min(selected, maximum))


def _parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _pct(new_value: float, base_value: float) -> float:
    if not base_value:
        return 0.0
    return ((float(new_value) - float(base_value)) / float(base_value)) * 100


def _range_pct(high_value: float, low_value: float, base_value: float) -> float:
    if not base_value:
        return 0.0
    return ((float(high_value) - float(low_value)) / float(base_value)) * 100


def _ema(values: list[float], period: int) -> float | None:
    series = _ema_series(values, period)
    return round(series[-1], 6) if series else None


def _ema_series(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    multiplier = 2 / (period + 1)
    ema_values = [float(values[0])]
    for value in values[1:]:
        ema_values.append((float(value) - ema_values[-1]) * multiplier + ema_values[-1])
    return ema_values


def _rsi(values: list[float], period: int) -> float | None:
    if len(values) <= period:
        return None
    gains: list[float] = []
    losses: list[float] = []
    for previous, current in zip(values[-period - 1 : -1], values[-period:]):
        change = current - previous
        gains.append(max(change, 0))
        losses.append(abs(min(change, 0)))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 6)


async def _bot_for_current_context() -> BotInstance | None:
    context = _CURRENT_RUN_CONTEXT.get()
    if context and context.bot_id:
        return await BotInstance.get_or_none(id=context.bot_id)
    return None


async def _resolve_context_data_source(data_source_id: str | None) -> MarketDataSource | None:
    if data_source_id:
        return await resolve_data_source(data_source_id)
    bot = await _bot_for_current_context()
    if bot:
        return await resolve_bot_data_source(bot)
    return await resolve_data_source(None)


async def run_agent_code_with_audit(
    code: str,
    bot: BotInstance | None = None,
    executor: str = "docker",
    timeout_seconds: int = 45,
    scene: str = "conversation",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    selected_executor = "docker"
    context = create_agent_tool_context(bot_id=str(bot.id) if bot else None)
    run_record = await AgentRun.create(
        id=uuid.UUID(context.run_id),
        bot=bot,
        scene=scene,
        status="RUNNING",
        executor=selected_executor,
        code=code,
        metadata={
            "permissions": sorted(context.permissions),
            "max_calls": context.max_calls,
            **(metadata or {}),
        },
    )
    result = await asyncio.to_thread(run_agent_code_docker, code, context, None, timeout_seconds)
    analysis_report = extract_analysis_report_from_stdout(result.get("stdout"))
    if analysis_report:
        result["analysis_report"] = analysis_report
        result["analysis_summary"] = summarize_tool_result("analysis.report", analysis_report)
    classify_analysis_status(result)
    await persist_agent_run_result(run_record, result)
    if bot:
        await publish_agent_run_events(bot, context.run_id, result)
    return {"run_id": context.run_id, **result}


async def persist_agent_run_result(run_record: AgentRun, result: dict[str, Any]) -> None:
    run_record.status = str(result.get("status") or "ERROR")
    run_record.stdout = result.get("stdout") or ""
    run_record.stderr = result.get("stderr") or ""
    run_record.returncode = result.get("returncode")
    run_record.duration_ms = result.get("duration_ms")
    run_record.error = result.get("stderr") if result.get("status") not in {"COMPLETED"} else None
    run_record.metadata = {
        **(run_record.metadata or {}),
        "tool_call_count": len(result.get("tool_calls") or []),
        "analysis_summary": result.get("analysis_summary") or {},
        "execution_status": result.get("execution_status") or result.get("status"),
        "analysis_status": result.get("analysis_status"),
        "analysis_error": result.get("analysis_error"),
    }
    await run_record.save()
    for call in result.get("tool_calls") or []:
        await AgentToolCall.create(
            id=uuid.uuid4(),
            run=run_record,
            tool_name=str(call.get("tool_name") or ""),
            arguments=call.get("arguments") or {},
            result_summary=call.get("summary") or {},
            status="COMPLETED",
            elapsed_ms=call.get("elapsed_ms"),
        )


async def publish_agent_run_events(bot: BotInstance, run_id: str, result: dict[str, Any]) -> None:
    await BotEventLog.create(
        id=uuid.uuid4(),
        bot=bot,
        event_type="agent_code_run",
        payload={
            "run_id": run_id,
            "status": result.get("status"),
            "execution_status": result.get("execution_status"),
            "analysis_status": result.get("analysis_status"),
            "analysis_error": result.get("analysis_error"),
            "executor": result.get("executor"),
            "duration_ms": result.get("duration_ms"),
            "tool_calls": result.get("tool_calls") or [],
            "analysis_summary": result.get("analysis_summary") or {},
        },
    )
    for call in result.get("tool_calls") or []:
        await BotEventLog.create(
            id=uuid.uuid4(),
            bot=bot,
            event_type="tool_result",
            payload={
                "run_id": run_id,
                "tool_name": call.get("tool_name"),
                "arguments": call.get("arguments"),
                "elapsed_ms": call.get("elapsed_ms"),
                "evidence_summary": call.get("summary"),
                "source": "agent_code_sandbox",
            },
        )
