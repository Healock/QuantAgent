from __future__ import annotations

import asyncio
import math
from datetime import datetime, timedelta, timezone

from ccxt import async_support as ccxt
from pydantic import AwareDatetime, Field, field_validator

from quantagent.models.market_data_source import MarketDataSource
from quantagent.services.agent_group_contract import Contract, digest, utc, valid_ohlcv
from quantagent.services.agent_group_tool_errors import ToolRejection
from quantagent.services.mock_market import timeframe_to_delta
from quantagent.services.research_markets import PAIR_PATTERN, ResearchTimeframe, public_spot_exchange

MAX_BARS = 72
COLUMNS = ["open_time_utc", "open", "high", "low", "close", "base_volume", "quote_volume"]


class MarketQuery(Contract):
    symbol: str = Field(pattern=PAIR_PATTERN)
    timeframe: ResearchTimeframe
    start_at: AwareDatetime
    end_at: AwareDatetime
    exchange: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9]{0,39}$")

    @field_validator("start_at", "end_at", mode="before")
    @classmethod
    def iso_timestamp(cls, value):
        if not isinstance(value, str) or len(value) > 40 or "T" not in value:
            raise ValueError("Use an ISO 8601 timestamp with a timezone")
        return value


class MarketRead(Contract):
    key: str = Field(pattern=r"^market:[0-9a-f]{64}$")


async def market_exchanges(source):
    exchanges = await MarketDataSource.filter(enabled=True, provider="ccxt").distinct().values_list("exchange", flat=True)
    return sorted({item for item in [source.get("exchange"), *exchanges] if item in ccxt.exchanges})


async def gate_spot_candles(exchange, symbol, timeframe, start, end):
    # CCXT's unified Gate candle keeps base volume. The public spot response also has actual quote turnover.
    rows = await exchange.publicSpotGetCandlesticks({
        "currency_pair": symbol,
        "interval": exchange.timeframes.get(timeframe, timeframe),
        "from": int(start.timestamp()),
        "to": int(end.timestamp()) - 1,
    })
    for row in rows:
        if not isinstance(row, list) or len(row) < 7 or (len(row) > 7 and row[7] in (False, "false")):
            continue
        stamp, quote, close, high, low, open_, base = row[:7]
        try:
            when = datetime.fromtimestamp(int(stamp), timezone.utc)
            values = [float(value) for value in (open_, high, low, close, base)]
        except (ValueError, TypeError, OverflowError, OSError):
            continue
        try:
            turnover = float(quote)
        except (ValueError, TypeError):
            turnover = None
        yield when, values, turnover


async def public_candles(exchange_id, symbol, timeframe, start, end, count):
    exchange = public_spot_exchange(exchange_id, timeout=6000)
    try:
        if timeframe not in (exchange.timeframes or {}):
            raise ToolRejection("MARKET_INTERVAL_UNSUPPORTED", "Use a candle interval supported by this exchange.")
        if exchange_id == "gate":
            return [row async for row in gate_spot_candles(exchange, symbol, timeframe, start, end)]
        markets = await exchange.load_markets()
        pair = symbol.replace("_", "/")
        if not markets.get(pair, {}).get("spot"):
            raise ToolRejection("MARKET_PAIR_UNAVAILABLE", "Use a listed spot trading pair on this exchange.")
        rows = await exchange.fetch_ohlcv(pair, timeframe, since=int(start.timestamp() * 1000), limit=count)
        return [(datetime.fromtimestamp(row[0] / 1000, timezone.utc), [float(x) for x in row[1:6]], None)
                for row in rows if len(row) >= 6]
    finally:
        await exchange.close()


async def query_market(source, args, cutoff):
    query = MarketQuery.model_validate(args)
    start, end = utc(query.start_at), utc(query.end_at)
    step = timeframe_to_delta(query.timeframe)
    count = (end - start) // step
    if (not 1 <= count <= MAX_BARS or end > cutoff or any(
            stamp.microsecond or int(stamp.timestamp()) % int(step.total_seconds()) for stamp in (start, end))):
        raise ToolRejection("MARKET_INVALID_WINDOW",
            f"Use UTC candle boundaries and 1 to {MAX_BARS} closed candles, with an exclusive end no later than {cutoff.isoformat()}.")
    symbol = query.symbol.upper().replace("/", "_")
    exchange = query.exchange or source.get("exchange")
    mock = source.get("provider") == "mock"
    if mock and (query.exchange or symbol != source["symbol"] or query.timeframe != source["timeframe"]):
        raise ToolRejection("MARKET_MOCK_SCOPE", "Use the mock task's configured symbol and interval. Public prices are outside this replay.")
    if not mock and (not exchange or (exchange != source.get("exchange") and exchange not in await market_exchanges(source))):
        raise ToolRejection("MARKET_SOURCE_UNAVAILABLE", "Use one of the enabled public exchanges from qa_market sources.")
    base, quote = symbol.split("_")
    metadata = {"provider": "mock" if mock else "ccxt", "exchange": "mock" if mock else exchange,
                "market_type": "mock" if mock else "spot", "symbol": symbol.replace("_", "/"), "timeframe": query.timeframe,
                "start_at": start.isoformat(), "end_at": end.isoformat(), "requested_bars": count,
                "columns": COLUMNS, "units": {"price": quote, "base_volume": base, "quote_volume": quote}}
    try:
        if mock:
            # Mock candles depend on the generated window. The task must supply its own immutable primary snapshot.
            source_rows = source.get("frozen_rows", [])
            raw = [(datetime.fromisoformat(row[0]), row[1:6], None) for row in source_rows]
        else:
            async with asyncio.timeout(12):
                raw = await public_candles(exchange, symbol, query.timeframe, start, end, count)
    except ccxt.BadSymbol:
        raise ToolRejection("MARKET_PAIR_UNAVAILABLE", "Use a listed spot trading pair on this exchange.") from None
    except (TimeoutError, OSError, ccxt.BaseError, ValueError, TypeError):
        return {**metadata, "status": "unavailable", "bars": [], "guidance": "The public source did not return usable data. Retry or state the gap."}
    rows = {}
    for time, values, turnover in raw:
        stamp = utc(time)
        if start <= stamp < end and (stamp - start) % step == timedelta(0) and valid_ohlcv(values):
            volume = turnover if turnover is not None and math.isfinite(turnover) and turnover >= 0 else None
            rows[stamp] = [stamp.isoformat(), *values, volume]
    bars = [rows[stamp] for stamp in sorted(rows)]
    status = "empty" if not bars else "available" if len(bars) == count else "partial"
    packet = {**metadata, "status": status, "bars": bars, "missing_bars": count - len(bars)}
    return {**packet, "key": "market:" + digest(packet)} if bars else packet
