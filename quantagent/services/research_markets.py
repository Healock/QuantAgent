from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from time import monotonic
from typing import Literal, get_args

from ccxt import async_support as ccxt

from quantagent.services.agent_group_contract import GroupError

log = logging.getLogger(__name__)
# Fixed candle intervals aligned within a UTC day by both the reader and Mock generator.
ResearchTimeframe = Literal["1m", "3m", "5m", "10m", "15m", "20m", "30m", "1h", "2h", "3h", "4h", "6h", "8h", "12h", "1d"]
RESEARCH_TIMEFRAMES = get_args(ResearchTimeframe)
PAIR_PATTERN = r"^[A-Za-z0-9]{1,12}[_/][A-Za-z0-9]{1,12}$"
_CACHE_TTL = 300
_POPULAR = ("BTC/USDT", "ETH/USDT", "SOL/USDT", "BTC/USD", "ETH/USD")


class MarketCatalogUnavailable(GroupError):
    pass


def public_spot_exchange(exchange_id, *, timeout=10_000):
    exchange_class = getattr(ccxt, exchange_id, None) if exchange_id in ccxt.exchanges else None
    if not exchange_class:
        raise GroupError("Configured public exchange is not supported.")
    settings = {
        "enableRateLimit": True,
        "timeout": timeout,
        "options": {"defaultType": "spot", "fetchMarkets": {"types": ["spot"]}},
    }
    if exchange_id == "gate":
        # Its spot-pair response has the listing data; skip the separate currency metadata request.
        settings["has"] = {"fetchCurrencies": False}
    return exchange_class(settings)


@dataclass(frozen=True)
class MarketCatalog:
    symbols: tuple[str, ...]
    timeframes: tuple[str, ...]

    def search(self, query):
        normalize = lambda value: value.upper().replace("/", "").replace("_", "").replace("-", "")
        needle = normalize(query.strip())
        matches = [pair for pair in self.symbols if needle in normalize(pair)]
        if needle:
            matches.sort(key=lambda pair: (normalize(pair) != needle, not normalize(pair).startswith(needle)))
        return {"symbols": matches[:60], "more": len(matches) > 60, "timeframes": self.timeframes}


_cache: dict[str, tuple[float, MarketCatalog]] = {}
_locks: dict[str, asyncio.Lock] = {}


async def _ccxt_catalog(exchange_id):
    # Validate before allocating a lock or cache entry for a source.
    if exchange_id not in ccxt.exchanges:
        raise MarketCatalogUnavailable("行情源配置的 CCXT 交易所不受支持。")
    async with _locks.setdefault(exchange_id, asyncio.Lock()):
        cached = _cache.get(exchange_id)
        if cached and cached[0] > monotonic():
            return cached[1]
        try:
            exchange = public_spot_exchange(exchange_id, timeout=20_000)
            try:
                if exchange.has.get("fetchOHLCV") is not True:
                    raise MarketCatalogUnavailable("该交易所不支持公开现货 K 线。")
                markets = await asyncio.wait_for(exchange.load_markets(), timeout=22)
                timeframes = tuple(item for item in RESEARCH_TIMEFRAMES if item in (exchange.timeframes or {}))
                symbols = {
                    symbol for symbol, market in markets.items()
                    if re.fullmatch(PAIR_PATTERN, symbol) and "/" in symbol
                    and symbol == symbol.upper() and market.get("spot") is True and market.get("active") is not False
                }
                pairs = tuple(pair for pair in _POPULAR if pair in symbols) + tuple(sorted(symbols.difference(_POPULAR)))
                catalog = MarketCatalog(pairs, timeframes)
            finally:
                await exchange.close()
        except MarketCatalogUnavailable:
            raise
        except (GroupError, ccxt.BaseError, TimeoutError) as exc:
            log.warning("Public market catalog unavailable for %s: %s", exchange_id, type(exc).__name__)
            raise MarketCatalogUnavailable("暂时无法读取该交易所的公开行情目录，请重试。") from exc
        _cache[exchange_id] = (monotonic() + _CACHE_TTL, catalog)
        return catalog


async def market_catalog(config):
    if config["provider"] == "mock":
        pair = config["symbol"].replace("_", "/")
        symbols = (pair,) if re.fullmatch(PAIR_PATTERN, pair) else ()
        return MarketCatalog(symbols, RESEARCH_TIMEFRAMES)
    return await _ccxt_catalog(config["exchange"])
