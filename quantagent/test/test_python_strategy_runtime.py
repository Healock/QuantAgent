from datetime import datetime, timedelta

from quantagent_strategy.runner import load_strategy, run_backtest, validate_source


def test_python_strategy_rejects_markdown_artifact_shape():
    loaded, errors = load_strategy("# EMA Strategy\n\nThis is not a Python strategy.")
    assert loaded is None
    assert any("STRATEGY" in error for error in errors)


def test_python_strategy_rejects_forbidden_imports():
    source = "import subprocess\n\ndef generate_signal(ctx):\n    return None\n"
    errors = validate_source(source)
    assert any("subprocess" in error for error in errors)


def test_python_strategy_allows_quantagent_sdk_imports():
    source = (
        "from quantagent_strategy import Signal, StrategyMeta\n"
        "STRATEGY = StrategyMeta(name='EMA Test', timeframe='1h', symbols=['ETH_USDT'])\n"
        "def generate_signal(ctx):\n"
        "    return Signal(action='HOLD', reason='warmup')\n"
    )
    assert validate_source(source) == []


def test_backtest_reports_signal_leverage_in_trade_and_metrics():
    source = (
        "from quantagent_strategy import Signal, SignalDirection, StrategyMeta\n"
        "STRATEGY = StrategyMeta(name='Leverage Test', timeframe='1h', symbols=['ETH_USDT'], warmup_bars=1)\n"
        "def generate_signal(ctx):\n"
        "    if ctx.index == 1:\n"
        "        return Signal(direction=SignalDirection.LONG, leverage=3, stop_loss_pct=0.5, take_profit_pct=0.5)\n"
        "    if ctx.index == 2:\n"
        "        return Signal(direction=SignalDirection.SHORT, leverage=3)\n"
        "    return Signal(action='HOLD')\n"
    )
    start = datetime(2026, 1, 1)
    candles = [
        {
            "time": (start + timedelta(hours=index)).isoformat(),
            "open": 100 + index,
            "high": 101 + index,
            "low": 99 + index,
            "close": 100 + index,
            "volume": 1000,
        }
        for index in range(4)
    ]

    result = run_backtest(
        source,
        {
            "candles": candles,
            "symbols": ["ETH_USDT"],
            "risk_config": {"default_leverage": 10, "max_leverage": 20, "max_position_pct": 0.1},
        },
    )

    assert result["trades"][0]["leverage"] == 3
    assert result["metrics"]["leverage"] == 3


def test_latest_signal_reports_invalid_non_signal_return():
    from quantagent_strategy.runner import run_latest_signal

    source = (
        "from quantagent_strategy import StrategyMeta\n"
        "STRATEGY = StrategyMeta(name='Invalid Return', timeframe='1h', symbols=['ETH_USDT'], warmup_bars=1)\n"
        "def generate_signal(ctx):\n"
        "    return None\n"
    )
    start = datetime(2026, 1, 1)
    candles = [
        {
            "time": (start + timedelta(hours=index)).isoformat(),
            "open": 100,
            "high": 101,
            "low": 99,
            "close": 100,
            "volume": 1000,
        }
        for index in range(2)
    ]

    result = run_latest_signal(source, {"candles": candles})

    assert result["status"] == "INVALID_SIGNAL_RETURN"
    assert "non-Signal" in result["validation_errors"][0]
