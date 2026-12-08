from __future__ import annotations

import json
from datetime import datetime
from uuid import UUID, uuid4

from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from quantagent.models import (
    AgentGroup,
    AgentGroupBar,
    AgentGroupBinding,
    AgentGroupResearch,
    AgentGroupWorkspaceRevision,
    BotInstance,
    BotMode,
)
from quantagent.models.execution import (
    GroupExecutionConfig,
    SignalExecutionEvent,
    TradingSignal,
)
from quantagent.services.agent_group_contract import GroupError, HOUR, utc
from quantagent.services.execution_accounts import (
    account_snapshot,
    now,
    resolve_account,
    section,
)


def signal_data(signal):
    keys = (
        "id",
        "group_id",
        "task_id",
        "origin",
        "symbol",
        "direction",
        "intent",
        "reason",
        "evidence_refs",
        "status",
        "block_reason",
        "account_id",
        "account_kind",
        "strategy_version_id",
        "valid_until",
        "ready_at",
        "created_at",
        "updated_at",
    )
    return {
        key: (
            value.isoformat()
            if isinstance(value, datetime)
            else str(value)
            if isinstance(value, UUID)
            else value
        )
        for key in keys
        if (value := getattr(signal, key, None)) is not None
    }


async def set_group_execution(group_id, mode, account_id):
    if mode not in {"observe", "paper"}:
        raise GroupError("INVALID_EXECUTION_MODE")
    try:
        async with in_transaction():
            if account_id:
                await BotInstance.select_for_update().filter(id=account_id).first()
            await AgentGroup.select_for_update().get(id=group_id)
            cfg = await GroupExecutionConfig.select_for_update().get_or_none(
                group_id=group_id
            )
            _, kind = await resolve_account(account_id) if account_id else (None, "")
            if account_id and not kind:
                raise GroupError("ACCOUNT_NOT_FOUND")
            if mode == "paper" and kind != "paper":
                raise GroupError("PAPER_ACCOUNT_REQUIRED")
            if (
                account_id
                and kind == "paper"
                and await AgentGroupBinding.filter(bot_id=account_id)
                .exclude(group_id=group_id)
                .exists()
            ):
                raise GroupError("ACCOUNT_OWNED_BY_ANOTHER_GROUP")
            if cfg is None:
                return await GroupExecutionConfig.create(
                    group_id=group_id,
                    mode=mode,
                    account_id=account_id,
                    account_kind=kind,
                )
            if (cfg.mode, cfg.account_id, cfg.account_kind) != (mode, account_id, kind):
                cfg.mode, cfg.account_id, cfg.account_kind = mode, account_id, kind
                cfg.revision += 1
                await GroupExecutionConfig.filter(group_id=group_id).update(
                    mode=mode,
                    account_id=account_id,
                    account_kind=kind,
                    revision=cfg.revision,
                    updated_at=now(),
                )
            return cfg
    except IntegrityError as exc:
        raise GroupError("ACCOUNT_OWNED_BY_ANOTHER_GROUP") from exc


async def account_snapshot_for_group(group_id, *, operator=False):
    cfg = await GroupExecutionConfig.get_or_none(group_id=group_id)
    observed = now().isoformat()
    if not cfg or not cfg.account_id:
        return (
            None
            if operator
            else {
                "alias": "agent_account",
                "observed_at": observed,
                "status": "unconfigured",
            }
        )
    row, kind = await resolve_account(cfg.account_id)
    authorized = kind == cfg.account_kind and (
        kind != "paper"
        or not await AgentGroupBinding.filter(bot_id=cfg.account_id)
        .exclude(group_id=group_id)
        .exists()
    )
    if not row or not authorized:
        return (
            None
            if operator
            else {
                "alias": "agent_account",
                "observed_at": observed,
                "status": "unavailable",
            }
        )
    snapshot = await account_snapshot(row, kind)
    still_authorized = await GroupExecutionConfig.filter(
        group_id=group_id,
        account_id=cfg.account_id,
        revision=cfg.revision,
    ).exists()
    if not still_authorized or (
        kind == "paper"
        and await AgentGroupBinding.filter(bot_id=cfg.account_id)
        .exclude(group_id=group_id)
        .exists()
    ):
        return (
            None
            if operator
            else {
                "alias": "agent_account",
                "observed_at": observed,
                "status": "unavailable",
            }
        )
    if operator:
        return snapshot
    runtime = snapshot["runtime"]
    status = runtime["data"].get("status")
    return {
        "alias": "agent_account",
        "observed_at": snapshot["observed_at"],
        "status": "available",
        **{
            key: {**snapshot[key], "source": "account"}
            for key in ("balances", "positions", "open_orders", "recent_trades")
        },
        "risk": section(
            "account",
            {
                key: value
                for key, value in snapshot["risk"]["data"].items()
                if key != "execution_enabled"
            },
            updated_at=now(),
        ),
        "runtime": section(
            "account",
            {"status": "AVAILABLE" if status in {"RUNNING", "READ_ONLY"} else status},
            updated_at=now(),
        ),
    }


async def emit(signal, event_kind, **payload):
    return await SignalExecutionEvent.create(
        signal=signal, kind=event_kind, payload=payload
    )


async def block_signal(signal, reason):
    signal.status, signal.block_reason = "BLOCKED", reason
    await signal.save(update_fields=["status", "block_reason", "updated_at"])
    await emit(signal, "risk_decision", decision="BLOCKED", reason=reason)


async def validate_route(signal, bot):
    cfg = await GroupExecutionConfig.select_for_update().get_or_none(
        group_id=signal.group_id
    )
    if (
        not cfg
        or cfg.mode != "paper"
        or cfg.account_id != bot.id
        or cfg.account_kind != "paper"
        or cfg.revision != signal.route_revision
    ):
        return "ACCOUNT_ROUTE_REVOKED"
    if (
        await AgentGroupBinding.filter(bot_id=bot.id)
        .exclude(group_id=signal.group_id)
        .exists()
    ):
        return "ACCOUNT_ROUTE_REVOKED"
    if bot.mode != BotMode.SIMULATION:
        return "LIVE_EXECUTION_DISABLED"
    if utc(signal.valid_until) <= now():
        return "SIGNAL_EXPIRED"
    return ""


async def register_signal(
    *,
    group_id,
    task_id,
    origin,
    source,
    action,
    valid_until,
    reason,
    evidence_refs,
    bot_id=None,
    direction="LONG",
    strategy_version_id=None,
    route=None,
    research_only=False,
):
    from quantagent.services.agent_group_service import account_market_source, feed_key

    source = source or {}
    direction = direction if direction in {"LONG", "SHORT"} else "UNKNOWN"
    symbol = str(source.get("symbol", "")).upper().replace("/", "_")[:32]
    async with in_transaction():
        await AgentGroup.select_for_update().get(id=group_id)
        existing = await TradingSignal.get_or_none(
            group_id=group_id, origin=origin, task_id=task_id
        )
        if existing:
            return existing
        cfg = await GroupExecutionConfig.select_for_update().get_or_none(
            group_id=group_id
        )
        account_id = cfg.account_id if cfg else None
        kind = cfg.account_kind if cfg else ""
        intent = {"BUY": "OPEN", "SELL": "CLOSE"}.get(action, "UNKNOWN")
        signal = await TradingSignal.create(
            group_id=group_id,
            task_id=task_id,
            origin=origin,
            symbol=symbol,
            direction=direction,
            intent=intent,
            reason=str(reason)[:4000],
            evidence_refs=list(dict.fromkeys(evidence_refs))[:80],
            account_id=account_id,
            account_kind=kind,
            route_revision=cfg.revision if cfg else None,
            strategy_version_id=strategy_version_id,
            valid_until=utc(valid_until),
        )
        await emit(signal, "registered")
        if research_only:
            await block_signal(signal, "REPLAY_RESEARCH_ONLY")
        elif not account_id:
            await block_signal(signal, "ACCOUNT_NOT_CONFIGURED")
        elif kind != "paper":
            await block_signal(
                signal,
                "TESTNET_EXECUTION_DISABLED"
                if kind == "testnet"
                else "LIVE_EXECUTION_DISABLED",
            )
        elif cfg.mode != "paper":
            await block_signal(signal, "EXECUTION_DISABLED")
        elif (bot_id and bot_id != account_id) or await AgentGroupBinding.filter(
            bot_id=account_id
        ).exclude(group_id=group_id).exists():
            await block_signal(signal, "ACCOUNT_ROUTE_MISMATCH")
        elif (
            source.get("timeframe") != "1h"
            or direction != "LONG"
            or intent == "UNKNOWN"
            or not symbol
            or len(symbol) > 20
        ):
            await block_signal(signal, "UNSUPPORTED_EXECUTION_SHAPE")
        elif utc(valid_until) <= now():
            await block_signal(signal, "SIGNAL_EXPIRED")
        else:
            bot = await BotInstance.get_or_none(id=account_id)
            market = None
            if bot and bot.mode == BotMode.SIMULATION:
                try:
                    market = await account_market_source(bot, symbol)
                except (ValueError, KeyError):
                    pass
            if not market or any(
                source.get(field) != market.get(field)
                for field in ("provider", "exchange", "scenario", "seed")
            ):
                await block_signal(signal, "EXECUTION_SOURCE_MISMATCH")
            else:
                signal.ready_at = now()
                feed = feed_key(bot.id, market)
                next_bar = signal.ready_at.replace(minute=0, second=0, microsecond=0)
                if market["provider"] == "mock":
                    latest = (
                        await AgentGroupBar.filter(feed=feed).order_by("-time").first()
                    )
                    if latest:
                        next_bar = utc(latest.time) + HOUR
                signal.route = {
                    **(route or {}),
                    "source": market,
                    "feed": feed,
                    "next_bar": next_bar.isoformat(),
                }
                await signal.save(update_fields=["ready_at", "route", "updated_at"])
                await emit(signal, "queued", ready_at=signal.ready_at.isoformat())
        return signal


async def register_research_signal(
    task, proposal, *, evidence_refs=(), research_only=False
):
    """Call after the workflow accepted the exact final proposal. No Agent-supplied route is used."""
    ctx = task.context
    if (
        ctx.get("kind") != "review"
        or proposal.get("kind") != "signal"
        or proposal.get("action") not in {"BUY", "SELL"}
    ):
        raise GroupError("FINAL_SIGNAL_REQUIRED")
    recorded = await AgentGroupResearch.get_or_none(
        id=task.id,
        group_id=task.group_id,
        work_kind="review",
        status="COMPLETED",
    )
    if (
        not recorded
        or recorded.result.get("verdict") != "SUBMIT"
        or recorded.result.get("proposal") != proposal
    ):
        raise GroupError("FINAL_SIGNAL_REQUIRED")
    ctx = recorded.context
    expiry = datetime.fromisoformat(proposal["valid_until"])
    mode = (
        ctx.get("evidence_mode")
        or (ctx.get("evidence_manifest") or {}).get("mode")
        or ctx.get("mode")
    )
    return await register_signal(
        group_id=task.group_id,
        task_id=task.id,
        origin="research",
        source=ctx.get("source"),
        action=proposal["action"],
        valid_until=expiry,
        reason=proposal.get("rationale", ""),
        evidence_refs=evidence_refs,
        research_only=research_only or mode in {"replay", "strict_replay"},
    )


async def deliver_feedback(limit=100):
    pending = (
        await SignalExecutionEvent.filter(delivered_at=None).order_by("id").limit(limit)
    )
    for candidate in pending:
        async with in_transaction():
            event = await SignalExecutionEvent.select_for_update().get(id=candidate.id)
            if event.delivered_at:
                continue
            if (
                event.kind in {"risk_decision", "fill", "settlement"}
                and event.payload.get("decision") != "APPROVED"
            ):
                signal = await TradingSignal.get(id=event.signal_id)
                provenance = {
                    "signal_id": str(signal.id),
                    "execution_event_id": event.id,
                    "event": event.kind,
                }
                body = json.dumps(
                    {
                        "symbol": signal.symbol,
                        "direction": signal.direction,
                        "intent": signal.intent,
                        **provenance,
                        **event.payload,
                    },
                    ensure_ascii=False,
                )
                await AgentGroupWorkspaceRevision.create(
                    group_id=signal.group_id,
                    document_id=uuid4(),
                    revision=1,
                    work_id=signal.task_id,
                    author="platform",
                    kind="note",
                    title=f"Execution {event.kind}: {signal.symbol}",
                    body=body,
                    provenance=provenance,
                )
            event.delivered_at = now()
            await event.save(update_fields=["delivered_at"])
