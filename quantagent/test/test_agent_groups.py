from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from tortoise import Tortoise

from quantagent.api.core import create_app
from quantagent.core.result_bridge import ResultBridge
from quantagent.models import (
    AgentGroup,
    AgentGroupBinding,
    AgentGroupLesson,
    AgentGroupResearch,
    AgentGroupRun,
    BotEventLog,
    BotInstance,
    BotPaperLedgerEntry,
    BotStrategy,
    BotStrategyVersion,
    MarketCandle,
    MarketDataSource,
    ModelGroup,
    ModelProvider,
    ModelScene,
    SceneModelBinding,
    TradeLog,
)
from quantagent.models.execution import TradingSignal
from quantagent.services import (
    agent_group_contract as contract,
)
from quantagent.services import (
    agent_group_evidence as evidence,
)
from quantagent.services import (
    agent_group_service as service,
)
from quantagent.services.agent_group_contract import HOUR, digest
from quantagent.services.agent_group_paper import enter, execute_signal, exit_for_bar, profile
from quantagent.services.execution_signals import set_group_execution
from quantagent.services import execution_signals, agent_group_paper
from quantagent.services.market_data import generate_mock_candles
from quantagent.services.strategy_engine import Candle
from quantagent_strategy.runner import run_backtest

BAR = datetime(2026, 1, 1, tzinfo=timezone.utc)
CODE = """from quantagent_strategy import StrategyMeta, Signal
STRATEGY = StrategyMeta(name="Fixture", symbols=["ETH_USDT"], warmup_bars=2)
def generate_signal(ctx):
    if len(ctx.candles) != ctx.index + 1:
        return Signal(action="HOLD")
    if ctx.index == 2:
        return Signal(action="BUY", stop_loss=95, take_profit=110)
    return Signal(action="HOLD")
"""


@pytest.fixture
async def db():
    await Tortoise.init(db_url="sqlite://:memory:", modules={"models": ["quantagent.models"]})
    await Tortoise.generate_schemas()
    yield
    await Tortoise.close_connections()


@pytest.fixture
async def world(db):
    bot = await BotInstance.create(name="Test Bot", system_prompt="", allowed_symbols=["ETH_USDT"])
    strategy = await BotStrategy.create(bot=bot, name="Test", status="ACTIVE_SIMULATION", is_active=True)
    version = await BotStrategyVersion.create(
        strategy=strategy,
        version="1",
        purpose="Evidence",
        timeframe="1h",
        symbols=["ETH_USDT"],
        source_language="python",
        source_code=CODE,
    )
    strategy.current_version_id = version.id
    await strategy.save()
    provider = await ModelProvider.create(
        name="configured", base_url="https://models.example.invalid/v1", api_key_encrypted="test"
    )
    scene = await ModelScene.create(name="user-scene")
    model_group = await ModelGroup.create(name="user models")
    await SceneModelBinding.create(group=model_group, provider=provider, scene=scene, model_name="chosen-by-user")
    configured = {
        role: {"model_group_id": str(model_group.id), "scene_id": str(scene.id), "instructions": ""}
        for role in contract.ROLES
    }
    group = await AgentGroup.create(name="Test Group", roles=configured)
    source = {
        "provider": "mock",
        "scenario": "range_chop",
        "seed": 42,
        "symbol": "ETH_USDT",
        "timeframe": "1h",
        "data_source_id": None,
    }
    return SimpleNamespace(
        bot=bot, strategy=strategy, version=version, group=group, source=source, model_group=model_group, scene=scene
    )


async def test_stale_recovery_spares_in_process_dsh_work(world, monkeypatch):
    from quantagent.services import agent_group_dsh, agent_group_research

    active = await AgentGroupResearch.create(group=world.group, runtime="dsh", status="QUEUED", as_of=BAR)
    orphan = await AgentGroupResearch.create(group=world.group, runtime="dsh", status="ANALYZING", as_of=BAR + HOUR)
    stale = service.now() - timedelta(minutes=21)
    await AgentGroupResearch.filter(id=orphan.id).update(updated_at=stale)

    async def work_meeting(row):
        await AgentGroupResearch.filter(id=row.id).update(updated_at=stale)
        await service.recover_interrupted_work()
        await row.refresh_from_db()
        assert row.status == "ANALYZING"

    monkeypatch.setattr(agent_group_dsh, "work_meeting", work_meeting)
    await agent_group_research.work_research(active.id)
    await orphan.refresh_from_db()
    assert (orphan.status, orphan.reason) == ("FAILED", "WORKER_INTERRUPTED")
    assert active.id not in agent_group_research.active_dsh_work


async def group_run(world, monkeypatch, behavior="PASS", provider="mock", *, enable_paper=False):
    source = {**world.source, "provider": provider}
    if provider == "ccxt":
        source["exchange"] = "okx"
    monkeypatch.setattr(service, "account_market_source", async_value(source))
    monkeypatch.setattr(
        service, "configuration", async_value((world.strategy, world.version, source, profile(world.bot)))
    )
    monkeypatch.setattr(
        service, "backtest_evidence", async_value({"passed": behavior != "NO_EVIDENCE", "trade_count": 48})
    )
    monkeypatch.setattr(service, "news_context_for_bot", async_value({"events": []}))
    if provider == "ccxt":
        for module in (service, execution_signals, agent_group_paper):
            monkeypatch.setattr(module, "now", lambda: BAR + HOUR + timedelta(minutes=5))
    calls = []

    async def model(role, route, data):
        calls.append(role)
        assert route["model"] == "chosen-by-user"
        if role == "reviewer":
            assert "researcher" in data and "market" in data["evidence"]
            if behavior == "TIMEOUT":
                raise TimeoutError()
        if role == "judge":
            assert "reviewer" in data
        options = {
            "researcher": {
                "hypothesis": "trend",
                "invalidation": "trend breaks",
                "methods_used": "test",
                "evidence": ["market", "backtest"] if behavior != "FOREIGN" else ["market", "backtest", "other-group"],
            },
            "reviewer": {
                "verdict": "UNRESOLVED" if behavior == "UNRESOLVED" else "CLEAR",
                "objection": "checked",
                "evidence": ["market", "backtest"],
            },
            "judge": {
                "verdict": "REJECT" if behavior == "REJECT" else "PASS",
                "reason": "test",
                "evidence": ["market", "backtest"],
                **({} if behavior == "REJECT" else {"stop": 95, "target": 110}),
            },
            "recap": {"hypotheses": ["Try filtering a range"], "actions": {"researcher": "Evaluate the hypothesis"}},
        }
        return options[role], {"provider": "configured", "model": route["model"], "elapsed_ms": 4, "input_tokens": 20}

    monkeypatch.setattr(contract, "invoke", model)
    world.bot.status = "RUNNING"
    await world.bot.save()
    await AgentGroupBinding.create(bot=world.bot, group=world.group)
    if enable_paper:
        await set_group_execution(world.group.id, "paper", world.bot.id)
    feed = service.feed_key(world.bot.id, source)
    await service.store(feed, [Candle(BAR, 100, 103, 99, 100, 1)])
    args = [world.bot, world.group.id, world.strategy, world.version, source, profile(world.bot), feed, BAR, {}]
    await service.queue_run(*args)
    await service.queue_run(*args)
    run = await AgentGroupRun.get(bot_id=world.bot.id)
    await service.work_run(run.id)
    await service.work_run(run.id)
    await run.refresh_from_db()
    return run, calls


def async_value(value):
    async def get(*args, **kwargs):
        return value

    return get


async def test_mock_three_roles_entry_stop_recap_and_idempotency(world, monkeypatch):
    review, calls = await group_run(world, monkeypatch, enable_paper=True)
    assert review.status == "SUBMITTED" and calls == list(contract.ROLES)
    signal = await TradingSignal.get(task_id=review.id)
    values = [100, 103, 99, 100, 1]
    await execute_signal(signal.id, BAR, values)
    assert not await TradeLog.exists()
    await execute_signal(signal.id, BAR + HOUR, values)
    await execute_signal(signal.id, BAR + HOUR, values)
    run = await AgentGroupRun.get(id=signal.id)
    assert run.status == "OPEN"
    assert await TradeLog.all().count() == 1
    await BotInstance.filter(id=world.bot.id).update(status="STOPPED")
    await service.store(run.feed, [Candle(BAR + 2 * HOUR, 94, 111, 93, 108, 1)])

    async def no_fetch(*args, **kwargs):
        pass

    monkeypatch.setattr(service, "_feed_step", no_fetch)
    await service.tick_bot(await BotInstance.get(id=world.bot.id), world.group.id)
    await service.tick_bot(await BotInstance.get(id=world.bot.id), world.group.id)
    await service.sweep_work()
    await service.sweep_work()
    await run.refresh_from_db()
    trade = await TradeLog.get(id=run.trade_id)
    assert trade.exit_price == Decimal("94") and trade.result == "LOSS"
    assert run.settlement["exit_reason"] == "STOP_GAP"
    assert Decimal(run.settlement["entry_fee"]) > 0 and Decimal(run.settlement["exit_fee"]) > 0
    assert run.recap_status == "COMPLETE" and run.recap["facts"]["net_pnl"] == run.settlement["net_pnl"]
    assert calls == [*contract.ROLES, "recap"]
    assert await BotPaperLedgerEntry.filter(trade_id=trade.id).count() == 2


async def test_promoted_strategy_uses_signal_registry_even_with_legacy_binding(world, monkeypatch):
    world.bot.status = "RUNNING"
    await world.bot.save()
    world.strategy.source = "group_draft_promotion"
    await world.strategy.save()
    await AgentGroupBinding.create(bot=world.bot, group=world.group)
    await set_group_execution(world.group.id, "paper", world.bot.id)
    feed = service.feed_key(world.bot.id, world.source)
    await service.store(feed, [Candle(BAR - i * HOUR, 100, 103, 99, 100, 1) for i in range(service.WARMUP + 1)])
    monkeypatch.setattr(service, "_feed_step", async_value(None))
    monkeypatch.setattr(service, "resolve_news_profile", async_value(None))
    monkeypatch.setattr(service, "account_market_source", async_value(world.source))
    for module in (service, execution_signals, agent_group_paper):
        monkeypatch.setattr(module, "now", lambda: BAR + timedelta(minutes=5))
    monkeypatch.setattr(service, "execute_python_signal", async_value({
        "status": "COMPLETED", "meta": {"timeframe": "1h", "symbols": ["ETH_USDT"]},
        "signal": {"action": "BUY", "direction": "LONG", "time": BAR.replace(tzinfo=None).isoformat()},
    }))
    await service.tick_bot(world.bot, world.group.id)
    await service.tick_bot(world.bot, world.group.id)
    signal = await TradingSignal.get(group=world.group, origin="strategy")
    assert signal.strategy_version_id == world.version.id and signal.status == "PENDING"
    assert not await AgentGroupRun.exists()
    await service.store(feed, [Candle(BAR + HOUR, 100, 103, 99, 100, 1)])
    await service.process_signal(signal)
    await signal.refresh_from_db()
    assert signal.status == "FILLED" and await TradeLog.all().count() == 1


@pytest.mark.parametrize(
    ("mode", "reason", "roles_count"),
    [
        ("NO_EVIDENCE", "BACKTEST_EVIDENCE_FAILED", 0),
        ("UNRESOLVED", "UNRESOLVED_REVIEW", 3),
        ("REJECT", "REJECT", 3),
        ("TIMEOUT", "ROLE_TIMEOUT", 2),
        ("FOREIGN", "Role referenced evidence outside this decision.", 1),
    ],
)
async def test_negative_decisions_never_create_trade(world, monkeypatch, mode, reason, roles_count):
    run, calls = await group_run(world, monkeypatch, mode)
    assert run.status in {"BLOCKED", "DECLINED"} and reason in run.reason
    assert len(calls) == roles_count
    await enter(run.id, BAR + HOUR, [100, 103, 99, 100, 1])
    assert not await TradeLog.exists()


async def test_ccxt_pipeline_uses_closed_bars_and_public_exchange_only(world, monkeypatch):
    from ccxt import async_support as ccxt

    seen = []

    class PublicExchange:
        def __init__(self, settings):
            assert "apiKey" not in settings and "secret" not in settings

        async def fetch_ohlcv(self, symbol, timeframe, since, limit):
            seen.append((symbol, timeframe, since))
            return [[int((BAR + n * HOUR).timestamp() * 1000), 100, 103, 99, 100, 1] for n in range(2)]

        async def close(self):
            pass

    monkeypatch.setattr(ccxt, "okx", PublicExchange)
    run, _ = await group_run(world, monkeypatch, provider="ccxt", enable_paper=True)
    rows = await service.pull_public({**run.context["source"], "exchange": "okx"}, since=BAR)
    assert [row.time for row in rows] == [BAR]
    assert seen == [("ETH/USDT", "1h", int(BAR.timestamp() * 1000))]
    await service.store(run.feed, rows)
    signal = await TradingSignal.get(task_id=run.id)
    await execute_signal(signal.id, BAR, [100, 103, 99, 100, 1])
    await execute_signal(signal.id, BAR + HOUR, [100, 103, 99, 100, 1])
    assert not await TradeLog.exists()
    monkeypatch.setattr(agent_group_paper, "now", lambda: BAR + 2 * HOUR)
    await execute_signal(signal.id, BAR + HOUR, [100, 103, 99, 100, 1])
    assert await TradeLog.exists()


async def test_legacy_signals_are_audited_but_not_executed(world):
    world.bot.status = "RUNNING"
    await world.bot.save()
    await AgentGroupBinding.create(bot=world.bot, group=world.group)
    event = '{"type":"signal","payload":{"action":"BUY","symbol":"ETH_USDT","price":100,"amount":1}}'

    class Queue:
        async def lpop(self, name):
            assert name == f"qa:results:{world.bot.id}"
            return self.values.pop(0)

    queue = Queue()
    queue.values = [event, None]
    await ResultBridge()._drain_bot(queue, world.bot)
    assert not await TradeLog.exists()
    await AgentGroupBinding.all().delete()
    await set_group_execution(world.group.id, "paper", world.bot.id)
    queue.values = [event, None]
    await ResultBridge()._drain_bot(queue, world.bot)
    assert not await TradeLog.exists()
    assert await BotEventLog.filter(bot=world.bot, event_type="legacy_signal_blocked").count() == 2


async def test_api_model_requirements_binding_and_group_isolation(world):
    other = await AgentGroup.create(name="other", roles=world.group.roles)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
        response = await client.post("/api/agent-groups", json={"name": "incomplete", "roles": {}})
        assert response.status_code == 422
        response = await client.post("/api/agent-groups", json={"name": "new", "roles": world.group.roles})
        assert response.status_code == 200 and len(response.json()["data"]["roles"]) == 3
        url = f"/api/agent-groups/bots/{world.bot.id}/binding"
        assert (await client.put(url, json={"group_id": str(world.group.id)})).status_code == 200
        feed = service.feed_key(world.bot.id, world.source)
        run = await AgentGroupRun.create(
            bot=world.bot,
            bot_ref=world.bot.id,
            group=world.group,
            strategy_version_id=world.version.id,
            feed=feed,
            bar_time=BAR,
            status="OPEN",
            context={"source": world.source},
        )
        assert (await client.put(url, json={"group_id": None})).status_code == 409
        assert (await client.get(f"/api/agent-groups/{other.id}/runs/{run.id}")).status_code == 404
        assert (
            await client.post(f"/api/bots/{world.bot.id}/tick", json={"symbol": "ETH_USDT", "price": 100})
        ).status_code == 409


async def test_experience_freezes_one_window_and_never_crosses_scope(world, monkeypatch):
    run, _ = await group_run(world, monkeypatch)
    run.status, run.last_exit_bar = "CLOSED", BAR
    run.recap = {"facts": {"net_pnl": "-1.00"}}
    await run.save()
    candidate = await BotStrategyVersion.create(
        strategy=world.strategy,
        version="2",
        purpose="A/B",
        timeframe="1h",
        symbols=["ETH_USDT"],
        source_language="python",
        source_code=CODE + "\n# candidate",
    )
    lesson = await AgentGroupLesson.create(
        run=run,
        candidate_version_id=candidate.id,
        experiment="test",
        hypothesis="Check trend",
        snapshot={
            "baseline_hash": digest(CODE),
            "candidate_hash": digest(candidate.source_code),
            "risk": run.context["risk"],
        },
    )
    await service.store(run.feed, [Candle(BAR - i * HOUR, 100, 103, 99, 100, 1) for i in range(1200)])
    calls = []

    async def evaluate(code, bars, risk, symbol, feed, start):
        calls.append((start, [bar.time for bar in bars], risk["fee_rate"]))
        return {
            "trade_count": 32,
            "risk_violations": 0,
            "max_drawdown": 0.05,
            "net_return": 0.02 if code == CODE else 0.04,
        }

    monkeypatch.setattr(evidence, "evaluate", evaluate)
    await evidence.work_lesson(lesson.id)
    await lesson.refresh_from_db()
    assert lesson.status == "WAITING_WINDOW" and lesson.freeze_at == BAR + HOUR
    assert lesson.window_end == lesson.freeze_at + timedelta(days=90)
    await evidence.work_lesson(lesson.id)
    assert len(calls) == 2
    await service.store(run.feed, [Candle(lesson.freeze_at + i * HOUR, 100, 103, 99, 100, 1) for i in range(2160)])
    await evidence.work_lesson(lesson.id)
    await evidence.work_lesson(lesson.id)
    await lesson.refresh_from_db()
    assert lesson.status == "VERIFIED" and len(calls) == 4 and calls[2] == calls[3]
    next_run = SimpleNamespace(
        group_id=run.group_id,
        strategy_version_id=run.strategy_version_id,
        bar_time=lesson.window_end + HOUR,
        context=run.context,
    )
    assert len(await evidence.lessons_for(next_run)) == 1
    next_run.context = {**run.context, "source": {**world.source, "provider": "ccxt"}}
    assert not await evidence.lessons_for(next_run)
    next_run.group_id = (await AgentGroup.create(name="other", roles=world.group.roles)).id
    next_run.context = run.context
    assert not await evidence.lessons_for(next_run)


def test_backtest_cannot_see_future_bars_and_fills_on_following_close():
    candles = [
        {"time": (BAR + i * HOUR).isoformat(), "open": o, "high": h, "low": l, "close": c, "volume": 1}
        for i, (o, h, l, c) in enumerate([(100, 101, 99, 100)] * 3 + [(100, 104, 99, 102), (103, 112, 94, 105)])
    ]
    result = run_backtest(
        CODE,
        {"candles": candles, "paper_group": True, "risk_config": {"fee_rate": 0.001, "allowed_directions": ["LONG"]}},
    )
    assert result["status"] == "COMPLETED"
    (fill,) = result["trades"]
    assert fill["entry_price"] == 102 and fill["exit_price"] == 95 and fill["reason"] == "stop loss"
    assert exit_for_bar([103, 112, 94, 105, 1], Decimal(95), Decimal(110)) == (Decimal(95), "STOP")


def test_experience_thresholds_and_no_unconfigured_judge_prices():
    standard = {"trade_count": 30, "net_return": 0.03, "max_drawdown": 0.1, "risk_violations": 0}
    better = {**standard, "net_return": 0.04}
    assert evidence.promote(standard, better) == "VERIFIED"
    assert evidence.promote(standard, {**better, "trade_count": 29}) == "INSUFFICIENT"
    assert evidence.promote(standard, {**better, "max_drawdown": 0.11}) == "REJECTED"
    assert evidence.promote(standard, {**better, "risk_violations": 1}) == "REJECTED"
    with pytest.raises(ValueError):
        contract.Judge.model_validate({"verdict": "REJECT", "reason": "test", "evidence": [], "stop": 90})


async def test_strategy_api_backtests_selected_mock_scenario_without_activating_version(world, monkeypatch):
    monkeypatch.setenv("QUANTAGENT_STRATEGY_ALLOW_LOCAL", "true")
    source = await MarketDataSource.create(name="Test mock", provider="mock", mock_scenario="range_chop", seed=42)
    candidate = await BotStrategyVersion.create(
        strategy=world.strategy, version="2", purpose="Candidate", timeframe="1h", symbols=["ETH_USDT"],
        source_language="python", source_code='''from quantagent_strategy import StrategyMeta, Signal
STRATEGY = StrategyMeta(name="Candidate", symbols=["ETH_USDT"], warmup_bars=80)
def generate_signal(ctx):
    return Signal(action="BUY", stop_loss=ctx.close * 0.96, take_profit=ctx.close * 1.006)
''',
    )
    # Include newer bars from another mock scenario to detect an exchange-only cache read.
    candles = generate_mock_candles("ETH_USDT", "1h", 240, scenario="range_chop", seed=42)
    await MarketCandle.bulk_create([
        MarketCandle(exchange="mock", symbol="ETH_USDT", timeframe="1h", timestamp=bar.time,
                     open=bar.open, high=bar.high, low=bar.low, close=bar.close, volume=bar.volume,
                     source="mock:range_chop")
        for bar in candles
    ] + [
        MarketCandle(exchange="mock", symbol="ETH_USDT", timeframe="1h", timestamp=bar.time + timedelta(days=30),
                     open=100, high=100, low=100, close=100, volume=1, source="mock:clean_macd_long")
        for bar in candles
    ])
    path = f"/api/strategies/{world.strategy.id}"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
        response = await client.post(f"{path}/backtests", json={
            "version_id": str(candidate.id), "data_source_id": str(source.id), "force_refresh": True, "limit": 240,
        })
        assert response.status_code == 200, response.text
        run = response.json()["data"]
        assert run["status"] in ("PASSED", "FAILED"), run["reason"]
        assert run["strategy_version_id"] == str(candidate.id)
        assert run["dataset"]["data_source_id"] == str(source.id)
        assert run["dataset"]["mock_scenario"] == "range_chop"
        assert datetime.fromisoformat(run["dataset"]["data_end"]).replace(tzinfo=None) == candles[-1].time.replace(tzinfo=None)
        assert run["trade_count"] > 0
        assert (await client.get(f"{path}/backtests?limit=10")).json()["data"][0]["id"] == run["id"]
        chart = (await client.get(f"{path}/backtests/{run['id']}/chart")).json()["data"]
        assert len([signal for signal in chart["signals"] if signal["phase"] == "EXIT"]) == run["trade_count"]
        detail = (await client.get(path)).json()["data"]
        assert detail["is_active"] and detail["current_version_id"] == str(world.version.id)
        assert not await TradeLog.exists()


async def test_mock_signal_real_sandbox_backtests_and_worker_settlement(world, monkeypatch):
    import random

    monkeypatch.setenv("QUANTAGENT_STRATEGY_ALLOW_LOCAL", "true")
    monkeypatch.setattr(service, "resolve_bot_market_config_async", async_value(world.source))
    monkeypatch.setattr(service, "resolve_news_profile", async_value(None))
    monkeypatch.setattr(service, "news_context_for_bot", async_value({"events": []}))
    world.version.source_code = """from quantagent_strategy import StrategyMeta, Signal
STRATEGY = StrategyMeta(name="Mock E2E", symbols=["ETH_USDT"], warmup_bars=80)
def generate_signal(ctx):
    return Signal(action="BUY", stop_loss=ctx.close * 0.96, take_profit=ctx.close * 1.006)
"""
    await world.version.save()
    world.bot.status = "RUNNING"
    await world.bot.save()
    await AgentGroupBinding.create(bot=world.bot, group=world.group)
    await set_group_execution(world.group.id, "paper", world.bot.id)
    feed = service.feed_key(world.bot.id, world.source)
    randomizer = random.Random(42)
    await service.store(
        feed, [Candle(BAR - i * HOUR, 100, 102, 99.9, 100 + randomizer.random() / 100, 1) for i in range(1200)]
    )
    calls = []

    async def model(role, route, data):
        calls.append(role)
        if role == "recap":
            return {"hypotheses": ["Investigate gap risk"], "actions": {}}, {}
        assert data["evidence"]["backtest"]["trade_count"] >= 30
        assert data["evidence"]["backtest"]["embargo_bars"] == 1
        result = {
            "researcher": {"hypothesis": "trend", "invalidation": "gap", "methods_used": "test evidence"},
            "reviewer": {"verdict": "CLEAR", "objection": "no unresolved objection"},
            "judge": {"verdict": "PASS", "reason": "accept paper test", "stop": 95, "target": 103},
        }[role]
        return {**result, "evidence": ["market", "backtest"]}, {"provider": route["name"], "model": route["model"]}

    monkeypatch.setattr(contract, "invoke", model)
    monkeypatch.setattr(service, "_feed_step", async_value(None))
    await service.sweep_market()
    run = await AgentGroupRun.get(bot_ref=world.bot.id)
    assert run.status == "QUEUED"
    await service.sweep_work()
    await run.refresh_from_db()
    assert run.status == "SUBMITTED", run.reason
    signal = await TradingSignal.get(task_id=run.id)
    await service.store(feed, [Candle(BAR + HOUR, 100, 102, 99, 100, 1)])
    await service.sweep_market()
    await service.store(feed, [Candle(BAR + 2 * HOUR, 94, 105, 94, 98, 1)])
    await service.sweep_market()
    await service.sweep_work()
    position_run = await AgentGroupRun.get(id=signal.id)
    assert position_run.status == "CLOSED" and position_run.recap_status == "COMPLETE"
    assert calls == [*contract.ROLES, "recap"]


async def test_review_follow_up_invokes_only_the_assigned_role_and_deduplicates(world, monkeypatch):
    run, _ = await group_run(world, monkeypatch)
    run.status, run.recap_status = "CLOSED", "COMPLETE"
    run.recap = {"facts": {"net_pnl": "-1"}, "actions": {"reviewer": "Check the timing"}}
    await run.save()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
        base = f"/api/agent-groups/{world.group.id}/runs/{run.id}"
        endpoint = base + "/recap/actions/"
        assert (await client.post(endpoint + "judge")).status_code == 409
        first = await client.post(endpoint + "reviewer")
        again = await client.post(endpoint + "reviewer")
        assert first.status_code == 200 and first.json() == again.json()
        unauthed = await client.post(base + "/lessons", json={"hypothesis": "test", "candidate_source": CODE})
        assert unauthed.status_code == 401
        calls = []

        async def only(role, route, data):
            calls.append((role, data["role"]))
            return {"finding": "Unknown", "verification_needed": "Inspect timestamps"}, {}

        monkeypatch.setattr(contract, "invoke", only)
        await service.sweep_work()
        await service.sweep_work()
        result = (await client.get(base)).json()["data"]["action_runs"]
        assert calls == [("follow_up", "reviewer")]
        assert result == [
            {
                "role": "reviewer",
                "status": "COMPLETE",
                "result": {
                    "unverified": {"finding": "Unknown", "verification_needed": "Inspect timestamps"},
                    "audit": {},
                },
            }
        ]


@pytest.mark.integration
async def test_public_ccxt_exchange():
    import os

    exchange = os.getenv("QUANTAGENT_TEST_PUBLIC_EXCHANGE")
    if not exchange:
        pytest.skip("Configure a reachable public CCXT spot exchange.")
    candles = await service.pull_public({"exchange": exchange, "symbol": "ETH_USDT", "timeframe": "1h"})
    assert len(candles) >= 2 and all(row.time + HOUR <= service.now() for row in candles)


@pytest.mark.parametrize("scenario,verdict,has_proposal", [
    ("clear", "SUBMIT", True), ("disputed", "DEFER", False), ("no_proposal", "DEFER", False),
    ("bad_reference", None, False), ("expired", "DEFER", False),
])
async def test_group_research_without_bot_or_strategy(world, monkeypatch, scenario, verdict, has_proposal):
    from quantagent.models import AgentGroupResearch, LiveOrderIntent
    from quantagent.services import agent_group_research as research

    # Keep configured roles but remove all legacy Bot and strategy prerequisites.
    await world.strategy.delete()
    await world.bot.delete()
    source = await MarketDataSource.create(name="Research feed", provider="mock", mock_scenario="range_chop", seed=42, config={"symbol": "ETH_USDT"})
    clock = datetime.now(timezone.utc).replace(minute=20, second=0, microsecond=0)
    monkeypatch.setattr(research, "now", lambda: clock)
    calls = []

    async def model(role, route, payload):
        calls.append(role)
        current = await AgentGroupResearch.get(group_id=world.group.id, status="ANALYZING")
        assert current.context["preparation"]["status"] == "OK"
        assert current.stages[role.removeprefix("direct_")]["status"] == "RUNNING"
        assert current.stages[role.removeprefix("direct_")]["started_at"]
        assert payload["source"]["symbol"] == "ETH_USDT"
        assert "backtest" not in payload["evidence"] and "mode" not in payload
        assert len(payload["evidence"]["market"]) == 60
        assert datetime.fromisoformat(payload["evidence"]["market"][-1][0]) + timedelta(minutes=5) <= datetime.fromisoformat(payload["as_of"])
        values = {
            "direct_researcher": {"hypothesis": "downtrend", "invalidation": "recovery", "methods_used": "trend",
                                  "proposal": None if scenario == "no_proposal" else {"action": "SELL", "valid_minutes": 5, "rationale": "lower lows"}},
            "direct_reviewer": {"verdict": "UNRESOLVED" if scenario == "disputed" else "CLEAR", "objection": "checked"},
            "direct_judge": {"verdict": "SUBMIT", "reason": "reviewed"},
        }
        return contract.CONTRACTS[role].model_validate({**values[role], "evidence": ["invented" if scenario == "bad_reference" else "market"]}).model_dump(), {"provider": "fixture", "model": "fixture"}

    monkeypatch.setattr(contract, "invoke", model)
    path = f"/api/agent-groups/{world.group.id}/research"
    other = await AgentGroup.create(name="Other research group", roles=world.group.roles)
    payload = {"symbol": "eth/usdt", "data_source_id": str(source.id), "timeframe": "5m", "objective": "Check the trend."}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
        response = await client.post(path, json=payload)
        assert response.status_code == 202, response.text
        row = response.json()["data"]
        assert row["status"] == "QUEUED"
        assert (await client.post(path, json=payload)).status_code == 409
        assert (await client.get(f"/api/agent-groups/{other.id}/research/{row['id']}")).status_code == 404
        if scenario == "expired":
            clock += timedelta(minutes=10)
        await service.sweep_work()
        await service.sweep_work()  # A claimed record does not invoke models again.
        detail = (await client.get(f"{path}/{row['id']}")).json()["data"]
        assert detail["status"] == ("FAILED" if scenario == "bad_reference" else "COMPLETED")
        assert detail["verdict"] == verdict
        assert "routing" not in detail and "endpoint_hash" not in str(detail)
        assert detail["runtime"] == "model_api"
        assert detail["preparation"]["status"] == "OK" and len(detail["market"]) == 60
        assert detail["stages"]["researcher"]["finished_at"]
        assert bool(detail["result"].get("proposal")) == has_proposal
        if has_proposal:
            assert detail["result"]["proposal"]["action"] == "SELL"
        if scenario == "bad_reference":
            assert calls == ["direct_researcher"]
            assert detail["reason"] == "INVALID_EVIDENCE_REFERENCE"
            assert detail["stages"]["researcher"]["status"] == "FAILED"
            assert "reviewer" not in detail["stages"]
        else:
            assert calls == ["direct_researcher", "direct_reviewer", "direct_judge"]
        assert (await client.get(path)).json()["data"][0]["id"] == row["id"]
        assert (await client.delete(f"/api/agent-groups/{world.group.id}")).status_code == 409
        assert await AgentGroupResearch.all().count() == 1
        assert not await TradeLog.exists()
        assert not await BotPaperLedgerEntry.exists()
        assert not await LiveOrderIntent.exists()


async def test_public_research_catalog_and_submission(world, monkeypatch):
    from quantagent.models import AgentGroupResearch
    from quantagent.services import research_markets

    events = []

    class SpotExchange:
        def __init__(self, options):
            events.append(options)
            self.has = {"fetchOHLCV": True}
            self.timeframes = {key: key for key in ("5m", "1h", "12h", "1d", "1w", "1M")}

        async def load_markets(self):
            events.append("load")
            return {
                "ETH/USDT": {"spot": True, "active": True},
                "BTC/USDC": {"spot": True},
                "ETH/USDT:USDT": {"spot": False},
                "OLD/USDT": {"spot": True, "active": False},
                **{f"COIN{i:02d}/USDT": {"spot": True} for i in range(65)},
            }

        async def close(self):
            events.append("close")

    monkeypatch.setattr(research_markets.ccxt, "gate", SpotExchange)
    monkeypatch.setattr(research_markets, "_cache", {})
    monkeypatch.setattr(research_markets, "_locks", {})
    source = await MarketDataSource.create(name="Public Gate", provider="ccxt", exchange="gate")
    path = f"/api/data-sources/{source.id}/markets"
    research = f"/api/agent-groups/{world.group.id}/research"
    params = {"symbol": "ETH/USDT", "data_source_id": str(source.id)}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
        first = (await client.get(path)).json()["data"]
        assert len(first["symbols"]) == 60 and first["more"] and first["symbols"][0] == "ETH/USDT"
        filtered = (await client.get(path, params={"q": "eTh_usDt"})).json()["data"]
        assert filtered == {"symbols": ["ETH/USDT"], "timeframes": ["5m", "1h", "12h", "1d"], "more": False}
        assert (await client.post(research, json={**params, "symbol": "OLD/USDT"})).status_code == 422
        assert (await client.post(research, json={**params, "timeframe": "3m"})).status_code == 422
        assert not await AgentGroupResearch.all().exists()
        response = await client.post(research, json={**params, "timeframe": "5m"})
        assert response.status_code == 202, response.text
        assert response.json()["data"]["source"]["timeframe"] == "5m"
        source.enabled = False
        await source.save()
        assert (await client.get(path)).status_code == 404
        assert (await client.post(research, json=params)).status_code == 422
    assert events[1:] == ["load", "close"]
    assert events[0]["options"]["defaultType"] == "spot" and "apiKey" not in events[0]


async def test_market_catalog_failure_is_retryable(world, monkeypatch):
    from quantagent.services import research_markets

    closed = []

    class OfflineExchange:
        has = {"fetchOHLCV": True}

        async def load_markets(self):
            raise research_markets.ccxt.NetworkError("fixture host unavailable")

        async def close(self):
            closed.append(True)

    monkeypatch.setattr(research_markets, "public_spot_exchange", lambda _, **opts: OfflineExchange())
    monkeypatch.setattr(research_markets, "_cache", {})
    monkeypatch.setattr(research_markets, "_locks", {})
    source = await MarketDataSource.create(name="Offline Gate", provider="ccxt", exchange="gate")
    path = f"/api/data-sources/{source.id}/markets"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
        for _ in range(2):
            response = await client.get(path)
            assert response.status_code == 503
            assert "请重试" in response.json()["detail"] and "fixture" not in response.text
    assert closed == [True, True]


async def test_source_management_preserves_default_with_multiple_profiles(db):
    mock = await MarketDataSource.create(name="Custom default", provider="mock", mock_scenario="clean_macd_long", is_default=True)
    data = {"name": "Other profile", "provider": "mock", "mock_scenario": "clean_macd_long", "config": {"symbol": "BTC_USDT"}}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
        base = "/api/data-sources"
        options = (await client.get(f"{base}/options")).json()["data"]
        assert "gate" in options["exchanges"] and options["mock_scenarios"]
        added = (await client.post(base, json=data)).json()["data"]
        assert not added["is_default"]
        assert (await client.post(base, json=data)).status_code == 409
        assert (await client.post(base, json={**data, "provider": "ccxt", "exchange": "bad exchange"})).status_code == 422
        markets = (await client.get(f"{base}/{added['id']}/markets")).json()["data"]
        assert markets["symbols"] == ["BTC/USDT"] and {"1m", "30m", "8h", "1d"}.issubset(markets["timeframes"])
        assert (await client.put(f"{base}/{added['id']}", json={**data, "enabled": False})).status_code == 200
        assert (await client.get(f"{base}/{added['id']}/markets")).status_code == 404
        listed = (await client.get(base)).json()["data"]
        assert [item["id"] for item in listed if item["is_default"]] == [str(mock.id)]


async def test_group_architecture_is_a_preference_not_a_runtime_switch(world):
    existing_research = await AgentGroupResearch.create(group=world.group, status="ANALYZING", as_of=BAR,
                                                        context={"routing": "existing-model-api"})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
        base = "/api/agent-groups"
        url = f"{base}/{world.group.id}"
        options = (await client.get(f"{base}/architecture-options")).json()["data"]
        assert [(item["id"], item["status"]) for item in options] == [("dsh", "pending_worker")]
        config = {"name": world.group.name, "roles": world.group.roles}
        for identifier in ("claude-code", "openclaw", "custom-declared", ""):
            response = await client.put(url, json={**config, "architecture_id": identifier})
            assert response.status_code == 422
        selected = await client.put(url, json={**config, "architecture_id": "dsh"})
        assert selected.json()["data"]["architecture_id"] == "dsh"
        unchanged = await client.put(url, json=config)
        assert unchanged.json()["data"]["architecture_id"] == "dsh"
        groups = (await client.get(base)).json()["data"]
        assert groups[0]["architecture_id"] == "dsh"
        removed = await client.put(url, json={**config, "architecture_id": None})
        assert removed.json()["data"]["architecture_id"] is None
        await existing_research.refresh_from_db()
        assert existing_research.status == "ANALYZING"
        assert existing_research.context == {"routing": "existing-model-api"}


async def test_group_conversation_scopes_latest_real_events_and_excludes_internal_input(world):
    from uuid import uuid4

    from quantagent.services.agent_group_conversations import record_conversation_event
    from quantagent.services.deepseek_harness import HarnessEvent, Role, role_session_id

    other = await AgentGroup.create(name="other conversation", roles=world.group.roles)
    first, latest = uuid4(), uuid4()
    session = role_session_id(world.group.id, Role.RESEARCHER)
    base = f"/api/agent-groups/{world.group.id}/conversation"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
        assert (await client.get(base)).json()["data"] == {"meeting_id": None, "events": [], "truncated": False}
        await record_conversation_event(world.group.id, first, HarnessEvent("assistant/message", session, {"text": "earlier"}))
        await record_conversation_event(world.group.id, latest, HarnessEvent("user/message", session, {"text": "internal task"}))
        await record_conversation_event(world.group.id, latest, HarnessEvent("tool/call", session,
                                                                            {"name": "read", "arguments": "internal path", "callId": "call-1"}))
        await record_conversation_event(world.group.id, latest, HarnessEvent("tool/result", session,
                                                                            {"text": "observed", "failed": False, "toolCallId": "call-1"}))
        await record_conversation_event(world.group.id, latest, HarnessEvent("assistant/message", session,
                                                                            {"text": "public reply", "private": "ignore"}))
        await record_conversation_event(world.group.id, latest, HarnessEvent("assistant/message",
            role_session_id(other.id, Role.REVIEWER), {"text": "cross-group should not appear"}))
        projected = (await client.get(base)).json()["data"]
        assert projected["meeting_id"] == str(latest)
        assert [(item["role"], item["kind"], item["data"]) for item in projected["events"]] == [
            ("researcher", "tool_call", {"name": "read", "call_id": "call-1"}),
            ("researcher", "tool_result", {"text": "observed", "failed": False, "call_id": "call-1"}),
            ("researcher", "message", {"text": "public reply"}),
        ]
        assert (await client.get(f"/api/agent-groups/{other.id}/conversation")).json()["data"]["events"] == []


async def test_role_timeline_keeps_research_and_chat_during_independent_review(world, monkeypatch):
    from quantagent.models import AgentGroupConversationEvent
    from quantagent.services import agent_group_conversations as conversations
    from quantagent.services.agent_group_chat import live_chat
    from quantagent.services.deepseek_harness import Role

    monkeypatch.setattr(conversations, "TIMELINE_PAGE_SIZE", 2)
    group = world.group.id
    other = await AgentGroup.create(name="Another timeline", roles=world.group.roles)

    async def work(kind, status):
        return await AgentGroupResearch.create(group_id=group, runtime="dsh", status=status,
                                               work_kind=kind, as_of=datetime.now(timezone.utc), context={"kind": kind})

    async def event(item, role, kind, data, group_id=group):
        return await AgentGroupConversationEvent.create(group_id=group_id, meeting_id=item.id, role=role.value,
                                                        kind=kind, data=data)

    study = await work("study", "COMPLETED")
    old = await event(study, Role.RESEARCHER, "message", {"text": "research evidence"})
    await event(study, Role.RESEARCHER, "model_request", {"requested_max_tokens": 32768, "output_tokens": 41,
                "reasoning_tokens": 32, "stop_reason": "stop", "elapsed_ms": 318, "index": 1, "outcome": "forwarded"})
    chat = await work("chat", "COMPLETED")
    await event(chat, Role.RESEARCHER, "user_message", {"text": "user question", "status": "accepted"})
    review = await work("review", "ANALYZING")
    await event(review, Role.REVIEWER, "status", {"status": "running"})
    await event(review, Role.RESEARCHER, "message", {"text": "different group"}, group_id=other.id)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
        url = f"/api/agent-groups/{group}"
        async with live_chat(group, study.id, Role.RESEARCHER):
            summary = (await client.get(f"{url}/conversation?summary_only=true")).json()["data"]
            assert summary["meeting_id"] == str(review.id) and not summary["events"]
            first = (await client.get(f"{url}/timeline/researcher")).json()["data"]
            assert first["live"] == {"work_id": str(study.id), "state": "waiting"}
            assert [e["work_id"] for e in first["events"]] == [str(study.id), str(chat.id)]
            assert first["events"][0]["data"]["elapsed_ms"] == 318 and first["events"][1]["data"]["status"] == "answered"
            assert first["works"][str(study.id)]["kind"] == "study"
            older = (await client.get(f"{url}/timeline/researcher", params={"before": first["older_before"]})).json()["data"]
            assert [int(e["id"]) for e in older["events"]] == [old.id] and older["older_before"] is None
            scoped = (await client.get(f"{url}/timeline/researcher", params={"work": str(study.id)})).json()["data"]
            assert [e["kind"] for e in scoped["events"]] == ["message", "model_request"]
            reviewer = (await client.get(f"{url}/timeline/reviewer")).json()["data"]
            assert [e["work_id"] for e in reviewer["events"]] == [str(review.id)]
            scoped = (await client.get(f"{url}/timeline/researcher", params={"work": str(review.id)})).json()["data"]
            assert scoped["events"] == [] and scoped["live"] is None


async def test_dsh_meeting_schedule_authored_config_and_one_enqueue_per_closed_bar(world, monkeypatch):
    from quantagent.services import agent_group_dsh as dsh

    monkeypatch.setenv("QUANTAGENT_DSH_MEETINGS", "true")
    monkeypatch.setattr(dsh.sandbox, "load_destination", async_value(None))
    original_save = AgentGroupResearch.save

    async def save_with_utc(self, **kwargs):
        # The production ORM strips the offset in the constructor with use_tz=False.
        assert self.as_of.tzinfo is timezone.utc
        return await original_save(self, **kwargs)

    monkeypatch.setenv("USE_TZ", "False")
    monkeypatch.setattr(AgentGroupResearch, "save", save_with_utc)
    source = await MarketDataSource.create(name="Meeting feed", provider="mock", mock_scenario="range_chop",
                                            seed=42, config={"symbol": "ETH_USDT"})
    current = BAR + HOUR - timedelta(seconds=20)
    monkeypatch.setattr(dsh.research, "now", lambda: current)
    await AgentGroup.filter(id=world.group.id).update(architecture_id="dsh")
    url = f"/api/agent-groups/{world.group.id}"
    payload = {"data_source_id": str(source.id), "symbol": "ETH/USDT", "timeframe": "1h", "objective": "Judge momentum", "mode": "scheduled_research"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
        assert (await client.put(f"{url}/meeting-settings", json=payload)).status_code == 200
        await dsh.enqueue_closed_meetings()
        assert not await AgentGroupResearch.all().exists()
        current = BAR + HOUR + timedelta(seconds=18)
        await dsh.enqueue_closed_meetings()
        await dsh.enqueue_closed_meetings()
        queued = await AgentGroupResearch.get(group_id=world.group.id)
        assert contract.utc(queued.as_of) == BAR + HOUR and queued.runtime == "dsh"
        public = (await client.get(f"{url}/conversation")).json()["data"]["meeting"]
        assert public["status"] == "QUEUED"
        assert datetime.fromisoformat(public["as_of"].replace("Z", "+00:00")) == BAR + HOUR
        assert (await client.post(f"{url}/research", json={k: v for k, v in payload.items() if k != "mode"})).status_code == 409
        assert (await client.put(f"{url}/meeting-settings", content="null", headers={"Content-Type": "application/json"})).status_code == 200
        current = BAR + HOUR * 2 + timedelta(seconds=20)
        await dsh.enqueue_closed_meetings()
        assert await AgentGroupResearch.all().count() == 1


@pytest.mark.parametrize("failure", [None, "invalid_reference", "rate_limited", "review_output_limit"])
async def test_dsh_blind_barrier_role_handoff_and_no_execution(world, monkeypatch, failure):
    import asyncio
    import json
    from contextlib import asynccontextmanager

    from quantagent.services import agent_group_chat as chat
    from quantagent.services import agent_group_dsh as dsh
    from quantagent.services.deepseek_harness import HarnessEvent, Role, role_session_id

    source = await MarketDataSource.create(name="Meeting feed", provider="mock", mock_scenario="range_chop",
                                            seed=42, config={"symbol": "ETH_USDT"})
    config = {"enabled": True, "starts_at": BAR.isoformat(), "data_source_id": str(source.id),
              "symbol": "ETH_USDT", "timeframe": "1h", "objective": ""}
    await AgentGroup.filter(id=world.group.id).update(architecture_id="dsh", meeting_config=config)
    monkeypatch.setenv("QUANTAGENT_DSH_MEETINGS", "true")
    monkeypatch.setattr(dsh, "retry_delay", async_value(None))
    monkeypatch.setattr(chat, "CHAT_WINDOW", 0)
    monkeypatch.setattr(dsh.sandbox, "load_destination", async_value(None))
    monkeypatch.setattr(dsh.research, "now", lambda: BAR + HOUR + timedelta(seconds=25))
    monkeypatch.setattr(dsh.research, "news_context_for_bot", async_value({"events": []}))
    assertions = []
    researcher_assessed = asyncio.Event()
    waiting_for_followup = asyncio.Event()
    release_followup = asyncio.Event()
    message = "Which candle supports that judgment?"
    outputs = {
        Role.RESEARCHER: [{"hypothesis": "unique locked research", "invalidation": "break", "methods_used": "test",
                           "evidence": ["market"], "proposal": {"action": "BUY", "valid_minutes": 10, "rationale": "fixture"}}],
        Role.REVIEWER: [{"action": "SELL", "reason": "locked disagreement", "evidence": ["market"]},
                        {"disposition": "REVISE", "action": "BUY", "reason": "fixture revised", "evidence": ["market"]}],
        Role.JUDGE: [{"verdict": "SUBMIT", "reason": "fixture", "evidence": ["market"]}],
    }

    @asynccontextmanager
    async def run(group_id, role, route, system, evidence):
        assert "unique locked research" not in json.dumps(evidence)
        assert route["model"] == "chosen-by-user"
        prompts = []
        sid = role_session_id(group_id, role)
        events = asyncio.Queue()

        class Harness:
            async def prompt(self, sent_role, text):
                assert sent_role == role
                prompts.append(text)
                idx = len(prompts) - 1
                if role == Role.RESEARCHER and idx == 0:
                    url = f"/api/agent-groups/{group_id}/conversation/{meeting.id}"
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
                        assert (await client.post(f"{url}/judge/messages", json={"text": message})).status_code == 409
                        assert (await client.post(f"{url}/researcher/messages", json={"text": "  "})).status_code == 422
                        res = await client.post(f"{url}/researcher/messages", json={"text": message})
                        assert res.status_code == 202
                        assert (await client.post(f"{url}/researcher/messages", json={"text": "duplicate"})).status_code == 409
                if role == Role.RESEARCHER and idx == 1:
                    assert researcher_assessed.is_set() and message in text
                    waiting_for_followup.set()
                    await asyncio.wait_for(release_followup.wait(), 3)
                    events.put_nowait(HarnessEvent("assistant/message", sid, {"text": "Operator follow-up reply"}))
                    events.put_nowait(HarnessEvent("turn/end", sid, {"reason": "completed"}))
                    return
                if text.startswith("Your previous attempt"):
                    if failure == "rate_limited" and role == Role.JUDGE:
                        self.model_failure = "DSH_MODEL_RATE_LIMITED"
                        events.put_nowait(HarnessEvent("turn/end", sid, {"reason": "error", "error_code": "SERVER", "turn": 0}))
                    else:
                        assert failure == "invalid_reference" and role == Role.REVIEWER and 'Include "market"' in text
                        events.put_nowait(HarnessEvent("assistant/message", sid, {"text": json.dumps({
                            **outputs[role][0], "evidence": ["wrong again"]})}))
                        events.put_nowait(HarnessEvent("turn/end", sid, {"reason": "completed"}))
                    return
                assert message not in text
                if role == Role.REVIEWER and idx == 0:
                    await asyncio.wait_for(researcher_assessed.wait(), 3)
                    assert "unique locked research" not in text
                elif role == Role.JUDGE or idx == 1:
                    assert "unique locked research" in text and "locked disagreement" in text
                instructions, schema_json, payload_json = text.rsplit("\n", 2)
                assert 'Copy keys verbatim from "evidence_keys"' in instructions
                assert '"evidence": ["market"]' in instructions
                field = json.loads(schema_json)["properties"]["evidence"]
                assert field["items"]["enum"] == json.loads(payload_json)["evidence_keys"] == ["market"]
                assert field["contains"] == {"const": "market"}
                assertions.append((role, idx))
                events.put_nowait(HarnessEvent("tool/call", sid, {"name": "read", "callId": "probe",
                    "arguments": json.dumps({"file_path": "/workspace/evidence.json"})}))
                events.put_nowait(HarnessEvent("tool/result", sid, {"text": "fixture K line", "toolCallId": "probe"}))
                reply = outputs[role][idx]
                if failure == "invalid_reference" and role == Role.REVIEWER:
                    reply = {**reply, "evidence": ["The candles show rising lows."]}
                if failure == "rate_limited" and role == Role.JUDGE:
                    self.model_failure = "DSH_MODEL_RATE_LIMITED"
                    events.put_nowait(HarnessEvent("turn/end", sid, {"reason": "error", "error_code": "SERVER", "turn": 0}))
                    return
                if failure == "review_output_limit" and role == Role.REVIEWER and idx == 1:
                    events.put_nowait(HarnessEvent("turn/end", sid, {"reason": "max-tokens", "turn": idx}))
                    return
                events.put_nowait(HarnessEvent("assistant/message", sid, {"text": json.dumps(reply)}))
                events.put_nowait(HarnessEvent("turn/end", sid, {"reason": "completed"}))

            async def next_event(self):
                return await events.get()

            async def wait_idle(self, role, timeout):
                if role == Role.RESEARCHER and len(prompts) == 1:
                    researcher_assessed.set()

        yield Harness()

    monkeypatch.setattr(dsh.sandbox, "role_sandbox", run)
    await dsh.queue_group(await AgentGroup.get(id=world.group.id))
    meeting = await AgentGroupResearch.get(group_id=world.group.id)
    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(dsh.sweep_meetings())
        await asyncio.wait_for(waiting_for_followup.wait(), 3)
        async with asyncio.timeout(3):
            while meeting.status != "COMPLETED":
                await meeting.refresh_from_db()
                await asyncio.sleep(0.01)
        release_followup.set()
    assert meeting.status == "COMPLETED"
    assert not await TradeLog.all().exists() and not await AgentGroupRun.all().exists()
    if failure == "invalid_reference":
        assert meeting.result == {"verdict": "DEFER", "reason": "INSUFFICIENT_EVIDENCE", "proposal": None}
        assert meeting.stages["reviewer"]["reason"] == "INVALID_EVIDENCE_REFERENCE"
        assert Role.JUDGE not in meeting.stages
    elif failure == "rate_limited":
        assert meeting.result == {"verdict": "DEFER", "reason": "DSH_JUDGMENT_INCOMPLETE", "proposal": None}
        assert meeting.stages["judge"]["reason"] == "DSH_MODEL_RATE_LIMITED"
        assert meeting.stages["judge"]["diagnostic"] == {"end_kind": "error", "error_code": "SERVER", "turn": 0}
    elif failure == "review_output_limit":
        assert meeting.result == {"verdict": "DEFER", "reason": "DSH_REVIEW_INCOMPLETE", "proposal": None}
        assert meeting.stages["reviewer"]["reason"] == "DSH_TURN_FAILED"
        assert meeting.stages["reviewer"]["diagnostic"] == {"end_kind": "max-tokens", "turn": 1}
        assert Role.JUDGE not in meeting.stages
    else:
        assert assertions == [(Role.RESEARCHER, 0), (Role.REVIEWER, 0), (Role.REVIEWER, 1), (Role.JUDGE, 0)]
        assert meeting.stages["reviewer"]["initial"]["action"] == "SELL"
        assert meeting.stages["reviewer"]["output"]["disposition"] == "REVISE"
        assert meeting.result["proposal"]["action"] == "BUY"
    from quantagent.services.agent_group_conversations import latest_conversation
    public = await latest_conversation(world.group.id)
    assert public["meeting"]["status"] == "COMPLETED"
    assert public["meeting"]["stages"]["reviewer"]["initial_complete"] is (failure != "invalid_reference")
    if failure == "rate_limited":
        assert public["meeting"]["stages"]["judge"] == {
            "status": "FAILED", "reason": "DSH_MODEL_RATE_LIMITED", "initial_complete": False,
            "diagnostic": {"end_kind": "error", "error_code": "SERVER", "turn": 0},
        }
    if failure == "review_output_limit":
        assert public["meeting"]["stages"]["reviewer"] == {
            "status": "FAILED", "reason": "DSH_TURN_FAILED", "initial_complete": True,
            "diagnostic": {"end_kind": "max-tokens", "turn": 1},
        }
    assert all(event["kind"] != "turn/end" for event in public["events"])
    assert any(event["kind"] == "tool_result" for event in public["events"])
    assert {event["role"] for event in public["events"] if event["kind"] == "user_message"} == {"researcher"}
    assert any(event["data"] == {"text": message, "status": "answered"} for event in public["events"])
    assert any(event["data"].get("text") == "Operator follow-up reply" for event in public["events"])
    assert "chat_states" not in public


@pytest.mark.parametrize("review_case", ["inline", "long_candidate", "oversize_prompt"])
async def test_event_dsh_bootstrap_observation_and_frozen_review(world, monkeypatch, review_case):
    """Observation alone stays in the researcher role; a reviewed document stays frozen."""
    import json
    from contextlib import asynccontextmanager

    from quantagent.models import AgentGroupWorkspaceRevision as Revision
    from quantagent.services import agent_group_dsh as dsh, agent_group_work as work
    from quantagent.services.agent_group_contract import GroupError
    from quantagent.services.deepseek_harness import Role

    monkeypatch.setenv("QUANTAGENT_DSH_MEETINGS", "true")
    source = await MarketDataSource.create(name="Event feed", provider="mock", mock_scenario="range_chop",
                                            seed=42, config={"symbol": "ETH_USDT"})
    current = BAR + HOUR + timedelta(seconds=20)
    monkeypatch.setattr(dsh.research, "now", lambda: current)
    monkeypatch.setattr(dsh.research, "news_context_for_bot", async_value({"events": []}))
    config = {"enabled": True, "mode": "event", "starts_at": BAR.isoformat(), "data_source_id": str(source.id),
              "symbol": "ETH_USDT", "timeframe": "1h", "objective": "private operator hint"}
    group = world.group
    group.architecture_id, group.meeting_config = "dsh", config
    await group.save()
    prior = await Revision.create(group=group, document_id=group.id, revision=1, work_id=group.id,
                                   kind="note", title="existing", body="prior knowledge", author="researcher")
    monkeypatch.setattr(dsh, "retry_delay", async_value(None))
    bootstrap_prompts = []
    seen = []
    watch = {"kind": "price_cross", "direction": "above", "price": 100}
    proposal_id = None
    news_key = "news:archive:fixture"
    news_item = {"key": news_key, "headline": "newly collected news evidence", "provider": "archive"}
    uncited_item = {"key": "news:archive:uncited", "headline": "uncited item", "provider": "archive"}

    async def search_news(source, args, *, evidence_at, archived_only, snapshots):
        assert source["provider"] == "mock" and archived_only
        assert evidence_at == current and not snapshots
        return {"status": "available", "items": [news_item, uncited_item]}

    from quantagent.services import agent_group_workspace
    monkeypatch.setattr(agent_group_workspace, "search_news", search_news)

    body = "frozen" if review_case != "long_candidate" else ("frozen page\n" * 1_100).strip()

    @asynccontextmanager
    async def role_sandbox(group_id, role, route, system, evidence, *, tools, activity, review_handoff=None):
        seen.append(role.value)
        if role == Role.REVIEWER:
            assert "private operator hint" not in json.dumps(evidence) + system
            assert news_key not in json.dumps(evidence) + system
        if role == Role.JUDGE:
            assert evidence["evidence"][news_key] == news_item
            assert uncited_item["key"] not in evidence["evidence"]
        if role == Role.JUDGE or tools.phase == "revealed":
            assert review_handoff["candidate"]["artifact"]["body"] == body
            assert review_handoff["frozen_evidence_manifest"] == tools.row.context["evidence_manifest"]
        else:
            assert review_handoff is None
        yield SimpleNamespace(model_failure=None, tools=tools)

    async def turn(harness, row, role, text, *, activity):
        nonlocal proposal_id
        tools = harness.tools
        finding = {"hypothesis": "observed", "invalidation": "break", "methods_used": "test", "evidence": ["market"]}
        if role == Role.RESEARCHER:
            if row.context["kind"] == "bootstrap":
                bootstrap_prompts.append(text)
                if len(bootstrap_prompts) == 1:
                    return json.dumps(dict(finding, proposal=None)), {work.sandbox.EVIDENCE}, []
                if len(bootstrap_prompts) == 2:
                    assert "Call qa_watch successfully" in text
                    await tools.call("qa_watch", {"rules": [watch]})
                    return '{"hypothesis": "not enough"}', {work.sandbox.EVIDENCE}, []
                assert "JSON validation failed" in text and tools.watch_update == [watch]
                assert (await AgentGroup.get(id=group.id)).watch_state["rules"] == []
                return "观察如下。\n```json\n" + json.dumps(dict(finding, proposal=None)) + "\n```", set(), []
            elif row.context.get("trigger") == "automation":
                assert row.context["triggers"][0]["rule"]["kind"] == "price_cross"
                reply = dict(finding, proposal=None)
            elif proposal_id is None:
                result = await tools.call("qa_news", {"operation": "query", "kind": "media",
                    "start_at": (row.as_of - HOUR).isoformat(), "end_at": row.as_of.isoformat()})
                assert result["items"][0]["key"] == news_key
                revision = await tools.call("qa_workspace", {"operation": "publish", "title": "distinct candidate", "body": body})
                proposal_id = revision["id"]
                reply = dict(finding, evidence=["market", "news:invented"], proposal={"kind": "document", "revision_id": proposal_id})
            else:
                assert "exact supplied evidence keys" in text
                reply = dict(finding, evidence=["market", news_key], proposal={"kind": "document", "revision_id": proposal_id})
        elif role == Role.REVIEWER and tools.phase == "blind":
            assert not any(value in text for value in ("distinct candidate", "private operator hint", "manual user topic"))
            assert news_key not in text and news_item["headline"] not in text
            with pytest.raises(GroupError, match="NEWS_TOOL_NOT_ALLOWED"):
                await tools.call("qa_news", {"kind": "media"})
            assert [item["id"] for item in await tools.call("qa_workspace", {"operation": "search"})] == [prior.id]
            with pytest.raises(GroupError, match="WORKSPACE_NOT_FOUND"):
                await tools.call("qa_workspace", {"operation": "read", "id": proposal_id})
            with pytest.raises(GroupError, match="WORKSPACE_BLIND_READ_ONLY"):
                await tools.call("qa_workspace", {"operation": "publish", "title": "hidden", "body": "bad"})
            reply = {"action": "BUY", "reason": "initial", "evidence": ["market"]}
        elif role == Role.REVIEWER:
            assert (await AgentGroupResearch.get(id=row.id)).stages["reviewer"]["initial"]["reason"] == "initial"
            assert review_case != "oversize_prompt", "QA should block before contacting DSH"
            assert ("distinct candidate" in text) == (review_case == "inline")
            prompt = json.loads(text.splitlines()[-1])
            assert "frozen_evidence_manifest" not in prompt and "cited_news" not in prompt
            assert prompt["frozen_evidence_reference"]["manifest_hash"] == row.context["evidence_manifest"]["manifest_hash"]
            assert await tools.call("qa_news", {"operation": "read", "key": news_key}) == news_item
            with pytest.raises(GroupError, match="NEWS_TOOL_NOT_ALLOWED"):
                await tools.call("qa_news", {"kind": "media"})
            reply = {"action": "BUY", "disposition": "MAINTAIN", "verdict": "CLEAR", "reason": "checked", "evidence": ["market", news_key]}
        else:
            if review_case == "inline":
                assert '"body": "frozen"' in text and "initial" in text and "checked" in text
            else:
                assert "Before answering, use read on /workspace/review.json" in text
            reply = {"verdict": "SUBMIT", "reason": "verified", "evidence": ["market", news_key]}
        reads = {work.sandbox.EVIDENCE}
        if role == Role.JUDGE or tools.phase == "revealed":
            assert len(text) <= work.PROMPT_CHAR_LIMIT
            if review_case == "long_candidate":
                reads.add(work.sandbox.REVIEW_HANDOFF)
        return json.dumps(reply), reads, []

    monkeypatch.setattr(work.sandbox, "role_sandbox", role_sandbox)
    monkeypatch.setattr(dsh, "session_turn", turn)
    if review_case == "oversize_prompt":
        build_prompt = work.structured_prompt

        def oversized(*args, **kwargs):
            if kwargs.get("review_reference"):
                return "x" * 15_132, True
            return build_prompt(*args, **kwargs)

        monkeypatch.setattr(work, "structured_prompt", oversized)
    await dsh.enqueue_closed_meetings()
    await dsh.enqueue_closed_meetings()
    assert await AgentGroupResearch.all().count() == 1
    await dsh.sweep_meetings()
    after_bootstrap = await AgentGroup.get(id=group.id)
    assert after_bootstrap.watch_state["bootstrap"] == "completed" and after_bootstrap.watch_state["rules"] == [watch]
    from quantagent.models import AgentGroupConversationEvent
    retries = await AgentGroupConversationEvent.filter(group_id=group.id, kind="status").order_by("id").values_list("data", flat=True)
    assert [(item["attempt"], item["reason"]) for item in retries if item["status"] == "retrying"] == [
        (2, "WATCH_BOOTSTRAP_INCOMPLETE"), (3, "DSH_INVALID_REPLY")]
    await dsh.enqueue_closed_meetings()
    assert seen == ["researcher"] and await AgentGroupResearch.all().count() == 1

    def snapshot(cutoff, crosses):
        return [[(cutoff - HOUR * (3 - index)).isoformat(), 100, 120, 80, close, 5]
                for index, close in enumerate((90, 90, 110 if crosses else 90))], []

    current += HOUR
    monkeypatch.setattr(dsh.research, "snapshot", async_value(snapshot(dsh.closed_at(current, "1h"), False)))
    await dsh.enqueue_closed_meetings()
    assert await AgentGroupResearch.all().count() == 1  # A normal close does not open a meeting.
    current += HOUR
    monkeypatch.setattr(dsh.research, "snapshot", async_value(snapshot(dsh.closed_at(current, "1h"), True)))
    await dsh.enqueue_closed_meetings()
    await dsh.sweep_meetings()
    await dsh.enqueue_closed_meetings()
    assert await AgentGroupResearch.all().count() == 2 and seen == ["researcher", "researcher"]
    await AgentGroup.filter(id=group.id).update(meeting_config={**config, "enabled": False})
    study = await work.enqueue(group, "study", text="manual user topic")
    await dsh.sweep_meetings()
    study = await AgentGroupResearch.get(id=study.id)
    assert study.result["verdict"] == "REVIEW_REQUESTED"
    assert study.context["cited_news"] == {news_key: news_item}
    frozen = await Revision.get(id=proposal_id)
    await Revision.create(group=group, document_id=frozen.document_id, revision=2, work_id=study.id,
                          kind="note", title="unfrozen candidate", body="not the frozen body", author="researcher")
    await dsh.sweep_meetings()
    review = await AgentGroupResearch.get(id=study.result["review_id"])
    if review_case == "oversize_prompt":
        from quantagent.services.agent_activity import snapshot

        diagnostic = {"end_kind": "preflight", "stage": "reassessment", "prompt_chars": 15_132, "limit_chars": 12_000}
        assert review.status == "FAILED" and review.reason == "DSH_PROMPT_TOO_LONG"
        assert "judge" not in review.stages and review.stages["reviewer"]["diagnostic"] == diagnostic
        status_events = await AgentGroupConversationEvent.filter(meeting_id=review.id, kind="status").order_by("id")
        failed = next(event for event in status_events if event.data["status"] == "failed")
        assert failed.data["diagnostic"] == diagnostic and failed.data["initial_complete"]
        activity = next(item for item in snapshot()["items"] if item["target_id"] == str(review.id))
        assert activity["phase"] == "failed"
        assert activity["prompt_budget"] == {key: value for key, value in diagnostic.items() if key != "end_kind"}
        return
    assert review.status == "COMPLETED" and review.result["proposal"]["artifact"]["id"] == proposal_id
    assert review.context["cited_news"] == study.context["cited_news"]
    assert seen == ["researcher", "researcher", "researcher", "reviewer", "reviewer", "judge"]
    assert not await AgentGroupRun.all().exists() and not await TradeLog.all().exists()


async def test_dsh_issue5_market_replay_freezes_cited_windows_for_review(world, monkeypatch):
    import json
    from contextlib import asynccontextmanager
    from pathlib import Path

    from quantagent.services import agent_group_dsh as dsh, agent_group_work as work, market_research_query as market
    from quantagent.services import macro_research as macro, macro_sources
    from quantagent.services.deepseek_harness import Role
    from quantagent.services.agent_group_tool_errors import ToolRejection
    from tortoise.transactions import in_transaction

    fixture = json.loads((Path(__file__).parent / "fixtures/gate_spot_issue5.json").read_text(encoding="utf-8"))
    cutoff = datetime.fromisoformat(fixture["end_at"])
    source_row = await MarketDataSource.create(name="Gate replay", provider="ccxt", exchange="gate")
    group = world.group
    group.architecture_id = "dsh"
    group.meeting_config = {"enabled": False, "data_source_id": str(source_row.id), "symbol": "ETH_USDT", "timeframe": "1h"}
    await group.save()
    source = await work.source_for(group.meeting_config)
    monkeypatch.setenv("QUANTAGENT_DSH_MEETINGS", "true")
    monkeypatch.setattr(work.research, "snapshot", async_value(([bar[:6] for bar in fixture["bars"]["ETH/USDT"]], [])))
    market_reads, collected, macro_snapshots = [], {}, {}
    day = cutoff.date().isoformat()
    gate_event = macro_sources.gate_event({"event_date": day + "T00:00:00.000+0000", "event_time": "08:30 ET",
        "event_type": "CPI", "event_name": "CPI Report (October 2026 data)", "event_id": "test-cpi", "status": "upcoming"})
    await macro.store([gate_event], cutoff - HOUR)

    async def no_live(*args):
        pytest.fail("The workflow must not fetch for historical replay or review")

    monkeypatch.setattr(macro, "gate_calendar", no_live)
    monkeypatch.setattr(macro, "bls_calendar", no_live)

    async def public_candles(exchange, symbol, timeframe, start, end, count):
        assert (exchange, timeframe, end, count) == ("gate", "1h", cutoff, 25)
        market_reads.append(symbol)
        return [(datetime.fromisoformat(bar[0]), bar[1:6], bar[6]) for bar in fixture["bars"][symbol.replace("_", "/")]]

    monkeypatch.setattr(market, "public_candles", public_candles)

    @asynccontextmanager
    async def role_sandbox(group_id, role, route, system, evidence, *, tools, activity, review_handoff=None):
        if role == Role.REVIEWER:
            assert all(key not in json.dumps(evidence) for key in (collected | macro_snapshots))
        yield SimpleNamespace(model_failure=None, tools=tools)

    def metrics(snapshot):
        bars = snapshot["bars"]
        assert snapshot["units"]["quote_volume"] == "USDT" and snapshot["market_type"] == "spot"
        return round(100 * (bars[-1][4] / bars[-1][1] - 1), 2), round(bars[-1][6] / (sum(row[6] for row in bars[:-1]) / 24), 2)

    async def turn(harness, row, role, prompt, *, activity):
        tools = harness.tools
        if role == Role.RESEARCHER:
            assert "calculation formula" in prompt and "missing evidence" in prompt
            for symbol in fixture["bars"]:
                dataset = await tools.call("qa_market", {"operation": "query", "symbol": symbol, "timeframe": "1h",
                    "start_at": fixture["start_at"], "end_at": fixture["end_at"]})
                collected[dataset["key"]] = dataset
            macro_view = await tools.call("qa_macro", {"operation": "query", "mode": "as_of",
                                          "start_date": day, "end_date": day, "event_type": "CPI"})
            assert macro_view["events"][0]["status"] == "upcoming"
            macro_snapshots[macro_view["key"]] = macro_view
            note = await tools.call("qa_workspace", {"operation": "publish", "title": "Gate replay", "body": "Comparison"})
            output = {"hypothesis": "Both declined and ETH was weaker", "invalidation": "Missing bars",
                      "methods_used": "Gate spot, quote turnover divided by prior 24 hours mean",
                      "proposal": {"kind": "document", "revision_id": note["id"]}, "evidence": ["market", *collected, *macro_snapshots]}
        elif role == Role.REVIEWER and tools.phase == "blind":
            assert all(key not in prompt for key in (collected | macro_snapshots)) and "prior 24 hours mean" not in prompt
            with pytest.raises(ToolRejection, match="MARKET_TOOL_NOT_ALLOWED"):
                await tools.call("qa_market", {"operation": "read", "key": next(iter(collected))})
            with pytest.raises(ToolRejection, match="MACRO_TOOL_NOT_ALLOWED"):
                await tools.call("qa_macro", {"operation": "read", "key": next(iter(macro_snapshots))})
            output = {"action": "HOLD", "reason": "Initial review", "evidence": ["market"]}
        else:
            assert "prior 24 hours mean" in prompt and all(key in prompt for key in (collected | macro_snapshots))
            for key, original in macro_snapshots.items():
                assert await tools.call("qa_macro", {"operation": "read", "key": key}) == original
            results = {}
            for key, original in collected.items():
                snapshot = await tools.call("qa_market", {"operation": "read", "key": key})
                assert snapshot == original
                results[snapshot["symbol"]] = metrics(snapshot)
            assert results == {"ETH/USDT": (-4.46, 9.07), "BTC/USDT": (-2.13, 5.67)}
            output = {"verdict": "SUBMIT", "reason": "Recomputed", "evidence": ["market", *collected, *macro_snapshots]}
            if role == Role.REVIEWER:
                output.update(verdict="CLEAR", disposition="MAINTAIN", action="HOLD")
        return json.dumps(output), {work.sandbox.EVIDENCE}, []

    monkeypatch.setattr(work.sandbox, "role_sandbox", role_sandbox)
    monkeypatch.setattr(dsh, "session_turn", turn)
    async with in_transaction() as db:
        study = await work.create_work(group, "study", source, db=db, as_of=cutoff, trigger="operator")
    await dsh.sweep_meetings()
    study = await AgentGroupResearch.get(id=study.id)
    assert study.status == "COMPLETED" and study.context["cited_market"] == collected
    assert study.context["cited_macro"] == macro_snapshots
    await macro.store([{**gate_event, "status": "completed"}], cutoff + HOUR)
    await dsh.sweep_meetings()
    review = await AgentGroupResearch.get(id=study.result["review_id"])
    assert review.context["cited_market"] == collected and review.result["verdict"] == "SUBMIT"
    assert review.context["cited_macro"] == macro_snapshots
    assert market_reads == ["ETH_USDT", "BTC_USDT"]
    assert not await TradeLog.all().exists()


async def test_replay_news_does_not_leak_late_ingestion(db, monkeypatch):
    from quantagent.models.news import NewsEvent
    from quantagent.services import news_search

    cutoff = BAR + HOUR
    monkeypatch.setattr(news_search, "news_now", lambda: cutoff + HOUR)

    async def no_live_search(*args):
        pytest.fail("Replay must use the local archive")

    monkeypatch.setattr(news_search, "gate_search", no_live_search)
    for i, (symbol, published, ingested) in enumerate([
        ("ETH_USDT", BAR, BAR),
        ("ETH_USDT", BAR, cutoff + HOUR),
        ("ETH_USDT", cutoff + HOUR, BAR),
        ("BTC_USDT", BAR, BAR),
    ]):
        row = await NewsEvent.create(symbol=symbol, headline=f"Item {i}", source="fixture", published_at=published,
                                     raw_payload={"event_source_type": "media"})
        await NewsEvent.filter(id=row.id).update(created_at=ingested)
    result = await news_search.search_news({"symbol": "ETH_USDT"}, {"kind": "media", "start_at": BAR.isoformat(),
        "end_at": cutoff.isoformat()}, evidence_at=cutoff, archived_only=True)
    assert result["status"] == "available"
    assert [item["headline"] for item in result["items"]] == ["Item 0"]


async def test_dsh_role_message_persists_when_automatic_research_disabled(world, monkeypatch):
    from contextlib import asynccontextmanager
    from quantagent.services import agent_group_dsh as dsh
    from quantagent.services.deepseek_harness import Role

    monkeypatch.setenv("QUANTAGENT_DSH_MEETINGS", "true")
    await AgentGroup.filter(id=world.group.id).update(architecture_id="dsh")

    @asynccontextmanager
    async def role_sandbox(group_id, role, route, system, evidence, **kwargs):
        assert role == Role.JUDGE and evidence["evidence_version"] == 2 and evidence["evidence"] == {}
        yield SimpleNamespace(model_failure=None)

    async def turn(harness, row, role, text, **kwargs):
        assert "persist this question" in text
        return "reply from judge", set(), []

    monkeypatch.setattr(dsh.sandbox, "role_sandbox", role_sandbox)
    monkeypatch.setattr(dsh, "session_turn", turn)
    url = f"/api/agent-groups/{world.group.id}"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
        task = await client.post(f"{url}/roles/judge/messages", json={"text": "persist this question"})
        assert task.status_code == 202
        task_id = task.json()["data"]["id"]
        assert (await client.get(f"{url}/conversation")).json()["data"]["meeting_id"] is None
        queued = (await client.get(f"{url}/conversation?role=judge")).json()["data"]
        assert queued["meeting_id"] == task_id and queued["meeting"]["status"] == "QUEUED"
        await dsh.sweep_meetings()
        complete = (await client.get(f"{url}/conversation?work={task_id}")).json()["data"]
        assert complete["meeting"]["status"] == "COMPLETED"
        assert complete["meeting"]["result"]["reply"] == "reply from judge"
        another = await AgentGroup.create(name="Another", roles=world.group.roles)
        assert (await client.get(f"/api/agent-groups/{another.id}/conversation?work={task_id}")).status_code == 404


async def test_dsh_backtest_runs_saved_sdk_revision(world, monkeypatch):
    import json
    from quantagent.services.agent_activity import Activity
    from quantagent.services.agent_group_workspace import WorkTools
    from quantagent.models import AgentGroupWorkspaceRevision as Revision

    monkeypatch.setenv("QUANTAGENT_STRATEGY_ALLOW_LOCAL", "true")
    at = BAR + HOUR
    source = {**world.source, "data_source_id": "fixture"}
    row = await AgentGroupResearch.create(group=world.group, runtime="dsh", as_of=at,
        context={"kind": "study", "source": source, "evidence_at": at.isoformat()})
    activity = Activity("conversation", world.group.id, world.group.name, row.id, role="researcher")
    tools = WorkTools(row, "researcher", activity)
    saved = await tools.call("qa_strategy", {"operation": "publish", "title": "versioned code", "code": CODE})
    assert await tools.call("qa_strategy", {"operation": "publish", "title": "versioned code", "code": CODE}) == saved
    result = await tools.call("qa_backtest", {"id": saved["id"]})
    assert await tools.call("qa_backtest", {"id": saved["id"]}) == result
    assert result["status"] == "COMPLETED" and result["metrics"]["candles"] == 300
    record = await Revision.get(id=result["id"])
    assert record.provenance["strategy_revision_id"] == saved["id"]
    assert record.provenance["code_hash"] == saved["provenance"]["code_hash"] and record.provenance["candle_hash"]
    assert json.loads(record.body)["status"] == "COMPLETED" and record.revision == 2
    assert await BotStrategyVersion.all().count() == 1 and not await TradeLog.all().exists()


async def test_dsh_backtest_allows_one_retry_on_runner_failure(world, monkeypatch):
    from unittest.mock import AsyncMock

    from quantagent.services.agent_activity import Activity
    from quantagent.services.agent_group_tool_errors import ToolRejection
    from quantagent.services.agent_group_workspace import WorkTools

    at = BAR + HOUR
    row = await AgentGroupResearch.create(group=world.group, runtime="dsh", as_of=at,
        context={"kind": "study", "source": world.source, "evidence_at": at.isoformat()})
    tools = WorkTools(row, "researcher", Activity("conversation", world.group.id, world.group.name, row.id, role="researcher"))
    runner = AsyncMock(side_effect=[({"status": "ERROR"}, {}), ({"status": "ERROR"}, {})])
    monkeypatch.setattr(tools, "backtest", runner)
    one = await tools.call("qa_strategy", {"operation": "publish", "title": "first", "code": CODE})
    other = await tools.call("qa_strategy", {"operation": "publish", "title": "second", "code": CODE})
    assert (await tools.call("qa_backtest", {"id": one["id"]}))["status"] == "ERROR"
    with pytest.raises(ToolRejection, match="BACKTEST_NOT_AVAILABLE") as switched:
        await tools.call("qa_backtest", {"id": other["id"]})
    guidance = switched.value.guidance
    assert f"requested revision #{other['id']} was not run" in guidance
    assert f"same revision #{one['id']} may be retried once" in guidance
    assert "requires a new research task" in guidance
    assert (await tools.call("qa_backtest", {"id": one["id"]}))["status"] == "ERROR"
    with pytest.raises(ToolRejection, match="BACKTEST_NOT_AVAILABLE") as exhausted:
        await tools.call("qa_backtest", {"id": one["id"]})
    assert "already been used" in exhausted.value.guidance
    assert runner.await_count == 2


async def test_dsh_watch_news_uses_ingest_time_and_persistent_cursor(world, monkeypatch):
    from quantagent.models.news import NewsEvent, NewsProfile
    from quantagent.services import agent_group_dsh as dsh
    from quantagent.services.agent_group_contract import digest

    now = datetime.now(timezone.utc) + timedelta(seconds=5)
    start = now - timedelta(minutes=1)
    monkeypatch.setenv("QUANTAGENT_DSH_MEETINGS", "true")
    monkeypatch.setattr(dsh.research, "now", lambda: now)
    source = await MarketDataSource.create(name="News research feed", provider="mock", mock_scenario="range_chop",
                                            seed=42, config={"symbol": "ETH_USDT"})
    profile = await NewsProfile.create(name="News fixture profile", mode="real", provider="rss", is_default=True)
    settings = {"enabled": True, "mode": "event", "starts_at": start.isoformat(), "data_source_id": str(source.id),
                "symbol": "ETH_USDT", "timeframe": "1h", "objective": ""}
    await AgentGroup.filter(id=world.group.id).update(architecture_id="dsh", meeting_config=settings, watch_state={
        "epoch": digest(settings), "bootstrap": "completed", "close": dsh.closed_at(now, "1h").isoformat(),
        "news_at": start.isoformat(), "news_seen": [], "rules": [{"kind": "news_match", "keyword": "announcement"}],
    })
    foreign = await NewsEvent.create(profile=profile, symbol="BTC_USDT", headline="BTC Announcement", source="fixture",
                                     published_at=now - timedelta(minutes=25))
    event = await NewsEvent.create(profile=profile, symbol="ETH_USDT", headline="ETH Announcement", source="fixture",
                                    published_at=now - timedelta(minutes=25))
    await dsh.enqueue_closed_meetings()
    queued = await AgentGroupResearch.get(runtime="dsh", group_id=world.group.id)
    assert queued.context["triggers"] == [{"news_id": str(event.id), "rule": {"kind": "news_match", "keyword": "announcement"}}]
    assert str(foreign.id) not in str(queued.context["matched_news"])
    await AgentGroupResearch.filter(id=queued.id).update(status="COMPLETED")
    await dsh.enqueue_closed_meetings()
    assert await AgentGroupResearch.all().count() == 1


async def test_interrupted_workspace_job_records_a_terminal_revision(world):
    from quantagent.models import AgentGroupWorkspaceRevision as Revision
    from quantagent.services.agent_group_workspace import recover_backtests

    work = await AgentGroupResearch.create(group=world.group, runtime="dsh", status="FAILED", reason="WORKER_INTERRUPTED", as_of=BAR)
    job = await Revision.create(group=world.group, document_id=work.id, revision=1, work_id=work.id,
                                author="researcher", kind="backtest", title="Orphan", body='{"status":"RUNNING"}')
    await recover_backtests()
    await recover_backtests()
    assert await Revision.filter(document_id=job.document_id).count() == 2
    interrupted = await Revision.get(document_id=job.document_id, revision=2)
    assert interrupted.body == '{"status":"INTERRUPTED"}'


async def test_role_context_commands_preserve_history_and_prevent_old_reply_context(world):
    from quantagent.models import AgentGroupConversationEvent as Event
    from quantagent.services.agent_group_commands import chat_memory
    from quantagent.services.agent_runtime_config import MemoryPolicy
    from quantagent.services.deepseek_harness import Role

    await AgentGroup.filter(id=world.group.id).update(architecture_id="dsh")
    old = await AgentGroupResearch.create(group=world.group, runtime="dsh", status="COMPLETED", as_of=BAR)
    for role in (Role.RESEARCHER, Role.REVIEWER):
        await Event.create(group=world.group, meeting_id=old.id, role=role.value, kind="message", data={"text": "past"})
    url = f"/api/agent-groups/{world.group.id}"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://test") as client:
        commands = f"{url}/roles/researcher/commands"
        assert (await client.post(commands, json={"command": "context"})).json()["data"]["data"]["messages"] == 1
        assert (await client.post(commands, json={"command": "compare"})).status_code == 422
        assert (await client.post(f"{url}/roles/researcher/messages", json={"text": "/compact"})).status_code == 422
        assert (await client.post(commands, json={"command": "reset", "work_id": str(old.id)})).status_code == 200
        await Event.create(group=world.group, meeting_id=old.id, role="researcher", kind="message", data={"text": "new"})
        # The selected work cannot bypass the reset, even if it contains deliberately included post-enqueue messages.
        memory = await chat_memory(world.group.id, Role.RESEARCHER, MemoryPolicy(), before=BAR, reply_to=old.id)
        assert memory.payload == {"recent": [{"speaker": "agent", "text": "new"}]}
        other = await chat_memory(world.group.id, Role.REVIEWER, MemoryPolicy())
        assert other.payload == {"recent": [{"speaker": "agent", "text": "past"}]}
        events = (await client.get(f"{url}/timeline/researcher")).json()["data"]["events"]
        assert [event["data"]["text"] for event in events] == ["past", "new"]


async def test_role_compaction_commits_only_reducing_current_memory(world, monkeypatch):
    from quantagent.models import AgentGroupConversationEvent as Event
    from quantagent.services import agent_group_commands as commands
    from quantagent.services.agent_runtime_config import AgentRuntimeConfig
    from quantagent.services.deepseek_harness import Role

    role = Role.RESEARCHER
    await AgentGroup.filter(id=world.group.id).update(architecture_id="dsh")
    work = await AgentGroupResearch.create(group=world.group, runtime="dsh", status="COMPLETED", as_of=BAR)
    for index in range(7):
        await Event.create(group=world.group, meeting_id=work.id, role=role.value, kind="message",
                           data={"text": f"{index}: " + "source checked " * 18})
    runtime = AgentRuntimeConfig()
    monkeypatch.setattr(commands, "load_runtime_config", lambda: runtime)
    original = await commands.chat_memory(world.group.id, role, runtime.memory)

    async def invalid(*_, **__):
        raise contract.GroupError("CHAT_COMPACTION_INVALID")

    monkeypatch.setattr(commands.dsh_sandbox, "summarize_chat", invalid)
    with pytest.raises(contract.GroupError, match="CHAT_COMPACTION_INVALID"):
        await commands.mutate_context(world.group.id, role, "compact")
    assert (await commands.chat_memory(world.group.id, role, runtime.memory)).payload == original.payload

    async def summary(_, memory, *, max_bytes):
        assert len(memory["recent"]) == 3 and max_bytes > 100
        return "已核对资料来源，保留近期原文供核验。"

    monkeypatch.setattr(commands.dsh_sandbox, "summarize_chat", summary)
    result = await commands.mutate_context(world.group.id, role, "compact")
    compacted = await commands.chat_memory(world.group.id, role, runtime.memory)
    assert result == {"changed": True, "before": original.estimated_tokens, "after": compacted.estimated_tokens}
    assert compacted.summary and compacted.records == original.records[-4:]
    assert result["after"] < result["before"]

    async def concurrent_reset(*_, **__):
        await commands.mutate_context(world.group.id, role, "reset")
        return "This summary has become stale."

    monkeypatch.setattr(commands.dsh_sandbox, "summarize_chat", concurrent_reset)
    with pytest.raises(contract.GroupError, match="CHAT_CONTEXT_CHANGED"):
        await commands.mutate_context(world.group.id, role, "compact")
    assert (await commands.chat_memory(world.group.id, role, runtime.memory)).payload == {"recent": []}


async def test_read_only_commands_report_available_records_during_research(world):
    from quantagent.models import AgentGroupConversationEvent as Event
    from quantagent.services.agent_group_commands import run_command
    from quantagent.services.agent_group_conversations import record_conversation_event
    from quantagent.services.deepseek_harness import HarnessEvent, Role, role_session_id

    group, role = world.group, Role.RESEARCHER
    await AgentGroup.filter(id=group.id).update(architecture_id="dsh")
    work = await AgentGroupResearch.create(group=group, runtime="dsh", work_kind="study", status="ANALYZING", as_of=BAR,
        stages={role.value: {"status": "RUNNING", "initial": {"evidence": ["market"]}}},
        context={"evidence_manifest": {"entries": [{"scope": "supplied", "key": "market"}]}})
    session = role_session_id(group.id, role)

    async def trace(method, **data):
        await record_conversation_event(group.id, work.id, HarnessEvent(method, session, data))

    await trace("tool/call", callId="one", name="read", arguments='{"file_path":"/workspace/evidence.json"}')
    await trace("tool/result", toolCallId="one", text="file slice", failed=False)
    await trace("tool/call", callId="two", name="qa_market", arguments='{"operation":"read","key":"market:archive"}')
    await trace("tool/result", toolCallId="two", text="rejection", failed=True)
    await trace("tool/call", callId="three", name="qa_news", arguments='{"operation":"read","key":"news:archive"}')
    await trace("tool/result", toolCallId="three", text="record", failed=False)
    assert await run_command(group.id, role, "evidence", work.id) == {
        "file_read": True, "read_keys": ["news:archive"], "references": ["market"], "keys": ["market"], "has_manifest": True,
    }
    await Event.create(group=group, meeting_id=work.id, role=role.value, kind="model_request",
        data={"input_tokens": 1200, "regular_limit": 60, "regular_calls": 3,
              "runtime_config": {"context": {"context_window": 128000}}})
    context = await run_command(group.id, role, "context", work.id)
    assert (context["metrics"]["input_tokens"], context["metrics"]["window"], context["metrics"]["remaining"]) == (1200, 128000, 57)
    status = await run_command(group.id, role, "status", work.id)
    assert (status["status"], status["stage"], status["last"]) == ("ANALYZING", "RUNNING", "model_request")
    for command in ("reset", "compact"):
        with pytest.raises(contract.GroupError, match="CHAT_CONTEXT_BUSY"):
            await run_command(group.id, role, command, work.id)


@pytest.mark.parametrize("protocol,url,reply", [
    ("google", "https://generativelanguage.googleapis.com/v1beta/models/fixture:streamGenerateContent", {
        "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "summary"}]}}],
    }),
    ("deepseek-official", "https://api.deepseek.com/anthropic/v1/messages", {
        "stop_reason": "end_turn", "content": [{"type": "text", "text": "summary"}],
    }),
    ("qa-compatible", "https://openrouter.ai/api/v1/chat/completions", {
        "choices": [{"finish_reason": "stop", "message": {"content": "summary"}}],
    }),
])
async def test_qa_chat_summary_uses_one_bounded_model_request(monkeypatch, protocol, url, reply):
    from quantagent.services import dsh_sandbox

    async def destination(_):
        return dsh_sandbox.Destination(protocol, "fixture", url, ""), "fixture-secret"

    monkeypatch.setattr(dsh_sandbox, "load_destination", destination)
    posts = []

    def answer(request):
        posts.append(request)
        return httpx.Response(200, json=reply)

    client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    monkeypatch.setattr(dsh_sandbox.httpx, "AsyncClient", lambda **_: client)
    summary = await dsh_sandbox.summarize_chat({"provider_id": "fixture"}, {"recent": [{"text": "earlier"}]}, max_bytes=300)
    assert summary == "summary" and len(posts) == 1
    assert str(posts[0].url) == url.replace(":streamGenerateContent", ":generateContent")
    assert b'"tools"' not in posts[0].content and "fixture-secret" not in posts[0].content.decode()
