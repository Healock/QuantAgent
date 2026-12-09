from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from time import monotonic
from types import SimpleNamespace
from uuid import UUID

from pydantic import Field

from quantagent.models import AgentGroupResearch
from quantagent.services import agent_group_contract as contract
from quantagent.services.agent_group_contract import Contract, GroupError, ROLES, utc
from quantagent.services.mock_market import generate_mock_candles, timeframe_to_delta
from quantagent.services.news_context import news_context_for_bot

log = logging.getLogger(__name__)
ACTIVE = ("QUEUED", "ANALYZING")
WINDOW = 60
active_dsh_work: set[UUID] = set()


def now():
    return datetime.now(timezone.utc)


async def snapshot(source, as_of, *, window=WINDOW):
    timeframe, symbol = source["timeframe"], source["symbol"]
    step = timeframe_to_delta(timeframe)
    if source["provider"] == "mock":
        rows = generate_mock_candles(symbol, timeframe, window, source["scenario"], source["seed"], end_at=as_of - step)
    else:
        # The group market reader uses public endpoints without exchange credentials.
        from quantagent.services.agent_group_service import pull_public

        rows = await pull_public(source, since=as_of - step * (window + 1), cutoff=as_of, limit=window + 2)
    candles = {}
    for row in rows:
        start = utc(row.time)
        values = [row.open, row.high, row.low, row.close, row.volume]
        if start + step <= as_of and contract.valid_ohlcv(values):
            candles[start] = values
    times = sorted(candles)[-window:]
    if (len(times) < 30 or as_of - (times[-1] + step) >= step * 2
            or any(b - a != step for a, b in zip(times, times[1:]))):
        raise GroupError("MARKET_DATA_INSUFFICIENT")
    news = await news_context_for_bot(SimpleNamespace(), symbol, limit=5, up_to=as_of, observed_up_to=as_of)
    return [[time.isoformat(), *candles[time]] for time in times], news["events"]


async def history_for(research):
    rows = await AgentGroupResearch.filter(
        group_id=research.group_id, status="COMPLETED", as_of__lt=research.as_of,
    ).order_by("-as_of").limit(12)
    return [
        {"id": str(row.id), "as_of": utc(row.as_of).isoformat(), "conclusion": row.result.get("reason")}
        for row in rows if row.context["source"] == research.context["source"]
    ][:3]


async def work_research(research_id):
    if not await AgentGroupResearch.filter(id=research_id, status="QUEUED").update(status="ANALYZING", updated_at=now()):
        return
    row = await AgentGroupResearch.get(id=research_id)
    ctx = row.context
    if row.runtime == "dsh":
        from quantagent.services.agent_group_dsh import work_meeting

        active_dsh_work.add(row.id)
        try:
            await work_meeting(row)
        finally:
            active_dsh_work.discard(row.id)
        return
    role = None
    started = monotonic()
    started_at = now().isoformat()
    ctx["preparation"] = {"status": "RUNNING", "started_at": started_at}
    try:
        if not await AgentGroupResearch.filter(id=row.id, status="ANALYZING").update(context=ctx, updated_at=now()):
            return
        try:
            market, news = await asyncio.wait_for(snapshot(ctx["source"], utc(row.as_of)), timeout=25)
        except GroupError:
            raise
        except Exception:
            raise GroupError("MARKET_SNAPSHOT_FAILED") from None
        ctx.update(market=market, news=news, preparation={
            "status": "OK", "started_at": started_at, "finished_at": now().isoformat(),
            "elapsed_ms": round((monotonic() - started) * 1000),
        })
        if not await AgentGroupResearch.filter(id=row.id, status="ANALYZING").update(context=ctx, updated_at=now()):
            return
        evidence = {"market": market, **{f"news:{item['id']}": item for item in news}}
        payload = {
            "as_of": utc(row.as_of).isoformat(), "source": ctx["source"], "objective": ctx["objective"],
            "manifest": ctx["manifest"], "evidence": evidence, "past_conclusions_unverified": await history_for(row),
            "instructions": "No backtest is supplied for this task. If a manifest preference is blank, choose your method. "
            "Market rows are [UTC open time, open, high, low, close, volume]. Use exact evidence keys; cite market "
            "for a research finding, CLEAR, or SUBMIT. Do not imply that any trade was executed.",
        }
        for role in ROLES:
            route, started = ctx["routing"][role], monotonic()
            stage = {"status": "RUNNING", "provider": route["name"], "model": route["model"], "started_at": now().isoformat()}
            row.stages[role] = stage
            if not await AgentGroupResearch.filter(id=row.id, status="ANALYZING").update(stages=row.stages, updated_at=now()):
                return
            output, audit = await asyncio.wait_for(contract.invoke(f"direct_{role}", route, payload), timeout=50)
            refs = set(output["evidence"])
            if not refs <= evidence.keys() or (
                (role == "researcher" or output.get("verdict") in {"CLEAR", "SUBMIT"}) and "market" not in refs
            ):
                raise GroupError("INVALID_EVIDENCE_REFERENCE")
            row.stages[role] = {**stage, **audit, "status": "OK", "output": output, "finished_at": now().isoformat()}
            if not await AgentGroupResearch.filter(id=row.id, status="ANALYZING").update(stages=row.stages, updated_at=now()):
                return
            payload[role] = output
        decision = payload["judge"]
        proposal = payload["researcher"]["proposal"]
        result = {"verdict": decision["verdict"], "reason": decision["reason"], "proposal": None}
        if decision["verdict"] == "SUBMIT":
            if proposal is None or payload["reviewer"]["verdict"] != "CLEAR":
                result.update(verdict="DEFER", reason="PROPOSAL_NOT_CLEARED")
            else:
                valid_until = utc(row.as_of) + timedelta(minutes=proposal["valid_minutes"])
                if now() >= valid_until:
                    result.update(verdict="DEFER", reason="PROPOSAL_EXPIRED")
                else:
                    result["proposal"] = {
                        **proposal, "symbol": ctx["source"]["symbol"], "as_of": utc(row.as_of).isoformat(),
                        "valid_until": valid_until.isoformat(),
                    }
        await AgentGroupResearch.filter(id=row.id, status="ANALYZING").update(status="COMPLETED", result=result, updated_at=now())
    except Exception as exc:
        reason = (str(exc) if isinstance(exc, GroupError) else "ROLE_TIMEOUT" if isinstance(exc, asyncio.TimeoutError) else "RESEARCH_FAILED")
        failed = {"status": "FAILED", "finished_at": now().isoformat(),
                  "elapsed_ms": round((monotonic() - started) * 1000), "reason": reason}
        if role and row.stages.get(role, {}).get("status") == "RUNNING":
            row.stages[role].update(failed)
        elif ctx["preparation"]["status"] == "RUNNING":
            ctx["preparation"].update(failed)
        log.warning("Group research %s stopped: %s", row.id, reason)
        await AgentGroupResearch.filter(id=row.id, status="ANALYZING").update(
            status="FAILED", reason=reason[:250], context=ctx, stages=row.stages, updated_at=now(),
        )
