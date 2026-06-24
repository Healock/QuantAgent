from quantagent.models.bot_instance import BotInstance, BotMode, BotStatus
from datetime import timezone

import pytest

from quantagent.services.market_data import evaluate_strategy_trigger, fetch_ohlcv_window, utc_from_ms
from quantagent.services.strategy_engine import build_strategy_candidate, synthetic_candles


def test_market_data_strategy_trigger_evaluates_safely():
    bot = BotInstance(
        name="market-test",
        mode=BotMode.SIMULATION,
        status=BotStatus.RUNNING,
        system_prompt="test",
        allowed_symbols=["BTC_USDT"],
        risk_config={"max_position_pct": 0.1, "max_daily_loss_pct": 0.2},
    )
    trigger = evaluate_strategy_trigger(synthetic_candles(), build_strategy_candidate(bot))

    assert trigger is None or trigger["trigger"] in {
        "ENTRY_RULE",
        "EXIT_OR_RISK_RULE",
        "EXTREME_MOVE_REVIEW",
    }


def test_utc_from_ms_keeps_utc_timezone_for_database_storage():
    value = utc_from_ms(0)

    assert value.tzinfo == timezone.utc
    assert value.isoformat() == "1970-01-01T00:00:00+00:00"


@pytest.mark.asyncio
async def test_fetch_ohlcv_window_paginates_forward_without_repeating_latest_window():
    class FakeExchange:
        def __init__(self):
            self.calls = []

        async def fetch_ohlcv(self, symbol, timeframe="1d", since=None, limit=300):
            self.calls.append({"symbol": symbol, "timeframe": timeframe, "since": since, "limit": limit})
            base = int(since or 0)
            step = 86_400_000
            return [
                [base + (index * step), 1, 2, 0.5, 1.5, 10 + index]
                for index in range(min(3, limit))
            ]

    exchange = FakeExchange()

    rows = await fetch_ohlcv_window(exchange, "ETH_USDT", "1d", 7)

    assert len(rows) == 7
    assert len(exchange.calls) >= 3
    assert exchange.calls[1]["since"] > exchange.calls[0]["since"]
    assert len({row[0] for row in rows}) == 7
