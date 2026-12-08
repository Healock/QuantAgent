from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from tortoise import Tortoise
from tortoise.transactions import in_transaction

from quantagent.api.routers.accounts import get_execution, list_accounts
from quantagent.api.routers.signals import get_signal
from quantagent.models import (
    AgentGroup,
    AgentGroupBar,
    AgentGroupResearch,
    AgentGroupRun,
    AgentGroupWorkspaceRevision,
    BotInstance,
    BotPaperLedgerEntry,
    ExchangeAdapter,
    TradeLog,
)
from quantagent.models.execution import TradingSignal
from quantagent.services import (
    agent_group_paper as paper,
    agent_group_service as service,
    execution_signals as signals,
)
from quantagent.services.agent_group_contract import GroupError, HOUR

NOW = datetime(2026, 12, 8, 12, 2, tzinfo=timezone.utc)
BAR = NOW.replace(minute=0)
SOURCE = {
    "provider": "mock",
    "timeframe": "1h",
    "symbol": "ETH_USDT",
    "scenario": "range_chop",
    "seed": 42,
    "data_source_id": None,
}
OHLCV = [100, 101, 99, 100, 1]


@pytest.fixture
async def execution(monkeypatch):
    await Tortoise.init(
        db_url="sqlite://:memory:", modules={"models": ["quantagent.models"]}
    )
    await Tortoise.generate_schemas()
    group = await AgentGroup.create(name="group", roles={})
    bot = await BotInstance.create(
        name="bot", system_prompt="", status="RUNNING", allowed_symbols=["ETH_USDT"]
    )

    async def account_source(_bot, symbol):
        return {**SOURCE, "symbol": symbol}

    monkeypatch.setattr(service, "account_market_source", account_source)
    for module in (signals, service, paper):
        monkeypatch.setattr(module, "now", lambda: NOW)
    yield SimpleNamespace(group=group, bot=bot)
    await Tortoise.close_connections()


async def submit(group, action="BUY", **kwargs):
    proposal = {
        "kind": "signal",
        "action": action,
        "rationale": "fixture",
        "valid_until": (NOW + 2 * HOUR).isoformat(),
    }
    task = await AgentGroupResearch.create(
        group=group,
        work_kind="review",
        runtime="dsh",
        as_of=NOW,
        context={"kind": "review", "source": SOURCE},
        status="COMPLETED",
        result={"verdict": "SUBMIT", "proposal": proposal},
    )
    signal = await signals.register_research_signal(
        task, proposal, evidence_refs=["market"], **kwargs
    )
    duplicate = await signals.register_research_signal(
        task, proposal, evidence_refs=["replacement"], **kwargs
    )
    assert duplicate.id == signal.id and duplicate.evidence_refs == ["market"]
    return signal


async def test_defaults_and_revoke_account(execution):
    group, bot = execution.group, execution.bot
    assert (await get_execution(group.id))["mode"] == "observe"
    assert (await list_accounts())["items"][0]["id"] == str(bot.id)
    denied = await submit(group)
    assert denied.block_reason == "ACCOUNT_NOT_CONFIGURED"
    await signals.set_group_execution(group.id, "observe", bot.id)
    assert (await submit(group)).block_reason == "EXECUTION_DISABLED"
    account = await signals.account_snapshot_for_group(group.id)
    assert account["alias"] == "agent_account" and "kind" not in account
    assert account["balances"]["status"] == "uninitialized"
    other_group = await AgentGroup.create(name="other", roles={})
    with pytest.raises(GroupError, match="ACCOUNT_OWNED_BY_ANOTHER_GROUP"):
        await signals.set_group_execution(other_group.id, "observe", bot.id)
    await signals.set_group_execution(group.id, "paper", bot.id)
    signal = await submit(group)
    await signals.set_group_execution(group.id, "observe", None)
    await signals.set_group_execution(group.id, "paper", bot.id)
    await paper.execute_signal(signal.id, BAR, OHLCV)
    assert (await get_signal(signal.id))["block_reason"] == "ACCOUNT_ROUTE_REVOKED"
    assert not await TradeLog.exists()


async def test_fill_close_and_delivery_idempotency(execution):
    group, bot = execution.group, execution.bot
    await signals.set_group_execution(group.id, "paper", bot.id)
    signal = await submit(group)
    await paper.execute_signal(signal.id, BAR - HOUR, OHLCV)
    assert not await TradeLog.exists()
    await AgentGroupBar.create(feed=signal.route["feed"], time=BAR, ohlcv=OHLCV)
    await service.process_signal(signal)
    await service.process_signal(signal)
    assert await TradeLog.all().count() == 1
    opened = await get_signal(signal.id)
    assert opened["status"] == "FILLED"
    assert [event["kind"] for event in opened["events"]] == [
        "registered",
        "queued",
        "risk_decision",
        "fill",
        "ledger",
    ]
    close = await submit(group, "SELL")
    await AgentGroupBar.create(feed=signal.route["feed"], time=BAR + HOUR, ohlcv=OHLCV)
    await service.process_signal(close)
    await service.process_signal(close)
    assert (await get_signal(close.id))["status"] == "SETTLED"
    assert (await get_signal(signal.id))["status"] == "SETTLED"
    assert await BotPaperLedgerEntry.filter(entry_type="SELL").count() == 1
    await signals.deliver_feedback()
    await signals.deliver_feedback()
    assert (
        await AgentGroupWorkspaceRevision.filter(
            group_id=group.id, author="platform"
        ).count()
        == 4
    )


async def test_revoked_permission_keeps_open_protection(execution):
    group, bot = execution.group, execution.bot
    await signals.set_group_execution(group.id, "paper", bot.id)
    signal = await submit(group)
    await paper.execute_signal(signal.id, BAR, OHLCV)
    await signals.set_group_execution(group.id, "observe", None)
    await paper.protect(signal.id, BAR + HOUR, [100, 101, 95, 96, 1])
    assert (await AgentGroupRun.get(id=signal.id)).settlement["exit_reason"] == "STOP"
    assert (await TradingSignal.get(id=signal.id)).status == "SETTLED"


async def test_replay_and_exchange_routes_do_not_execute(execution):
    group, bot = execution.group, execution.bot
    await signals.set_group_execution(group.id, "paper", bot.id)
    assert (
        await submit(group, research_only=True)
    ).block_reason == "REPLAY_RESEARCH_ONLY"
    for is_testnet, expected in (
        (False, "LIVE_EXECUTION_DISABLED"),
        (True, "TESTNET_EXECUTION_DISABLED"),
    ):
        account = await ExchangeAdapter.create(
            name="adapter", exchange_code="fixture", is_testnet=is_testnet
        )
        with pytest.raises(GroupError, match="PAPER_ACCOUNT_REQUIRED"):
            await signals.set_group_execution(group.id, "paper", account.id)
        await signals.set_group_execution(group.id, "observe", account.id)
        assert (await submit(group)).block_reason == expected
    assert not await TradeLog.exists()


async def test_unaccepted_proposal_cannot_register(execution):
    group = execution.group
    proposal = {
        "kind": "signal",
        "action": "BUY",
        "rationale": "fixture",
        "valid_until": (NOW + HOUR).isoformat(),
    }
    task = await AgentGroupResearch.create(
        group=group,
        work_kind="review",
        runtime="dsh",
        as_of=NOW,
        context={"kind": "review", "source": SOURCE},
        status="ANALYZING",
    )
    with pytest.raises(GroupError, match="FINAL_SIGNAL_REQUIRED"):
        await signals.register_research_signal(task, proposal, evidence_refs=["market"])
    assert not await TradingSignal.exists()


async def test_finish_and_registration_roll_back_together(execution):
    group = execution.group
    task = await AgentGroupResearch.create(
        group=group,
        work_kind="review",
        runtime="dsh",
        as_of=NOW,
        context={"kind": "review", "source": SOURCE},
        status="ANALYZING",
    )
    proposal = {
        "kind": "signal",
        "action": "BUY",
        "rationale": "fixture",
        "valid_until": (NOW + HOUR).isoformat(),
    }
    with pytest.raises(RuntimeError, match="fixture rollback"):
        async with in_transaction() as db:
            await (
                AgentGroupResearch.filter(id=task.id)
                .using_db(db)
                .update(
                    status="COMPLETED",
                    result={"verdict": "SUBMIT", "proposal": proposal},
                )
            )
            record = await signals.register_research_signal(
                task, proposal, evidence_refs=["market"]
            )
            assert await TradingSignal.filter(id=record.id).exists()
            raise RuntimeError("fixture rollback")
    await task.refresh_from_db()
    assert task.status == "ANALYZING"
    assert not await TradingSignal.exists()


async def test_read_only_live_snapshot_sanitizes_and_marks_stale(
    execution, monkeypatch
):
    from quantagent.api.routers import adapters
    from quantagent.services import execution_accounts

    class Exchange:
        has = {"fetchBalance": True, "fetchOpenOrders": True}

        async def fetch_balance(self):
            return {
                "info": {"secret": "hidden"},
                "total": {"USDT": 100},
                "free": {"USDT": 80},
            }

        async def fetch_open_orders(self):
            return [{"symbol": "ETH/USDT", "amount": 1, "info": {"secret": "hidden"}}]

        async def close(self):
            pass

    async def opened(_adapter):
        return Exchange()

    async def offline(_adapter):
        raise RuntimeError("offline")

    adapter = await ExchangeAdapter.create(name="live", exchange_code="fixture")
    await signals.set_group_execution(execution.group.id, "observe", adapter.id)
    monkeypatch.setattr(adapters, "_open_exchange", opened)
    view = await signals.account_snapshot_for_group(execution.group.id)
    assert "hidden" not in str(view) and "kind" not in view
    assert view["balances"]["data"] == {"USDT": {"available": "80", "total": "100"}}
    assert view["positions"]["status"] == "unsupported"
    monkeypatch.setattr(adapters, "_open_exchange", offline)
    fallback = await execution_accounts.live_snapshot(adapter, "live")
    assert fallback["balances"]["status"] == "stale"
    assert fallback["positions"]["status"] == "unavailable"
