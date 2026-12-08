from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import ccxt.async_support as ccxt
import redis.asyncio as redis
from tortoise import connections

from quantagent.models.bot_event_log import BotEventLog
from quantagent.models.agent_group import AgentGroupBinding
from quantagent.models.bot_instance import BotInstance, BotMode, BotStatus
from quantagent.models.bot_strategy import BotStrategy, StrategyStatus
from quantagent.models.market_candle import MarketCandle
from quantagent.services.market_source import resolve_bot_market_config
from quantagent.services.data_sources import resolve_bot_market_config_async
from quantagent.services.mock_market import (
    MOCK_PROVIDER,
    generate_mock_candles,
    generate_mock_continuation_candles,
    normalize_mock_scenario,
    normalize_mock_seed,
    serialize_mock_scenarios,
)
from quantagent.services.news_context import news_context_for_bot, release_mock_news, resolve_news_profile
from quantagent.services.python_strategy_runtime import execute_python_signal, execute_python_signal_window
from quantagent.services.strategy_engine import (
    Candle,
    ema,
    latest_strategy_version,
    legacy_json_runtime_metadata,
    macd,
    price_change_pct,
    rsi,
)

logger = logging.getLogger(__name__)
_mock_candle_cache: dict[tuple[str, str, int, str, int], list["Candle"]] = {}


def normalize_symbol(symbol: str) -> str:
    return str(symbol).upper().replace("/", "_")


def ccxt_symbol(symbol: str) -> str:
    return normalize_symbol(symbol).replace("_", "/")


def utc_from_ms(value: int | float) -> datetime:
    return datetime.fromtimestamp(float(value) / 1000, tz=timezone.utc)


def timeframe_to_ms(timeframe: str) -> int:
    unit = timeframe[-1]
    try:
        amount = int(timeframe[:-1])
    except ValueError:
        amount = 1
    multipliers = {
        "m": 60_000,
        "h": 3_600_000,
        "d": 86_400_000,
        "w": 604_800_000,
    }
    return amount * multipliers.get(unit, 60_000)


class CryptoMarketDataService:
    def __init__(self):
        self._stop = asyncio.Event()
        self._last_triggered: dict[str, datetime] = {}
        self._mock_cursors: dict[str, int] = {}
        self._mock_news_steps: dict[str, int] = {}

    async def run(self):
        if os.getenv("QUANTAGENT_MARKET_DATA_ENABLED", "true").lower() != "true":
            logger.info("Crypto market data service disabled by QUANTAGENT_MARKET_DATA_ENABLED.")
            return

        logger.info("Crypto market data service started.")
        while not self._stop.is_set():
            try:
                await self._poll_once()
            except Exception as exc:
                logger.warning("Crypto market data poll failed: %s", exc)
            interval = max(10, int(os.getenv("QUANTAGENT_MARKET_POLL_SECONDS", "20")))
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass
        logger.info("Crypto market data service stopped.")

    def stop(self):
        self._stop.set()

    async def _poll_once(self):
        bots = await BotInstance.filter(status=BotStatus.RUNNING, mode=BotMode.SIMULATION)
        if not bots:
            return

        bot_contexts: list[tuple[BotInstance, BotStrategy, Any, dict[str, Any]]] = []
        symbols: set[str] = set()
        group_bots = set(await AgentGroupBinding.all().values_list("bot_id", flat=True))
        for bot in bots:
            if bot.id in group_bots:
                continue
            strategy = await BotStrategy.filter(
                bot=bot,
                is_active=True,
                status=StrategyStatus.ACTIVE_SIMULATION,
            ).order_by("-updated_at").first()
            if not strategy:
                continue
            version = await latest_strategy_version(strategy)
            if not version:
                continue
            strategy_json = version.strategy_json or {}
            strategy_symbols = strategy_json.get("symbols") or bot.allowed_symbols or []
            if getattr(version, "source_language", "json_dsl") in {"python", "factor_dsl"}:
                strategy_symbols = version.symbols or bot.allowed_symbols or []
            for symbol in strategy_symbols:
                symbols.add(normalize_symbol(symbol))
            bot_contexts.append((bot, strategy, version, strategy_json))

        if not symbols:
            return

        ccxt_contexts: list[tuple[BotInstance, BotStrategy, Any, dict[str, Any]]] = []
        for bot, strategy, version, strategy_json in bot_contexts:
            config = await resolve_bot_market_config_async(bot)
            if config.get("provider") == MOCK_PROVIDER:
                await self._poll_mock_bot(bot, strategy, version, strategy_json, config)
            else:
                ccxt_contexts.append((bot, strategy, version, strategy_json))

        if not ccxt_contexts:
            return

        first_config = await resolve_bot_market_config_async(ccxt_contexts[0][0])
        exchange_id = first_config.get("exchange") or os.getenv("QUANTAGENT_MARKET_EXCHANGE", "okx")
        timeframe = first_config.get("timeframe") or os.getenv("QUANTAGENT_MARKET_TIMEFRAME", "1h")
        limit = max(80, int(os.getenv("QUANTAGENT_MARKET_CANDLE_LIMIT", "120")))
        exchange_class = getattr(ccxt, exchange_id, None)
        if not exchange_class:
            logger.warning("Unsupported market exchange: %s", exchange_id)
            return

        exchange_options = {"enableRateLimit": True}
        api_key = os.getenv("QUANTAGENT_MARKET_API_KEY", "")
        api_secret = os.getenv("QUANTAGENT_MARKET_API_SECRET", "")
        passphrase = os.getenv("QUANTAGENT_MARKET_API_PASSPHRASE", "")
        if api_key:
            exchange_options["apiKey"] = api_key
        if api_secret:
            exchange_options["secret"] = api_secret
        if passphrase:
            exchange_options["password"] = passphrase
        exchange = exchange_class(exchange_options)
        try:
            for symbol in sorted(symbols):
                candles = await self._fetch_and_store(exchange, exchange_id, symbol, timeframe, limit)
                if not candles:
                    continue
                for bot, strategy, version, strategy_json in ccxt_contexts:
                    raw_symbols = version.symbols if getattr(version, "source_language", "json_dsl") in {"python", "factor_dsl"} else strategy_json.get("symbols")
                    strategy_symbols = {normalize_symbol(item) for item in (raw_symbols or bot.allowed_symbols or [])}
                    if symbol not in strategy_symbols:
                        continue
                    await self._maybe_trigger_bot(bot, strategy, version, strategy_json, symbol, candles)
        finally:
            try:
                await exchange.close()
            except Exception as exc:
                logger.debug("Market exchange close failed: %s", exc)

    async def _fetch_and_store(
        self,
        exchange: Any,
        exchange_id: str,
        symbol: str,
        timeframe: str,
        limit: int,
    ) -> list[Candle]:
        rows = await exchange.fetch_ohlcv(ccxt_symbol(symbol), timeframe=timeframe, limit=limit)
        candles: list[Candle] = []
        for row in rows:
            if len(row) < 6:
                continue
            timestamp, open_, high, low, close, volume = row[:6]
            candle_time = utc_from_ms(timestamp)
            await upsert_market_candle(
                exchange_id=exchange_id,
                symbol=symbol,
                timeframe=timeframe,
                candle_time=candle_time,
                open_=open_,
                high=high,
                low=low,
                close=close,
                volume=volume,
            )
            candles.append(
                Candle(
                    time=candle_time,
                    open=float(open_),
                    high=float(high),
                    low=float(low),
                    close=float(close),
                    volume=float(volume),
                )
            )
        logger.info("Stored %s %s candles for %s.", len(candles), timeframe, symbol)
        return candles

    async def _maybe_trigger_bot(
        self,
        bot: BotInstance,
        strategy: BotStrategy,
        version: Any,
        strategy_json: dict[str, Any],
        symbol: str,
        candles: list[Candle],
        resolved_trigger: dict[str, Any] | None = None,
    ):
        if await AgentGroupBinding.filter(bot_id=bot.id).exists():
            return
        if resolved_trigger is not None:
            trigger = resolved_trigger
        elif getattr(version, "source_language", "json_dsl") in {"python", "factor_dsl"}:
            trigger = await evaluate_python_strategy_trigger(candles, version, bot.risk_config or {})
        else:
            trigger = evaluate_strategy_trigger(candles, strategy_json)
        if not trigger:
            return

        candle_time = candles[-1].time
        trigger_key = f"{bot.id}:{strategy.id}:{symbol}:{trigger['trigger']}:{candle_time.isoformat()}"
        if self._last_triggered.get(trigger_key) == candle_time:
            return
        self._last_triggered[trigger_key] = candle_time

        market_config = await resolve_bot_market_config_async(bot)
        provider = market_config.get("provider", "ccxt")
        news_context = await news_context_for_bot(bot, symbol, up_to=candle_time)
        headlines = [row.get("headline") for row in news_context.get("events", [])[:3]]
        payload = {
            "symbol": symbol,
            "price": candles[-1].close,
            "news": " | ".join(item for item in headlines if item),
            "context": {
                "source": "mock-market-data" if provider == MOCK_PROVIDER else "crypto-market-data",
                "provider": provider,
                "exchange": market_config.get("exchange") if provider != MOCK_PROVIDER else MOCK_PROVIDER,
                "scenario": market_config.get("scenario") if provider == MOCK_PROVIDER else None,
                "timeframe": market_config.get("timeframe") or os.getenv("QUANTAGENT_MARKET_TIMEFRAME", "1h"),
                "strategy_id": str(strategy.id),
                "strategy_name": strategy.name,
                "trigger": trigger,
                "candle_time": candle_time.isoformat(),
                "news_context": news_context,
            },
        }
        event = {
            "id": str(uuid.uuid4()),
            "type": "tick",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "payload": payload,
        }
        client = redis.from_url(os.getenv("REDIS_URL", "redis://redis:6379/0"), decode_responses=True)
        try:
            await client.rpush(f"qa:tasks:{bot.id}", json.dumps(event, ensure_ascii=False))
        finally:
            await client.aclose()

        await BotEventLog.create(
            id=uuid.uuid4(),
            bot=bot,
            event_type="strategy_market_triggered",
            payload={"strategy_id": str(strategy.id), "symbol": symbol, **trigger},
        )
        await BotEventLog.create(id=uuid.uuid4(), bot=bot, event_type="tick_enqueued", payload=event)
        logger.info("Queued strategy-triggered market tick for bot %s on %s.", bot.id, symbol)

    async def _poll_mock_bot(
        self,
        bot: BotInstance,
        strategy: BotStrategy,
        version: Any,
        strategy_json: dict[str, Any],
        config: dict[str, Any],
    ) -> None:
        raw_symbols = version.symbols if getattr(version, "source_language", "json_dsl") in {"python", "factor_dsl"} else strategy_json.get("symbols")
        symbols = [config.get("symbol")] if config.get("symbol") else (raw_symbols or bot.allowed_symbols or ["ETH_USDT"])
        symbol = normalize_symbol(str(symbols[0]))
        timeframe = str(config.get("timeframe") or strategy_json.get("timeframe") or "1h")
        scenario = normalize_mock_scenario(config.get("scenario"))
        seed = config.get("seed") or 42
        limit = max(260, int(os.getenv("QUANTAGENT_MARKET_CANDLE_LIMIT", "5000")))
        candles = await ensure_mock_candles(symbol, timeframe, limit, scenario=scenario, seed=seed)
        cursor_key = f"{bot.id}:{symbol}:{timeframe}:{scenario}:{seed}"
        cursor = self._mock_cursors.get(cursor_key)
        if cursor is None:
            cursor = len(candles)
        if cursor >= len(candles):
            candles = await extend_mock_candles(symbol, timeframe, candles, 1, scenario=scenario, seed=seed, cache_limit=limit)
        cursor += 1
        self._mock_cursors[cursor_key] = cursor
        visible = candles[:cursor]
        await BotEventLog.create(
            id=uuid.uuid4(),
            bot=bot,
            event_type="mock_market_advanced",
            payload={
                "provider": MOCK_PROVIDER,
                "scenario": scenario,
                "symbol": symbol,
                "timeframe": timeframe,
                "cursor": cursor,
                "candles_available": len(candles),
                "latest_time": visible[-1].time.isoformat() if visible else None,
            },
        )
        news_profile = await resolve_news_profile(getattr(bot, "news_config", None))
        if news_profile and news_profile.mode == "mock" and visible:
            news_steps = self._mock_news_steps.get(cursor_key, 0) + 1
            self._mock_news_steps[cursor_key] = news_steps
            max_events = 1 if news_steps < 20 else 2 if news_steps < 40 else 3
            await release_mock_news(news_profile, symbol, visible[-1].time, max_events=max_events)
        await self._maybe_trigger_bot(bot, strategy, version, strategy_json, symbol, visible)
        if len(candles) > limit and cursor >= len(candles):
            _mock_candle_cache[(symbol, timeframe, limit, scenario, normalize_mock_seed(seed))] = candles[-limit:]
            self._mock_cursors[cursor_key] = limit

    async def reset_mock_cursor(self, bot: BotInstance | None, symbol: str, timeframe: str, scenario: str, seed: int | str | None = None) -> dict[str, Any]:
        normalized_symbol = normalize_symbol(symbol)
        selected = normalize_mock_scenario(scenario)
        selected_seed = seed or 42
        prefix = f"{bot.id}:" if bot else ""
        keys = [key for key in self._mock_cursors if key.startswith(prefix) and f":{normalized_symbol}:{timeframe}:{selected}:{selected_seed}" in key]
        for key in keys:
            self._mock_cursors.pop(key, None)
            self._mock_news_steps.pop(key, None)
        if bot:
            await BotEventLog.create(
                id=uuid.uuid4(),
                bot=bot,
                event_type="mock_source_selected",
                payload={"provider": MOCK_PROVIDER, "scenario": selected, "symbol": normalized_symbol, "timeframe": timeframe, "seed": selected_seed},
            )
        return {"reset": len(keys), "symbol": normalized_symbol, "timeframe": timeframe, "scenario": selected, "seed": selected_seed}

    async def advance_mock_market(
        self,
        bot: BotInstance,
        bars: int = 1,
        symbol: str | None = None,
        timeframe: str | None = None,
        scenario: str | None = None,
        seed: int | str | None = None,
    ) -> dict[str, Any]:
        strategy = await BotStrategy.filter(bot=bot, is_active=True, status=StrategyStatus.ACTIVE_SIMULATION).order_by("-updated_at").first()
        if not strategy:
            raise ValueError("Bot has no active simulation strategy.")
        version = await latest_strategy_version(strategy)
        if not version:
            raise ValueError("Active strategy has no version.")
        strategy_json = version.strategy_json or {}
        config = await resolve_bot_market_config_async(bot)
        meta = strategy_json.get("meta") if isinstance(strategy_json.get("meta"), dict) else {}
        configured_symbol = config.get("symbol")
        candidate_symbols = meta.get("symbols") or strategy_json.get("symbols") or version.symbols or bot.allowed_symbols or ["ETH_USDT"]
        selected_symbol = normalize_symbol(symbol or configured_symbol or candidate_symbols[0])
        selected_timeframe = timeframe or config.get("timeframe") or strategy_json.get("timeframe") or "1h"
        selected_scenario = normalize_mock_scenario(scenario or config.get("scenario"))
        selected_seed = seed or config.get("seed") or 42
        limit = max(260, int(os.getenv("QUANTAGENT_MARKET_CANDLE_LIMIT", "5000")))
        candles = await ensure_mock_candles(selected_symbol, selected_timeframe, limit, scenario=selected_scenario, seed=selected_seed)
        cursor_key = f"{bot.id}:{selected_symbol}:{selected_timeframe}:{selected_scenario}:{selected_seed}"
        cursor = self._mock_cursors.get(cursor_key, len(candles))
        triggered = 0
        steps = max(1, min(int(bars or 1), 500))
        required_extension = max(0, cursor + steps - len(candles))
        if required_extension:
            candles = await extend_mock_candles(
                selected_symbol,
                selected_timeframe,
                candles,
                required_extension,
                scenario=selected_scenario,
                seed=selected_seed,
                cache_limit=limit,
            )
        end_cursor = cursor + steps
        python_triggers: dict[str, dict[str, Any]] = {}
        if getattr(version, "source_language", "json_dsl") in {"python", "factor_dsl"}:
            signal_result = await execute_python_signal_window(
                version.source_code or "",
                candles[:end_cursor],
                bot.risk_config or {},
                version.symbols or [selected_symbol],
                cursor,
            )
            for recent in signal_result.get("signals") or []:
                side = str(recent.get("action") or "").upper()
                if side in {"BUY", "SELL"} and recent.get("time"):
                    python_triggers[str(recent["time"])] = {
                        "trigger": "PYTHON_STRATEGY_SIGNAL",
                        "action_hint": side,
                        "direction_hint": recent.get("direction"),
                        "price": recent.get("price"),
                        "reason": recent.get("reason"),
                        "indicators": recent.get("indicators") or {},
                    }
        news_profile = await resolve_news_profile(getattr(bot, "news_config", None))
        for _ in range(steps):
            cursor = min(cursor + 1, len(candles))
            visible = candles[:cursor]
            if news_profile and news_profile.mode == "mock" and visible:
                news_steps = self._mock_news_steps.get(cursor_key, 0) + 1
                self._mock_news_steps[cursor_key] = news_steps
                max_events = 1 if news_steps < 20 else 2 if news_steps < 40 else 3
                await release_mock_news(news_profile, selected_symbol, visible[-1].time, max_events=max_events)
            previous_count = len(self._last_triggered)
            resolved_trigger = python_triggers.get(visible[-1].time.isoformat()) if python_triggers else None
            if getattr(version, "source_language", "json_dsl") not in {"python", "factor_dsl"} or resolved_trigger:
                await self._maybe_trigger_bot(
                    bot,
                    strategy,
                    version,
                    strategy_json,
                    selected_symbol,
                    visible,
                    resolved_trigger=resolved_trigger,
                )
            if len(self._last_triggered) > previous_count:
                triggered += 1
            if cursor >= len(candles):
                break
        self._mock_cursors[cursor_key] = cursor
        replay_position = await MarketCandle.filter(
            exchange=MOCK_PROVIDER,
            symbol=selected_symbol,
            timeframe=selected_timeframe,
            source=f"mock:{selected_scenario}",
        ).count()
        if news_profile and news_profile.mode == "mock" and cursor:
            news_context = await news_context_for_bot(bot, selected_symbol, up_to=candles[cursor - 1].time)
            await BotEventLog.create(
                id=uuid.uuid4(),
                bot=bot,
                event_type="news_context_attached",
                payload={
                    "profile_id": str(news_profile.id),
                    "mode": "mock",
                    "events_available": len(news_context.get("events") or []),
                    "advanced_bars": steps,
                },
            )
        await BotEventLog.create(
            id=uuid.uuid4(),
            bot=bot,
            event_type="mock_market_advanced",
            payload={
                "provider": MOCK_PROVIDER,
                "scenario": selected_scenario,
                "symbol": selected_symbol,
                "timeframe": selected_timeframe,
                "seed": selected_seed,
                "advanced_bars": steps,
                "cursor": cursor,
                "candles_available": len(candles),
                "replay_position": replay_position,
                "continuous": True,
                "generated_bars": required_extension,
                "triggered": triggered,
                "latest_time": candles[cursor - 1].time.isoformat() if cursor else None,
            },
        )
        if len(candles) > limit and cursor >= len(candles):
            cache_key = (selected_symbol, selected_timeframe, limit, selected_scenario, normalize_mock_seed(selected_seed))
            _mock_candle_cache[cache_key] = candles[-limit:]
            self._mock_cursors[cursor_key] = limit
            cursor = limit
        return {
            "provider": MOCK_PROVIDER,
            "scenario": selected_scenario,
            "symbol": selected_symbol,
            "timeframe": selected_timeframe,
            "seed": selected_seed,
            "advanced_bars": steps,
            "cursor": cursor,
            "candles_available": limit,
            "replay_position": replay_position,
            "continuous": True,
            "generated_bars": required_extension,
            "triggered": triggered,
        }


def evaluate_strategy_trigger(candles: list[Candle], strategy_json: dict[str, Any]) -> dict[str, Any] | None:
    if len(candles) < 220:
        return None

    closes = [row.close for row in candles]
    macd_line, macd_signal, macd_hist = macd(closes, 12, 26, 9)
    trend_ema = ema(closes, 200)
    rsi_values = rsi(closes, 14)
    drift = price_change_pct(closes, 12)
    index = len(candles) - 1
    prev = index - 1
    latest_price = closes[index]

    if any(
        value is None
        for value in (
            macd_hist[prev],
            macd_hist[index],
            macd_line[index],
            macd_signal[index],
            trend_ema[index],
            rsi_values[index],
            drift[index],
        )
    ):
        return None

    crossed_above = macd_hist[prev] <= 0 < macd_hist[index]
    crossed_below = macd_hist[prev] >= 0 > macd_hist[index]
    long_entry = crossed_above and latest_price > trend_ema[index] and drift[index] > 0 and rsi_values[index] < 70
    short_entry = crossed_below and latest_price < trend_ema[index] and drift[index] < 0 and rsi_values[index] > 30
    exit_ = crossed_above or crossed_below or abs(drift[index]) > 0.002
    extreme_move = abs(drift[index]) > 0.025

    payload = {
        **legacy_json_runtime_metadata(),
        "price": latest_price,
        "macd": macd_line[index],
        "macd_signal": macd_signal[index],
        "macd_histogram": macd_hist[index],
        "ema_200": trend_ema[index],
        "rsi_14": rsi_values[index],
        "momentum_drift": drift[index],
    }

    if long_entry:
        return {
            "trigger": "ENTRY_RULE",
            "action_hint": "BUY",
            "direction_hint": "LONG",
            **payload,
        }
    if short_entry:
        return {
            "trigger": "ENTRY_RULE",
            "action_hint": "SELL",
            "direction_hint": "SHORT",
            **payload,
        }
    if exit_:
        return {
            "trigger": "EXIT_OR_RISK_RULE",
            "action_hint": "SELL_OR_HOLD",
            **payload,
        }
    if extreme_move:
        return {
            "trigger": "EXTREME_MOVE_REVIEW",
            "action_hint": "HOLD",
            **payload,
        }
    return None


async def evaluate_python_strategy_trigger(candles: list[Candle], version: Any, risk_config: dict[str, Any]) -> dict[str, Any] | None:
    if len(candles) < 20 or not getattr(version, "source_code", None):
        return None
    result = await execute_python_signal(
        version.source_code or "",
        candles,
        risk_config,
        symbols=version.symbols or ["ETH_USDT"],
    )
    if result.get("status") != "COMPLETED":
        return None
    recent = result.get("signal") or {}
    if not recent:
        return None
    latest_time = candles[-1].time.isoformat()
    if str(recent.get("time")) != latest_time:
        return None
    side = str(recent.get("side") or "").upper()
    if side not in {"BUY", "SELL"}:
        return None
    return {
        "trigger": "PYTHON_STRATEGY_SIGNAL",
        "action_hint": side,
        "direction_hint": recent.get("direction"),
        "price": recent.get("price") or candles[-1].close,
        "reason": recent.get("reason"),
        "indicators": recent.get("indicators") or {},
    }


market_data_service = CryptoMarketDataService()


async def fetch_public_candles(
    symbol: str,
    timeframe: str,
    limit: int,
    exchange_id: str | None = None,
) -> list[Candle]:
    if str(exchange_id or "").lower() == MOCK_PROVIDER:
        return await ensure_mock_candles(
            symbol,
            timeframe,
            limit,
            scenario=os.getenv("QUANTAGENT_MOCK_SCENARIO"),
            seed=os.getenv("QUANTAGENT_MOCK_SEED"),
        )

    exchange_id = exchange_id or os.getenv("QUANTAGENT_MARKET_EXCHANGE", "okx")
    exchange_class = getattr(ccxt, exchange_id, None)
    if not exchange_class:
        raise ValueError(f"Unsupported market exchange: {exchange_id}")

    exchange_options = {"enableRateLimit": True}
    api_key = os.getenv("QUANTAGENT_MARKET_API_KEY", "")
    api_secret = os.getenv("QUANTAGENT_MARKET_API_SECRET", "")
    passphrase = os.getenv("QUANTAGENT_MARKET_API_PASSPHRASE", "")
    if api_key:
        exchange_options["apiKey"] = api_key
    if api_secret:
        exchange_options["secret"] = api_secret
    if passphrase:
        exchange_options["password"] = passphrase

    normalized_symbol = normalize_symbol(symbol)
    exchange = exchange_class(exchange_options)
    try:
        rows = await fetch_ohlcv_window(exchange, normalized_symbol, timeframe, limit)
        candles: list[Candle] = []
        for row in rows:
            if len(row) < 6:
                continue
            timestamp, open_, high, low, close, volume = row[:6]
            candle_time = utc_from_ms(timestamp)
            await upsert_market_candle(
                exchange_id=exchange_id,
                symbol=normalized_symbol,
                timeframe=timeframe,
                candle_time=candle_time,
                open_=open_,
                high=high,
                low=low,
                close=close,
                volume=volume,
            )
            candles.append(
                Candle(
                    time=candle_time,
                    open=float(open_),
                    high=float(high),
                    low=float(low),
                    close=float(close),
                    volume=float(volume),
                )
            )
        logger.info("Fetched and stored %s %s candles for %s on demand.", len(candles), timeframe, normalized_symbol)
        return candles
    finally:
        try:
            await exchange.close()
        except Exception as exc:
            logger.debug("Market exchange close failed: %s", exc)


async def fetch_ohlcv_window(exchange: Any, symbol: str, timeframe: str, limit: int) -> list[list[Any]]:
    target = max(1, min(int(limit), 5000))
    batch_size = min(300, target)
    tf_ms = timeframe_to_ms(timeframe)
    end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    since = max(0, end_ms - (target * tf_ms))
    by_timestamp: dict[int, list[Any]] = {}

    while len(by_timestamp) < target:
        batch = await exchange.fetch_ohlcv(ccxt_symbol(symbol), timeframe=timeframe, since=since, limit=batch_size)
        if not batch:
            break
        previous_count = len(by_timestamp)
        for row in batch:
            if len(row) >= 6:
                by_timestamp[int(row[0])] = row
        last_ts = int(batch[-1][0])
        if last_ts >= end_ms or len(by_timestamp) == previous_count:
            break
        since = last_ts + tf_ms

    return [row for _, row in sorted(by_timestamp.items())][-target:]


async def upsert_market_candle(
    exchange_id: str,
    symbol: str,
    timeframe: str,
    candle_time: datetime,
    open_: float,
    high: float,
    low: float,
    close: float,
    volume: float,
    source: str = "ccxt_ohlcv",
) -> None:
    connection = connections.get("default")
    await connection.execute_query(
        """
        INSERT INTO market_candles (
            id, exchange, symbol, timeframe, timestamp, open, high, low, close,
            volume, is_closed, source, created_at, updated_at
        )
        VALUES (
            $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, true, $11, NOW(), NOW()
        )
        ON CONFLICT (exchange, symbol, timeframe, timestamp)
        DO UPDATE SET
            open = EXCLUDED.open,
            high = EXCLUDED.high,
            low = EXCLUDED.low,
            close = EXCLUDED.close,
            volume = EXCLUDED.volume,
            is_closed = true,
            source = EXCLUDED.source,
            updated_at = NOW()
        """,
        [
            uuid.uuid4(),
            exchange_id,
            symbol,
            timeframe,
            candle_time,
            Decimal(str(open_)),
            Decimal(str(high)),
            Decimal(str(low)),
            Decimal(str(close)),
            Decimal(str(volume)),
            source,
        ],
    )


async def ensure_mock_candles(
    symbol: str,
    timeframe: str,
    limit: int,
    scenario: str | None = None,
    seed: int | str | None = None,
) -> list[Candle]:
    normalized_symbol = normalize_symbol(symbol)
    selected = normalize_mock_scenario(scenario)
    selected_seed = normalize_mock_seed(seed)
    safe_limit = max(1, min(int(limit or 5000), 10000))
    cache_key = (normalized_symbol, timeframe, safe_limit, selected, selected_seed)
    cached = _mock_candle_cache.get(cache_key)
    if cached:
        return cached

    stored_rows = await MarketCandle.filter(
        exchange=MOCK_PROVIDER,
        symbol=normalized_symbol,
        timeframe=timeframe,
        source=f"mock:{selected}",
    ).order_by("-timestamp").limit(safe_limit)
    if len(stored_rows) >= safe_limit:
        restored = [
            Candle(
                time=row.timestamp,
                open=float(row.open),
                high=float(row.high),
                low=float(row.low),
                close=float(row.close),
                volume=float(row.volume),
            )
            for row in reversed(stored_rows)
        ]
        _mock_candle_cache[cache_key] = restored
        return restored

    candles = generate_mock_candles(normalized_symbol, timeframe, safe_limit, scenario=selected, seed=selected_seed)
    connection = connections.get("default")
    await connection.execute_many(
        """
        INSERT INTO market_candles (
            id, exchange, symbol, timeframe, timestamp, open, high, low, close,
            volume, is_closed, source, created_at, updated_at
        )
        VALUES (
            $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, true, $11, NOW(), NOW()
        )
        ON CONFLICT (exchange, symbol, timeframe, timestamp)
        DO UPDATE SET
            open = EXCLUDED.open,
            high = EXCLUDED.high,
            low = EXCLUDED.low,
            close = EXCLUDED.close,
            volume = EXCLUDED.volume,
            is_closed = true,
            source = EXCLUDED.source,
            updated_at = NOW()
        """,
        [
            [
                uuid.uuid4(),
                MOCK_PROVIDER,
                normalized_symbol,
                timeframe,
                candle.time,
                Decimal(str(candle.open)),
                Decimal(str(candle.high)),
                Decimal(str(candle.low)),
                Decimal(str(candle.close)),
                Decimal(str(candle.volume)),
                f"mock:{selected}",
            ]
            for candle in candles
        ],
    )
    converted = [
        Candle(
            time=candle.time,
            open=float(candle.open),
            high=float(candle.high),
            low=float(candle.low),
            close=float(candle.close),
            volume=float(candle.volume),
        )
        for candle in candles
    ]
    _mock_candle_cache[cache_key] = converted
    logger.info("Generated and stored %s mock %s candles for %s using %s.", len(candles), timeframe, normalized_symbol, selected)
    return converted


async def extend_mock_candles(
    symbol: str,
    timeframe: str,
    candles: list[Candle],
    count: int,
    scenario: str | None = None,
    seed: int | str | None = None,
    cache_limit: int = 5000,
) -> list[Candle]:
    if not candles:
        return await ensure_mock_candles(symbol, timeframe, max(cache_limit, count), scenario=scenario, seed=seed)
    normalized_symbol = normalize_symbol(symbol)
    selected = normalize_mock_scenario(scenario)
    selected_seed = normalize_mock_seed(seed)
    generated = generate_mock_continuation_candles(
        normalized_symbol,
        timeframe,
        count,
        candles[-1],
        scenario=selected,
        seed=selected_seed,
    )
    connection = connections.get("default")
    await connection.execute_many(
        """
        INSERT INTO market_candles (
            id, exchange, symbol, timeframe, timestamp, open, high, low, close,
            volume, is_closed, source, created_at, updated_at
        )
        VALUES (
            $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, true, $11, NOW(), NOW()
        )
        ON CONFLICT (exchange, symbol, timeframe, timestamp)
        DO UPDATE SET
            open = EXCLUDED.open,
            high = EXCLUDED.high,
            low = EXCLUDED.low,
            close = EXCLUDED.close,
            volume = EXCLUDED.volume,
            is_closed = true,
            source = EXCLUDED.source,
            updated_at = NOW()
        """,
        [
            [
                uuid.uuid4(),
                MOCK_PROVIDER,
                normalized_symbol,
                timeframe,
                candle.time,
                Decimal(str(candle.open)),
                Decimal(str(candle.high)),
                Decimal(str(candle.low)),
                Decimal(str(candle.close)),
                Decimal(str(candle.volume)),
                f"mock:{selected}",
            ]
            for candle in generated
        ],
    )
    appended = [
        Candle(
            time=candle.time,
            open=float(candle.open),
            high=float(candle.high),
            low=float(candle.low),
            close=float(candle.close),
            volume=float(candle.volume),
        )
        for candle in generated
    ]
    extended = candles + appended
    for key in list(_mock_candle_cache):
        if key[0] == normalized_symbol and key[1] == timeframe and key[3] == selected and key[4] == selected_seed:
            _mock_candle_cache.pop(key, None)
    _mock_candle_cache[(normalized_symbol, timeframe, cache_limit, selected, selected_seed)] = extended
    logger.info("Extended mock %s candles for %s by %s using %s.", timeframe, normalized_symbol, len(appended), selected)
    return extended


def available_market_sources() -> dict[str, Any]:
    return {
        "providers": [
            {"id": "ccxt", "label": "CCXT real exchange candles"},
            {"id": MOCK_PROVIDER, "label": "Mock deterministic scenario candles"},
        ],
        "exchanges": sorted(set(getattr(ccxt, "exchanges", []) or ["okx", "gate", "bybit", "kucoin"])),
        "mock_scenarios": serialize_mock_scenarios(),
    }
