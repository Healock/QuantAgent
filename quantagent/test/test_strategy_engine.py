from types import SimpleNamespace
from datetime import timedelta

from quantagent.models.bot_instance import BotInstance, BotMode, BotStatus
from quantagent.services.data_sources import dataset_key, dataset_key_from_metrics
from quantagent.services.strategy_engine import (
    BacktestOptions,
    build_strategy_candidate,
    can_hard_delete_strategy,
    choose_current_strategy_version,
    coerce_strategy_candidate,
    execute_mvp_backtest,
    execution_profile_hash,
    is_backtest_compatible_with_bot,
    load_backtest_candles,
    next_version_label,
    run_backtest_for_strategy,
    serialize_strategy,
    serialize_backtest,
    serialize_strategy_version,
    synthetic_candles,
    validate_strategy_candidate,
)
from quantagent.core.result_bridge import strategy_source_from_artifact_payload


def make_bot() -> BotInstance:
    return BotInstance(
        name="strategy-test",
        description="test",
        mode=BotMode.SIMULATION,
        status=BotStatus.STOPPED,
        system_prompt="test",
        allowed_symbols=["BTC_USDT"],
        risk_config={"max_position_pct": 0.1, "max_daily_loss_pct": 0.2},
    )


async def _async_value(value):
    return value


def test_strategy_candidate_validates():
    bot = make_bot()
    candidate = build_strategy_candidate(bot)

    assert validate_strategy_candidate(candidate, bot) == []


def test_strategy_candidate_rejects_unknown_indicator():
    bot = make_bot()
    candidate = build_strategy_candidate(bot)
    candidate["indicators"][0]["kind"] = "python_exec"

    errors = validate_strategy_candidate(candidate, bot)

    assert any("unsupported kind" in error for error in errors)


def test_incomplete_strategy_candidate_is_not_filled_with_default_macd_template():
    bot = make_bot()
    candidate = {"name": "Only a name", "symbols": ["BTC_USDT"]}

    normalized = coerce_strategy_candidate(candidate, bot)
    errors = validate_strategy_candidate(normalized, bot)

    assert normalized == candidate
    assert any("Missing strategy fields" in error for error in errors)
    assert "MACD 12-26-9" not in str(normalized)


def test_mvp_backtest_generates_metrics():
    bot = make_bot()
    candidate = build_strategy_candidate(bot)
    metrics, trades = execute_mvp_backtest(synthetic_candles(), candidate, bot.risk_config)

    assert metrics["candles"] >= 20
    assert metrics["trade_count"] == len(trades)
    assert "total_return" in metrics
    assert metrics["strategy_runtime"] == "legacy_mvp_macd_only"
    assert "JSON DSL" in metrics["strategy_runtime_warning"]


async def test_load_backtest_candles_returns_data_unavailable_instead_of_synthetic(monkeypatch):
    class EmptyQuery:
        def filter(self, *args, **kwargs):
            return self

        def order_by(self, *args, **kwargs):
            return self

        def limit(self, *args, **kwargs):
            return self

        def __await__(self):
            async def _empty():
                return []

            return _empty().__await__()

    bot = SimpleNamespace(id="bot-id", allowed_symbols=["ETH_USDT"], market_config={"inherit_global": True})
    version = SimpleNamespace(symbols=["ETH_USDT"], timeframe="1h")

    monkeypatch.setattr("quantagent.services.strategy_engine.MarketCandle.filter", lambda *args, **kwargs: EmptyQuery())
    monkeypatch.setattr("quantagent.services.strategy_engine.BotEventLog.filter", lambda *args, **kwargs: EmptyQuery())
    monkeypatch.setattr("quantagent.services.strategy_engine.fetch_backtest_candles_from_exchange", lambda *args, **kwargs: _async_value([]))
    monkeypatch.setattr(
        "quantagent.services.strategy_engine._backtest_market_config",
        lambda *args, **kwargs: _async_value({"provider": "ccxt", "exchange": "okx"}),
    )

    candles, source = await load_backtest_candles(bot, version, BacktestOptions(force_refresh=True))

    assert candles == []
    assert source == "data_unavailable"


def test_backtest_compatibility_requires_active_version_id_when_present():
    bot = SimpleNamespace(risk_config={"default_leverage": 5}, active_strategy_version_id="active-version")
    metrics = {
        "dataset": {"data_source_id": "source-id", "symbol": "ETH_USDT", "timeframe": "1h"},
        "execution_profile_hash": execution_profile_hash(bot.risk_config),
        "strategy_version_id": "old-version",
    }

    assert is_backtest_compatible_with_bot(metrics, bot, "source-id:ETH_USDT:1h") is False



def test_mvp_backtest_ignores_warmup_trades_before_evaluation_start():
    bot = make_bot()
    candidate = build_strategy_candidate(bot)
    candles = synthetic_candles()
    evaluation_start = candles[-1].time + timedelta(minutes=1)

    metrics, trades = execute_mvp_backtest(
        candles,
        candidate,
        bot.risk_config,
        evaluation_start_at=evaluation_start,
    )

    assert trades == []
    assert metrics["trade_count"] == 0
    assert metrics["evaluation_start"] == evaluation_start.isoformat()


def test_manual_strategy_revision_gets_distinct_display_version():
    assert next_version_label([], "1.0.0") == "1.0.0"
    assert next_version_label(["1.0.0"], "1.0.0") == "1.0.0+rev.1"
    assert next_version_label(["1.0.0", "1.0.0+rev.1"], "1.0.0") == "1.0.0+rev.2"


def test_only_unused_drafts_can_be_hard_deleted():
    assert can_hard_delete_strategy("DRAFT", False, False) is True
    assert can_hard_delete_strategy("REJECTED", False, False) is True
    assert can_hard_delete_strategy("ACTIVE_SIMULATION", False, False) is False
    assert can_hard_delete_strategy("DRAFT", True, False) is False
    assert can_hard_delete_strategy("DRAFT", False, True) is False


def test_source_serialization_returns_code_only_when_explicitly_requested():
    version = SimpleNamespace(
        id="version-id",
        version="1.0.0",
        purpose="EMA",
        timeframe="1h",
        symbols=["ETH_USDT"],
        strategy_json={},
        source_language="python",
        source_code="STRATEGY = object()",
        artifact_path="/data/strategy.py",
        artifact_hash="abc",
        sdk_version="0.1.0",
        author_reasoning=None,
        validation_errors=[],
        parent_version_id=None,
        change_origin="manual",
        change_note=None,
        validation_status="PASSED",
        backtest_status="PASSED",
        created_at=None,
    )

    assert "source_code" not in serialize_strategy_version(version)
    assert serialize_strategy_version(version, include_source=True)["source_code"] == "STRATEGY = object()"


def test_current_version_pointer_wins_over_created_at_order():
    older = SimpleNamespace(id="version-old", created_at=1)
    newer = SimpleNamespace(id="version-new", created_at=2)

    assert choose_current_strategy_version([newer, older], "version-old") is older


def test_current_version_selection_falls_back_to_latest_created_at():
    older = SimpleNamespace(id="version-old", created_at=1)
    newer = SimpleNamespace(id="version-new", created_at=2)

    assert choose_current_strategy_version([older, newer], None) is newer
    assert choose_current_strategy_version([older, newer], "missing") is newer


def test_strategy_serialization_exposes_current_version_pointer():
    strategy = SimpleNamespace(
        id="strategy-id",
        name="EMA",
        status="VALIDATED",
        is_active=False,
        source="manual_editor",
        current_version_id="version-id",
        archived_at=None,
        created_at=None,
        updated_at=None,
    )

    assert serialize_strategy(strategy)["current_version_id"] == "version-id"


def test_dataset_key_normalizes_symbol_separator():
    assert dataset_key("source-id", "ETH/USDT", "1h") == "source-id:ETH_USDT:1h"


def test_dataset_key_from_metrics_requires_source_symbol_and_timeframe():
    metrics = {
        "dataset": {
            "data_source_id": "source-id",
            "symbol": "btc/usdt",
            "timeframe": "4h",
        }
    }

    assert dataset_key_from_metrics(metrics) == "source-id:BTC_USDT:4h"
    assert dataset_key_from_metrics({"dataset": {"symbol": "BTC_USDT", "timeframe": "1h"}}) is None


def test_backtest_compatibility_requires_matching_execution_profile():
    bot = SimpleNamespace(risk_config={"default_leverage": 5, "fee_rate": 0.0005})
    matching = {
        "dataset": {"data_source_id": "source-id", "symbol": "ETH_USDT", "timeframe": "1h"},
        "execution_profile_hash": execution_profile_hash(bot.risk_config),
    }
    wrong_risk = {
        "dataset": {"data_source_id": "source-id", "symbol": "ETH_USDT", "timeframe": "1h"},
        "execution_profile_hash": execution_profile_hash({"default_leverage": 2, "fee_rate": 0.0005}),
    }

    assert is_backtest_compatible_with_bot(matching, bot, "source-id:ETH_USDT:1h") is True
    assert is_backtest_compatible_with_bot(wrong_risk, bot, "source-id:ETH_USDT:1h") is False


def test_backtest_serialization_exposes_version_and_dataset():
    version = SimpleNamespace(
        id="version-id",
        version="1.0.0",
        purpose="EMA",
        timeframe="1h",
        symbols=["ETH_USDT"],
        strategy_json={},
        source_language="python",
        artifact_path=None,
        artifact_hash=None,
        sdk_version=None,
        author_reasoning=None,
        validation_errors=[],
        parent_version_id=None,
        change_origin="manual",
        change_note=None,
        validation_status="PASSED",
        backtest_status="PASSED",
        created_at=None,
    )
    run = SimpleNamespace(
        id="run-id",
        strategy_version_id="version-id",
        strategy_version=version,
        status="PASSED",
        total_return=0.1,
        max_drawdown=-0.02,
        win_rate=0.6,
        trade_count=5,
        risk_violations=0,
        reason=None,
        metrics={"dataset": {"data_source_id": "source-id", "symbol": "ETH_USDT", "timeframe": "1h"}},
        created_at=None,
    )

    payload = serialize_backtest(run)

    assert payload["strategy_version_id"] == "version-id"
    assert payload["strategy_version"]["version"] == "1.0.0"
    assert payload["dataset"]["data_source_id"] == "source-id"


async def test_independent_backtest_runtime_does_not_write_bot_event_for_namespace(monkeypatch):
    async def fail_if_recording_namespace(bot, event_type, payload):
        raise AssertionError(f"Unexpected event write for non-ORM bot: {type(bot)!r} {event_type}")

    async def fake_create(**kwargs):
        payload = dict(kwargs)
        payload["strategy_version_id"] = getattr(payload.get("strategy_version"), "id", None)
        payload.setdefault("created_at", None)
        payload.setdefault("total_return", 0)
        payload.setdefault("max_drawdown", 0)
        payload.setdefault("win_rate", None)
        payload.setdefault("trade_count", 0)
        payload.setdefault("risk_violations", 0)
        return SimpleNamespace(**payload)

    monkeypatch.setattr("quantagent.services.strategy_engine.record_strategy_event", fail_if_recording_namespace)
    monkeypatch.setattr("quantagent.services.strategy_engine.BacktestRun.create", fake_create)
    monkeypatch.setattr(
        "quantagent.services.strategy_engine.load_backtest_candles",
        lambda bot, version, options: _async_value((synthetic_candles(), "unit_test")),
    )
    monkeypatch.setattr(
        "quantagent.services.strategy_engine._backtest_market_config",
        lambda bot, options: _async_value(
            {
                "provider": "mock",
                "scenario": "unit",
                "data_source_id": "source-id",
                "data_source_name": "Unit Mock",
            }
        ),
    )

    bot = SimpleNamespace(
        id="manual-workbench",
        mode="SIMULATION",
        risk_config={"max_daily_loss_pct": 0.2},
        allowed_symbols=["ETH_USDT"],
    )
    strategy = SimpleNamespace(id="strategy-id")
    version = SimpleNamespace(
        id="version-id",
        symbols=["ETH_USDT"],
        timeframe="1h",
        strategy_json={},
        source_language="json_dsl",
    )

    run = await run_backtest_for_strategy(
        bot,
        strategy,
        version,
        BacktestOptions(walk_forward=False, update_strategy_state=False),
    )

    assert run.status


def test_strategy_artifact_payload_source_does_not_fallback_to_inline_content():
    payload = {
        "artifact_path": "/app/data/openclaw/bots/bot-id/strategies/request-id/strategy.py",
        "content": "STRATEGY = object()",
    }

    assert strategy_source_from_artifact_payload(payload) is None


def test_strategy_artifact_payload_source_rejects_legacy_artifact_content():
    payload = {
        "artifact_path": "/app/data/openclaw/bots/bot-id/strategies/request-id/strategy.py",
        "artifact_content": "STRATEGY = object()",
    }

    assert strategy_source_from_artifact_payload(payload) is None
