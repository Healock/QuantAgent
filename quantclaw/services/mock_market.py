from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any


MOCK_PROVIDER = "mock"
DEFAULT_MOCK_SCENARIO = "clean_macd_long"
MOCK_SCENARIOS: dict[str, dict[str, str]] = {
    "clean_macd_long": {
        "label": "Clean MACD Long",
        "description": "Warm-up, pullback, then a clean long-trend continuation.",
    },
    "clean_macd_short": {
        "label": "Clean MACD Short",
        "description": "Warm-up, bounce, then a clean short-trend continuation.",
    },
    "range_chop": {
        "label": "Range Chop",
        "description": "Mean-reverting sideways candles with noisy MACD crosses.",
    },
    "breakout_reversal": {
        "label": "Breakout Reversal",
        "description": "Strong breakout followed by a failed continuation and reversal.",
    },
    "crash_recovery": {
        "label": "Crash Recovery",
        "description": "Fast drawdown, volatility cluster, then gradual recovery.",
    },
    "high_volatility_whipsaw": {
        "label": "High Volatility Whipsaw",
        "description": "Alternating spikes designed to stress stop-loss and cooldown rules.",
    },
}


@dataclass
class MockCandle:
    time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


def normalize_mock_scenario(value: str | None) -> str:
    scenario = str(value or DEFAULT_MOCK_SCENARIO).strip().lower()
    return scenario if scenario in MOCK_SCENARIOS else DEFAULT_MOCK_SCENARIO


def normalize_mock_seed(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 42


def timeframe_to_delta(timeframe: str) -> timedelta:
    unit = timeframe[-1]
    try:
        amount = int(timeframe[:-1])
    except ValueError:
        amount = 1
    if unit == "m":
        return timedelta(minutes=amount)
    if unit == "h":
        return timedelta(hours=amount)
    if unit == "d":
        return timedelta(days=amount)
    if unit == "w":
        return timedelta(weeks=amount)
    return timedelta(minutes=amount)


def align_time(value: datetime, timeframe: str) -> datetime:
    value = value.astimezone(timezone.utc).replace(tzinfo=None, second=0, microsecond=0)
    if timeframe.endswith("h"):
        amount = max(1, int(timeframe[:-1] or 1))
        hour = (value.hour // amount) * amount
        return value.replace(hour=hour, minute=0)
    if timeframe.endswith("d"):
        return value.replace(hour=0, minute=0)
    if timeframe.endswith("m"):
        amount = max(1, int(timeframe[:-1] or 1))
        minute = (value.minute // amount) * amount
        return value.replace(minute=minute)
    return value


def base_price_for_symbol(symbol: str) -> float:
    normalized = str(symbol).upper().replace("/", "_")
    if normalized.startswith("BTC"):
        return 65000.0
    if normalized.startswith("ETH"):
        return 2200.0
    if normalized.startswith("SOL"):
        return 160.0
    if normalized.startswith("BNB"):
        return 580.0
    return 100.0


def generate_mock_candles(
    symbol: str,
    timeframe: str,
    limit: int,
    scenario: str | None = None,
    seed: int | str | None = None,
    end_at: datetime | None = None,
) -> list[MockCandle]:
    safe_limit = max(1, min(int(limit or 5000), 10000))
    selected = normalize_mock_scenario(scenario)
    selected_seed = normalize_mock_seed(seed)
    rng = random.Random(f"{symbol}:{timeframe}:{selected}:{selected_seed}")
    step = timeframe_to_delta(timeframe)
    end_time = align_time(end_at or datetime.now(timezone.utc), timeframe)
    start_time = end_time - step * (safe_limit - 1)
    base = base_price_for_symbol(symbol)

    candles: list[MockCandle] = []
    previous_close = base
    for index in range(safe_limit):
        progress = index / max(1, safe_limit - 1)
        drift = _scenario_drift(selected, progress, index)
        cycle = _scenario_cycle(selected, progress, index)
        noise = rng.uniform(-0.0018, 0.0018)
        close = max(base * 0.05, base * (1 + drift + cycle + noise))
        open_ = previous_close
        wick = abs(close - open_) + close * (0.0015 + rng.random() * 0.003)
        high = max(open_, close) + wick * (0.45 + rng.random() * 0.7)
        low = min(open_, close) - wick * (0.45 + rng.random() * 0.7)
        volume_regime = 1 + abs(cycle) * 40 + abs(drift) * 18
        volume = 900 + volume_regime * (120 + rng.random() * 340)
        candles.append(
            MockCandle(
                time=start_time + step * index,
                open=round(open_, 8),
                high=round(high, 8),
                low=round(max(0.00000001, low), 8),
                close=round(close, 8),
                volume=round(volume, 8),
            )
        )
        previous_close = close
    return candles


def generate_mock_continuation_candles(
    symbol: str,
    timeframe: str,
    count: int,
    previous: MockCandle,
    scenario: str | None = None,
    seed: int | str | None = None,
) -> list[MockCandle]:
    """Append reproducible replay candles without rebuilding the existing history."""
    safe_count = max(1, min(int(count or 1), 1000))
    selected = normalize_mock_scenario(scenario)
    selected_seed = normalize_mock_seed(seed)
    step = timeframe_to_delta(timeframe)
    base = base_price_for_symbol(symbol)
    previous_close = previous.close
    candles: list[MockCandle] = []

    for offset in range(1, safe_count + 1):
        candle_time = previous.time + step * offset
        ordinal = int(candle_time.replace(tzinfo=timezone.utc).timestamp() // max(60, int(step.total_seconds())))
        rng = random.Random(f"{symbol}:{timeframe}:{selected}:{selected_seed}:continuation:{ordinal}")
        change = _continuation_change(selected, ordinal) + rng.uniform(-0.0015, 0.0015)
        close = max(base * 0.05, previous_close * (1 + change))
        open_ = previous_close
        wick = abs(close - open_) + close * (0.0012 + rng.random() * 0.0025)
        high = max(open_, close) + wick * (0.45 + rng.random() * 0.7)
        low = min(open_, close) - wick * (0.45 + rng.random() * 0.7)
        volume = 950 + (abs(change) * 85000) + rng.random() * 420
        candles.append(
            MockCandle(
                time=candle_time,
                open=round(open_, 8),
                high=round(high, 8),
                low=round(max(0.00000001, low), 8),
                close=round(close, 8),
                volume=round(volume, 8),
            )
        )
        previous_close = close
    return candles


def _continuation_change(scenario: str, index: int) -> float:
    if scenario == "clean_macd_long":
        return 0.00020 + math.sin(index / 22) * 0.0020 + math.sin(index / 7) * 0.0007
    if scenario == "clean_macd_short":
        return -0.00020 + math.sin(index / 22) * 0.0020 + math.sin(index / 7) * 0.0007
    if scenario == "breakout_reversal":
        return math.sin(index / 90) * 0.0018 + math.sin(index / 14) * 0.0013
    if scenario == "crash_recovery":
        return math.sin(index / 75) * 0.0021 + math.sin(index / 9) * 0.0015
    if scenario == "high_volatility_whipsaw":
        return math.sin(index / 4) * 0.006 + math.sin(index / 13) * 0.003
    return math.sin(index / 10) * 0.0025 + math.sin(index / 27) * 0.0012


def _scenario_drift(scenario: str, progress: float, index: int) -> float:
    if scenario == "clean_macd_long":
        if progress < 0.45:
            return -0.055 + progress * 0.12
        if progress < 0.62:
            return -0.001 + math.sin(index / 16) * 0.008
        return 0.02 + (progress - 0.62) * 0.22
    if scenario == "clean_macd_short":
        if progress < 0.45:
            return 0.055 - progress * 0.08
        if progress < 0.62:
            return 0.015 + math.sin(index / 14) * 0.008
        return -0.015 - (progress - 0.62) * 0.22
    if scenario == "breakout_reversal":
        if progress < 0.52:
            return progress * 0.18
        return 0.105 - (progress - 0.52) * 0.32
    if scenario == "crash_recovery":
        if progress < 0.3:
            return -progress * 0.38
        if progress < 0.46:
            return -0.12 + math.sin(index / 5) * 0.03
        return -0.08 + (progress - 0.46) * 0.22
    if scenario == "high_volatility_whipsaw":
        return math.sin(index / 7) * 0.04 + math.sin(index / 19) * 0.03
    return math.sin(index / 35) * 0.018


def _scenario_cycle(scenario: str, progress: float, index: int) -> float:
    if scenario in {"clean_macd_long", "clean_macd_short"}:
        return math.sin(index / 22) * 0.010 + math.sin(index / 9) * 0.004
    if scenario == "range_chop":
        return math.sin(index / 10) * 0.026 + math.sin(index / 27) * 0.012
    if scenario == "breakout_reversal":
        return math.sin(index / 13) * 0.014
    if scenario == "crash_recovery":
        return math.sin(index / 6) * (0.018 if progress < 0.5 else 0.01)
    if scenario == "high_volatility_whipsaw":
        return math.sin(index / 3) * 0.026
    return math.sin(index / 18) * 0.012


def serialize_mock_scenarios() -> list[dict[str, str]]:
    return [{"id": key, **value} for key, value in MOCK_SCENARIOS.items()]
