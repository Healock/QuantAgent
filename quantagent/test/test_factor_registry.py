import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from tortoise import Tortoise

from quantagent.api.core import create_app
from quantagent.api.routers.factors import router
from quantagent.api.routers.strategies import router as strategy_router
from quantagent.models.agent_group import AgentGroup, AgentGroupBinding
from quantagent.models.bot_event_log import BotEventLog
from quantagent.models.bot_instance import BotInstance
from quantagent.models.bot_strategy import BacktestRun, BotStrategy, BotStrategyVersion
from quantagent.models.execution import GroupExecutionConfig
from quantagent.models.factor import FactorComputation
from quantagent.services.factor_registry import (
    FactorConflict, FactorError, FactorNotFound, compute_factor, get_factor_computation,
    register_research_factor_draft,
)
from quantagent.services.python_strategy_runtime import execute_python_signal_window
from quantagent.services.strategy_engine import (
    activate_exact_strategy_version, activate_strategy, create_strategy_from_python_source,
    get_research_strategy_draft, register_research_strategy_draft, run_frozen_strategy_backtest,
)


@pytest.fixture
async def factor_app(monkeypatch):
    monkeypatch.setenv("QUANTAGENT_STRATEGY_ALLOW_LOCAL", "true")
    await Tortoise.init(db_url="sqlite://:memory:", modules={"models": ["quantagent.models", "quantagent.models.factor"]})
    await Tortoise.generate_schemas()
    app = FastAPI()
    app.include_router(router, prefix="/api/factors")
    app.include_router(strategy_router, prefix="/api/strategies")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    await Tortoise.close_connections()


def candles(count=5):
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    return [
        {"time": (start + timedelta(hours=i)).isoformat(), "open": 100 + i, "high": 101 + i,
         "low": 99 + i, "close": 100 + i, "volume": 10}
        for i in range(count)
    ]


async def publish(client, name, payload):
    factor = (await client.post("/api/factors", json={"name": name})).json()
    path = f"/api/factors/{factor['id']}/versions"
    response = await client.post(path, json={"version": "1", **payload})
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "DRAFT", response.text
    assert (await client.post(path + "/1/publish")).json()["status"] == "PUBLISHED"
    assert (await client.post(path, json={"version": "1", **payload})).status_code == 409
    return factor["id"]


@pytest.mark.asyncio
async def test_registry_python_and_dsl_pins_parameters_and_scope(factor_app):
    scale = {"scale": {"type": "integer", "min": 1, "max": 3, "default": 1}}
    base = await publish(factor_app, "Price", {
        "language": "python", "inputs": ["close"], "parameters": scale,
        "source_code": f'''from quantagent_strategy import FactorMeta
FACTOR = FactorMeta(inputs=["close"], outputs={{"value": "number"}}, parameters={scale!r})
def compute(ctx):
    return {{"value": ctx.current["close"] * ctx.parameters["scale"]}}
''',
    })
    derived = await publish(factor_app, "Lagging price", {
        "language": "dsl", "inputs": [], "dependencies": {"price": {"factor_id": base, "version": "1", "parameters": {"scale": 2}}},
        "expression": {"version": 1, "outputs": {"value": {"op": "lag", "window": 1,
            "value": {"op": "factor", "alias": "price", "output": "value"}}}},
    })
    with pytest.raises(FactorError, match="bounds"):
        await compute_factor(base, "1", candles(), {"scale": 4})
    with pytest.raises(FactorError, match="strictly increasing"):
        await compute_factor(base, "1", list(reversed(candles())))
    result = await compute_factor(derived, "1", candles(), scope="group-a", evidence_key="market:1")
    assert result["status"] == "COMPLETED", result
    assert result["runner_image"].startswith("local:sha256:")
    assert result["dependencies"]["price"]["parameters"] == {"scale": 2}
    assert [row["values"]["value"] for row in result["output"]] == [None, 200, 202, 204, 206]
    with pytest.raises(FactorNotFound):
        await get_factor_computation(result["id"], scope="group-b")
    assert await get_factor_computation(result["id"], scope="group-a") == result
    assert (await FactorComputation.get(id=result["id"])).input_ohlcv == candles()
    assert (await factor_app.get(f"/api/factors/computations/{result['id']}")).json() == result


@pytest.mark.asyncio
async def test_rejected_python_and_dsl_versions_cannot_publish(factor_app):
    factor = (await factor_app.post("/api/factors", json={"name": "Invalid"})).json()
    path = f"/api/factors/{factor['id']}/versions"
    programs = [
        {"language": "python", "source_code": "import pathlib"},
        {"language": "dsl", "expression": {"version": 1, "outputs": {"value": {"op": "field", "name": "undeclared"}}}},
        {"language": "dsl", "expression": {"version": 1, "outputs": {"value": {"op": "literal", "value": True}}}},
    ]
    for number, payload in enumerate(programs):
        draft = await factor_app.post(path, json={"version": str(number), **payload})
        assert draft.json()["status"] == "REJECTED", draft.text
        assert draft.json()["validation_errors"]
        assert (await factor_app.post(f"{path}/{number}/publish")).status_code == 409


@pytest.mark.asyncio
async def test_strategy_languages_pin_same_factor_and_backtest_replays(factor_app):
    price = await publish(factor_app, "Close", {"language": "dsl", "inputs": ["close"],
        "expression": {"version": 1, "outputs": {"value": {"op": "field", "name": "close"}}}})
    spec = {"price": {"factor_id": price, "version": "1"}}
    python = f'''from quantagent_strategy import StrategyMeta, Signal
STRATEGY = StrategyMeta(name="Causal", warmup_bars=1, symbols=["BTC_USDT"], factor_dependencies={spec!r})
def generate_signal(ctx):
    if ctx.factor("price") == ctx.candles.iloc[-1]["close"] and ctx.close < 103:
        return Signal(action="BUY", direction="LONG")
    return Signal()
'''
    dsl = json.dumps({"dsl_version": 1, "meta": {"name": "Threshold", "warmup_bars": 1,
        "symbols": ["BTC_USDT"], "factor_dependencies": spec},
        "entry": {"lt": [{"factor": "price", "output": "value"}, 103]},
        "exit": {"gte": [{"factor": "price", "output": "value"}, 104]},
    })
    risk = {"allowed_directions": ["LONG"]}
    rows = candles(12)
    for source in (python, dsl):
        _, version, errors = await create_strategy_from_python_source(SimpleNamespace(), source)
        assert not errors, errors
        result = await run_frozen_strategy_backtest(version, rows, risk, evidence_key="market:one", paper_group=True)
        assert result["execution_status"] == "COMPLETED", result
        provenance = result["metrics"]["provenance"]
        assert provenance["strategy_version_id"] == str(version.id)
        assert provenance["factor_dependencies"]["price"]["version"] == "1"
        assert provenance["evidence_key"] == "market:one"
        assert "_frozen_ohlcv" not in result["metrics"]
        assert provenance["runner_image"].startswith("local:sha256:")
        again = await run_frozen_strategy_backtest(version, rows, risk, evidence_key="market:one", paper_group=True)
        assert result["metrics"]["provenance"] == again["metrics"]["provenance"]
        assert result["trade_count"] == again["trade_count"]
    short = await execute_python_signal_window(python, rows[:3], risk, ["BTC_USDT"], 1)
    longer = await execute_python_signal_window(python, rows, risk, ["BTC_USDT"], 1)
    assert short["status"] == longer["status"] == "COMPLETED"
    assert short["signals"] and short["signals"] == longer["signals"][:len(short["signals"])]


@pytest.mark.asyncio
async def test_research_factor_draft_validates_and_enforces_group_ownership(factor_app):
    group = await AgentGroup.create(name="Researchers", roles={})
    other = await AgentGroup.create(name="Other group", roles={})
    payload = {"version": "1", "language": "dsl", "inputs": ["close"],
               "expression": {"version": 1, "outputs": {"value": {"op": "field", "name": "close"}}}}

    result = await register_research_factor_draft(group.id, name="Research price", payload=payload)
    factor_id = result["factor"]["id"]
    assert result["factor"]["owner_group_id"] == str(group.id)
    assert result["version"]["status"] == "DRAFT"
    with pytest.raises(FactorNotFound):
        await compute_factor(factor_id, "1", candles())
    with pytest.raises(FactorNotFound):
        await register_research_factor_draft(other.id, factor_id=factor_id, payload={**payload, "version": "2"})
    with pytest.raises(FactorConflict):
        await register_research_factor_draft(group.id, factor_id=factor_id, payload=payload)

    rejected = await register_research_factor_draft(group.id, factor_id=factor_id, payload={
        "version": "2", "language": "python", "source_code": "import pathlib",
    })
    assert rejected["version"]["status"] == "REJECTED"
    assert rejected["version"]["validation_errors"]
    response = await factor_app.post(f"/api/factors/{factor_id}/versions/1/publish")
    assert response.json()["status"] == "PUBLISHED"


@pytest.mark.asyncio
async def test_research_strategy_draft_checks_exact_transitive_pins_and_stays_inactive(factor_app):
    group = await AgentGroup.create(name="Strategy researchers", roles={})
    other = await AgentGroup.create(name="Unrelated group", roles={})
    base = await publish(factor_app, "Research base", {
        "language": "dsl", "expression": {"version": 1, "outputs": {"value": {"op": "field", "name": "close"}}},
    })
    derived = await publish(factor_app, "Research derived", {
        "language": "dsl", "dependencies": {"base": {"factor_id": base, "version": "1"}},
        "expression": {"version": 1, "outputs": {"value": {"op": "factor", "alias": "base", "output": "value"}}},
    })
    refs = {"price": {"factor_id": derived, "version": "1"}}
    source = json.dumps({"dsl_version": 1, "meta": {"name": "Research threshold", "factor_dependencies": refs},
                         "entry": {"lt": [{"factor": "price", "output": "value"}, 103]},
                         "exit": {"gte": [{"factor": "price", "output": "value"}, 104]}})
    for allowed in ([(derived, "2"), (base, "1")], [(derived, "1")]):
        rejected, invalid_version, errors = await register_research_strategy_draft(group.id, source, allowed_factor_versions=allowed)
        assert rejected.status == "REJECTED"
        assert invalid_version.validation_status == "FAILED"
        assert any("outside the authorized factor scope" in error for error in errors)
        assert invalid_version.strategy_json["factor_dependencies"] == {}

    strategy, version, errors = await register_research_strategy_draft(
        group.id, source, allowed_factor_versions=[(derived, "1"), (base, "1")],
    )
    assert not errors
    assert strategy.owner_group_id == group.id
    assert strategy.current_version_id == version.id
    assert strategy.status == "DRAFT"
    assert strategy.bot_id is None and not strategy.is_active
    assert version.validation_status == "PASSED"
    assert version.strategy_json["factor_dependencies"]["price"]["dependencies"]["base"]["version"] == "1"
    assert (await get_research_strategy_draft(group.id, strategy.id, version.id))[1].id == version.id
    with pytest.raises(FactorNotFound):
        await get_research_strategy_draft(other.id, strategy.id, version.id)
    with pytest.raises(FactorNotFound):
        await get_research_strategy_draft(group.id, strategy.id, invalid_version.id)
    with pytest.raises(FactorError, match="cannot be activated"):
        await activate_exact_strategy_version(strategy, version, SimpleNamespace())
    await activate_strategy(SimpleNamespace(mode="SIMULATION"), strategy)
    await strategy.refresh_from_db()
    assert strategy.status == "DRAFT" and not strategy.is_active
    assert (await factor_app.get(f"/api/strategies/{strategy.id}")).status_code == 404

    backtest = await run_frozen_strategy_backtest(version, candles(12), {}, evidence_key="market:1", paper_group=True)
    assert backtest["status"] == "COMPLETED", backtest
    assert backtest["metrics"]["provenance"]["factor_dependencies"] == version.strategy_json["factor_dependencies"]


@pytest.mark.asyncio
async def test_operator_promotes_only_exact_validated_group_version_to_authorized_paper_account(factor_app, monkeypatch):
    group = await AgentGroup.create(name="Promotion group", roles={})
    other_group = await AgentGroup.create(name="Another promotion group", roles={})
    bot = await BotInstance.create(name="Authorized paper account", system_prompt="")
    other_bot = await BotInstance.create(name="Other paper account", system_prompt="")
    live_bot = await BotInstance.create(name="Live account", system_prompt="", mode="LIVE")
    await GroupExecutionConfig.create(group=group, account_id=bot.id, mode="observe", account_kind="paper")
    active = await BotStrategy.create(bot=bot, name="Existing active strategy", status="ACTIVE_SIMULATION", is_active=True)
    factor_id = await publish(factor_app, "Promotion close", {
        "language": "dsl", "expression": {"version": 1, "outputs": {"value": {"op": "field", "name": "close"}}},
    })
    source = f'''from quantagent_strategy import StrategyMeta, Signal
STRATEGY = StrategyMeta(name="Research", warmup_bars=1, factor_dependencies={{"price": {{"factor_id": "{factor_id}", "version": "1"}}}})
def generate_signal(ctx):
    if ctx.factor("price") < 103:
        return Signal(action="BUY", direction="LONG")
    return Signal()
'''
    draft, version, errors = await register_research_strategy_draft(group.id, source, allowed_factor_versions=[(factor_id, "1")])
    assert not errors
    rejected, rejected_version, errors = await register_research_strategy_draft(group.id, source, allowed_factor_versions=[])
    assert errors
    research_run = await run_frozen_strategy_backtest(version, candles(12), {}, evidence_key="market:research", paper_group=True)

    monkeypatch.setenv("QUANTAGENT_ENV", "development")
    monkeypatch.setenv("QUANTAGENT_TOKEN_LOGIN", "false")
    monkeypatch.setenv("QUANTAGENT_ADMIN_TOKEN", "fixture-admin")
    promote_path = f"/api/strategies/group-drafts/{draft.id}/versions/{version.id}/promote"
    catalog = "/api/strategies/group-drafts"
    auth = {"X-QuantAgent-Admin-Token": "fixture-admin"}
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as client:
        assert (await client.post(promote_path, json={"account_id": str(bot.id)})).status_code == 401
        item = next(x for x in (await client.get(catalog, params={"group_id": str(group.id), "include_source": True})).json()["data"]
                    if x["id"] == str(draft.id))
        assert item["owner_group_id"] == str(group.id)
        assert item["latest_version"]["source_code"] == source
        assert (await client.get(catalog, params={"group_id": str(other_group.id)})).json()["data"] == []
        assert (await client.post(promote_path, headers=auth, json={"account_id": str(bot.id)})).status_code == 409
        await GroupExecutionConfig.filter(group_id=group.id).update(mode="paper")
        await AgentGroupBinding.create(group=other_group, bot=bot)
        assert (await client.post(promote_path, headers=auth, json={"account_id": str(bot.id)})).status_code == 409
        await AgentGroupBinding.filter(bot_id=bot.id).delete()
        for invalid_bot in (other_bot, live_bot):
            assert (await client.post(promote_path, headers=auth, json={"account_id": str(invalid_bot.id)})).status_code == 409
        invalid_path = f"/api/strategies/group-drafts/{rejected.id}/versions/{rejected_version.id}/promote"
        assert (await client.post(invalid_path, headers=auth, json={"account_id": str(bot.id)})).status_code == 409
        mismatch = f"/api/strategies/group-drafts/{draft.id}/versions/{rejected_version.id}/promote"
        assert (await client.post(mismatch, headers=auth, json={"account_id": str(bot.id)})).status_code == 404

        response = await client.post(promote_path, headers=auth, json={"account_id": str(bot.id)})
        assert response.status_code == 200, response.text
        promoted = response.json()["data"]
        assert promoted["bot_id"] == str(bot.id) and promoted["owner_group_id"] is None
        assert promoted["status"] == "DRAFT" and not promoted["is_active"]
        promoted_version = await BotStrategyVersion.get(id=promoted["current_version_id"])
        assert promoted_version.source_code == source
        assert promoted_version.artifact_hash == version.artifact_hash
        assert promoted_version.parent_version_id == version.id
        assert promoted_version.strategy_json["factor_dependencies"] == version.strategy_json["factor_dependencies"]
        assert promoted_version.backtest_status == "NOT_RUN"
        assert not await BacktestRun.filter(strategy_version_id=promoted_version.id).exists()
        retry = await client.post(promote_path, headers=auth, json={"account_id": str(bot.id)})
        assert retry.json()["data"]["id"] == promoted["id"]
        assert await BotEventLog.filter(bot=bot, event_type="strategy_draft_promoted").count() == 1
        activation = f"/api/strategies/{promoted['id']}/versions/{promoted_version.id}/activate"
        assert (await client.post(activation, headers=auth, json={"backtest_id": research_run["id"]})).status_code == 404
        account_research_run = await run_frozen_strategy_backtest(promoted_version, candles(12), {}, evidence_key="market:research")
        assert (await client.post(activation, headers=auth, json={"backtest_id": account_research_run["id"]})).status_code == 409
        await active.refresh_from_db()
        assert active.is_active
        await draft.refresh_from_db()
        assert draft.owner_group_id == group.id and not draft.is_active
