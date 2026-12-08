from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from tortoise import Tortoise

from quantagent.services import agent_group_workspace as workspace, research_evidence as ledger
from quantagent.services.agent_group_tool_errors import ToolRejection


@pytest.fixture
async def database():
    await Tortoise.init(db_url="sqlite://:memory:", modules={"models": ["quantagent.models"]})
    await Tortoise.generate_schemas()
    yield
    await Tortoise.close_connections()


async def test_replay_reads_only_hash_verified_query_observed_by_cutoff(database, monkeypatch):
    start = datetime(2026, 11, 1, tzinfo=timezone.utc)
    cutoff = start + timedelta(hours=2)
    source = {"provider": "ccxt", "exchange": "gate", "timeframe": "1h", "symbol": "ETH_USDT"}
    args = {"symbol": "ETH/USDT", "timeframe": "1h", "start_at": start.isoformat(), "end_at": cutoff.isoformat()}
    context = {"kind": "study", "source": source, "evidence_version": 2, "evidence_mode": "replay",
               "evidence_at": cutoff.isoformat(), "replay": True}
    row = SimpleNamespace(id=uuid4(), group_id=uuid4(), context=context, as_of=cutoff)
    prior = SimpleNamespace(id=uuid4(), group_id=row.group_id, context=context, as_of=cutoff)

    async def deny_fetch(*args, **kwargs):
        pytest.fail("replay must not fetch data")

    monkeypatch.setattr(workspace, "query_market", deny_fetch)
    signature = workspace.digest(["market", "query", source, args])
    packet = {"key": "market:" + "a" * 64, "status": "ok", "start_at": start.isoformat(), "end_at": cutoff.isoformat()}
    await ledger.save(prior, "late", "market", "query_result", packet, signature=signature,
                      observed=cutoff + timedelta(seconds=1))
    tools = workspace.WorkTools(row, "researcher", None)
    result = await tools.call("qa_market", {"operation": "query", **args})
    assert result["status"] == "archive_unavailable"
    await ledger.save(prior, "on_time", "market", "query_result", packet, signature=signature, observed=cutoff)
    tools = workspace.WorkTools(row, "researcher", None)
    assert await tools.call("qa_market", {"operation": "query", **args}) == packet
    assert await tools.call("qa_market", {"operation": "read", "key": packet["key"]}) == packet
    assert (await ledger.manifest(row, {packet["key"]}))["entries"][0]["is_after_cutoff"] is False


async def test_fixed_research_rejects_current_orderbook_without_spending_budget():
    row = SimpleNamespace(context={"kind": "study", "evidence_mode": "fixed", "source": {"exchange": "gate"}},
                          as_of=datetime(2026, 11, 1, tzinfo=timezone.utc))
    tools = workspace.WorkTools(row, "researcher", None)
    with pytest.raises(ToolRejection, match="MARKET_SNAPSHOT_NOT_ALLOWED"):
        await tools.call("qa_market", {"operation": "order_book", "symbol": "ETH/USDT", "mode": "snapshot"})
    assert tools.research_market_calls == 0
