from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from time import monotonic
from uuid import NAMESPACE_URL, uuid5

from tortoise.transactions import in_transaction

from quantagent.models import (
    AgentGroupAction,
    AgentGroupBar,
    AgentGroupBinding,
    AgentGroupLesson,
    AgentGroupResearch,
    AgentGroupRun,
    BotEventLog,
    BotInstance,
    BotMode,
    BotStatus,
    BotStrategy,
    BotStrategyVersion,
    StrategyStatus,
)
from quantagent.services import agent_group_contract as contract
from quantagent.services.agent_group_contract import (
    ACTIVE_RUNS,
    HOUR,
    ROLES,
    GroupError,
    digest,
    utc,
)
from quantagent.services.agent_group_evidence import (
    WARMUP,
    backtest_evidence,
    continuous,
    history,
    lessons_for,
    work_lesson,
)
from quantagent.models.execution import GroupExecutionConfig, TradingSignal
from quantagent.services.agent_group_paper import execute_signal, expire_signal, profile, protect
from quantagent.services.execution_signals import deliver_feedback, register_signal
from quantagent.services.agent_group_research import active_dsh_work, work_research
from quantagent.services.data_sources import resolve_bot_market_config_async
from quantagent.services.mock_market import (
    MockCandle,
    generate_mock_candles,
    generate_mock_continuation_candles,
    timeframe_to_delta,
)
from quantagent.services.news_context import (
    news_context_for_bot,
    release_mock_news,
    resolve_news_profile,
)
from quantagent.services.paper_account import ensure_paper_account
from quantagent.services.python_strategy_runtime import execute_python_signal

log = logging.getLogger(__name__)
MOCK_WARM_BARS = 2200


def now() -> datetime:
    return datetime.now(timezone.utc)


async def record_event(bot, name, **data):
    await BotEventLog.create(bot=bot, event_type=name, payload=data)


def normalize_symbol(symbol: str) -> str:
    return symbol.upper().replace("/", "_")


async def configuration(bot):
    strategy = await BotStrategy.filter(bot_id=bot.id, is_active=True, status=StrategyStatus.ACTIVE_SIMULATION).first()
    version = (
        await BotStrategyVersion.get_or_none(id=strategy.current_version_id, strategy_id=strategy.id)
        if strategy and strategy.current_version_id
        else None
    )
    if not version or version.source_language not in {"python", "factor_dsl"} or version.timeframe != "1h" or not version.source_code:
        raise GroupError("Activate a 1h Python or factor DSL strategy before starting the group Bot.")
    if len(version.symbols) != 1:
        raise GroupError("A group Bot requires exactly one strategy symbol.")
    if int(((version.strategy_json or {}).get("meta") or {}).get("warmup_bars") or 0) > WARMUP:
        raise GroupError("The strategy needs more warm-up bars than v1 supports.")
    symbol = normalize_symbol(version.symbols[0])
    source = await account_market_source(bot, symbol)
    risk = profile(bot)
    if not risk["allowed_directions"] or (risk["allowed_symbols"] and symbol not in risk["allowed_symbols"]):
        raise GroupError("The Bot must allow longs on the strategy symbol.")
    if not symbol.endswith("_" + risk["currency"]):
        raise GroupError("The strategy quote currency must match the paper account.")
    return strategy, version, source, risk


async def account_market_source(bot, symbol):
    raw = await resolve_bot_market_config_async(bot)
    source = {key: raw.get(key) for key in ("data_source_id", "provider", "timeframe")}
    source["symbol"] = symbol
    if source["timeframe"] != "1h" or source["provider"] not in {"mock", "ccxt"}:
        raise GroupError("A group Bot requires a 1h Mock or CCXT source.")
    if source["provider"] == "mock":
        if normalize_symbol(raw.get("symbol") or symbol) != symbol:
            raise GroupError("The Mock source and strategy must use the same symbol.")
        source.update(scenario=raw["scenario"], seed=raw["seed"])
    else:
        source["exchange"] = raw["exchange"]
    return source


def feed_key(bot_id, source):
    # Replay clocks are private per Bot; public feeds can share immutable closed bars.
    return digest([str(bot_id) if source["provider"] == "mock" else None, source])


def pack(candle):
    return [candle.open, candle.high, candle.low, candle.close, candle.volume]


async def store(feed, items):
    rows = [
        AgentGroupBar(feed=feed, time=utc(item.time), ohlcv=pack(item))
        for item in items
        if contract.valid_ohlcv(pack(item))
    ]
    await AgentGroupBar.bulk_create(rows, batch_size=400, ignore_conflicts=True)


async def pull_public(source, since=None, *, warm=False, cutoff=None, limit=200):
    from quantagent.services.market_data import ccxt_symbol, fetch_ohlcv_window
    from quantagent.services.research_markets import public_spot_exchange
    from quantagent.services.strategy_engine import Candle

    exchange = public_spot_exchange(source["exchange"])
    cutoff = cutoff or now()
    timeframe = source["timeframe"]
    step = timeframe_to_delta(timeframe)
    try:
        if warm:
            rows = await fetch_ohlcv_window(exchange, source["symbol"], timeframe, 1500)
        else:
            rows = await exchange.fetch_ohlcv(
                ccxt_symbol(source["symbol"]),
                timeframe=timeframe,
                since=int(utc(since).timestamp() * 1000) if since else None,
                limit=limit,
            )
    finally:
        await exchange.close()
    result = {}
    for row in rows:
        if len(row) < 6:
            continue
        bar_time = datetime.fromtimestamp(row[0] / 1000, timezone.utc)
        if bar_time + step > cutoff or int(bar_time.timestamp()) % int(step.total_seconds()):
            continue
        values = [float(value) for value in row[1:6]]
        if contract.valid_ohlcv(values):
            result[bar_time] = Candle(bar_time, *values)
    return [result[key] for key in sorted(result)]


_market_lock = asyncio.Lock()
_last_checked = {}


async def _feed_step(bot, source, feed, *, pause_mock=False, must_include=None):
    latest = await AgentGroupBar.filter(feed=feed).order_by("-time").first()
    if source["provider"] == "mock":
        if latest and pause_mock:
            return
        if latest:
            prev = MockCandle(utc(latest.time).replace(tzinfo=None), *latest.ohlcv)
            rows = generate_mock_continuation_candles(
                source["symbol"], "1h", 1, prev, source["scenario"], source["seed"]
            )
        else:
            anchor = now().replace(minute=0, second=0, microsecond=0) - HOUR
            rows = generate_mock_candles(
                source["symbol"], "1h", MOCK_WARM_BARS, source["scenario"], source["seed"], end_at=anchor
            )
        await store(feed, rows)
        if bot:
            await record_event(
                bot,
                "mock_market_advanced",
                feed=feed,
                group_replay=True,
                symbol=source["symbol"],
                scenario=source["scenario"],
                latest_time=utc(rows[-1].time).isoformat(),
            )
        return
    settled_hour = now().replace(minute=0, second=0, microsecond=0) - HOUR
    needs_gap = (
        must_include
        and must_include <= settled_hour
        and not await AgentGroupBar.filter(feed=feed, time=must_include).exists()
    )
    if latest and utc(latest.time) >= settled_hour and not needs_gap:
        return
    since = must_include if needs_gap else (utc(latest.time) + HOUR if latest else None)
    await store(feed, await pull_public(source, since, warm=not latest and not needs_gap))


async def tick_bot(bot, group_id):
    # Protection uses the original feed even if the current source was edited or the Bot stopped.
    active = await AgentGroupRun.filter(bot_ref=bot.id, status__in=ACTIVE_RUNS).order_by("created_at").first()
    advanced_feed = None
    if active:
        source, feed = active.context["source"], active.feed
        need = None
        if active.status == "OPEN":
            need = utc(active.last_exit_bar) + HOUR
        elif active.status == "READY":
            await AgentGroupRun.filter(id=active.id, status="READY").update(status="BLOCKED", reason="LEGACY_CANDIDATE")
            return
        await _feed_step(bot, source, feed, pause_mock=active.status in {"QUEUED", "ANALYZING"}, must_include=need)
        if active.status == "OPEN":
            advanced_feed = feed
            bars = await AgentGroupBar.filter(feed=feed, time__gt=active.last_exit_bar).order_by("time").limit(200)
            for bar in bars:
                if utc(bar.time) != need:
                    await AgentGroupRun.filter(id=active.id, status="OPEN").update(reason="MISSING_EXIT_CANDLE")
                    break
                await protect(active.id, bar.time, bar.ohlcv)
                need += HOUR
                if not await AgentGroupRun.filter(id=active.id, status="OPEN").exists():
                    break
        else:
            return
    if bot.mode != BotMode.SIMULATION or bot.status != BotStatus.RUNNING:
        return
    binding = await AgentGroupBinding.filter(bot_id=bot.id, group_id=group_id).exists()
    if not binding and not await GroupExecutionConfig.filter(group_id=group_id, account_id=bot.id, account_kind="paper").exists():
        return
    if await TradingSignal.filter(account_id=bot.id, status="PENDING").exists():
        return
    if not binding and not await BotStrategy.filter(bot_id=bot.id, is_active=True, status=StrategyStatus.ACTIVE_SIMULATION).exists():
        return
    strategy, version, source, risk = await configuration(bot)
    feed = feed_key(bot.id, source)
    if feed != advanced_feed:
        await _feed_step(bot, source, feed)
    bars = await history(feed, datetime.max.replace(tzinfo=timezone.utc), WARMUP + 120)
    if len(bars) < WARMUP + 1 or not continuous(bars):
        return
    bar_time = utc(bars[-1].time)
    if source["provider"] == "ccxt" and bar_time + 2 * HOUR <= now():
        return
    check_key = (feed, bar_time, version.id)
    if (
        _last_checked.get(bot.id) == check_key
        or await AgentGroupRun.filter(bot_ref=bot.id, feed=feed, bar_time=bar_time).exists()
    ):
        return
    if source["provider"] == "mock":
        news_profile = await resolve_news_profile(bot.news_config)
        if news_profile and news_profile.mode == "mock":
            await release_mock_news(news_profile, source["symbol"], bar_time.replace(tzinfo=None) + HOUR, max_events=1)
    result = await execute_python_signal(version.source_code, bars, risk, [source["symbol"]])
    signal, meta = result.get("signal") or {}, result.get("meta") or {}
    if result.get("status") != "COMPLETED":
        raise GroupError("The active Python strategy did not produce a valid result.")
    if meta.get("timeframe") != "1h" or [normalize_symbol(s) for s in meta.get("symbols", [])] != [source["symbol"]]:
        raise GroupError("The active Python artifact does not match the group feed.")
    if (
        signal.get("action") not in {"BUY", "SELL"}
        or signal.get("invalid_market")
    ):
        _last_checked[bot.id] = check_key
        return
    if signal.get("time") != bars[-1].time.isoformat():
        return
    direction = str(signal.get("direction") or "LONG").upper()
    if advanced_feed and signal["action"] == "BUY" and direction == "LONG":
        _last_checked[bot.id] = check_key
        return
    if (binding and strategy.source != "group_draft_promotion" and not advanced_feed
            and signal["action"] == "BUY" and direction == "LONG"):
        # Keep the review workflow for legacy bound strategies.
        return await queue_run(bot, group_id, strategy, version, source, risk, feed, bar_time, signal)
    # An evaluated active strategy enters the same registry as a research decision.
    task_id = uuid5(NAMESPACE_URL, f"quantagent:{bot.id}:{feed}:{bar_time.isoformat()}:{version.id}")
    await register_signal(group_id=group_id, task_id=task_id, origin="strategy", source=source,
        action=signal["action"], valid_until=now() + 2 * HOUR, reason=signal.get("reason") or "Active strategy",
        evidence_refs=[f"market:{feed}:{bar_time.isoformat()}", f"strategy:{version.id}"],
        bot_id=bot.id, direction=direction, strategy_version_id=version.id,
        route={"strategy_id": str(strategy.id), "strategy_hash": digest(version.source_code)})
    _last_checked[bot.id] = check_key


async def queue_run(bot, group_id, strategy, version, source, risk, feed, bar_time, trigger):
    async with in_transaction():
        fresh = await BotInstance.select_for_update().get(id=bot.id)
        if fresh.status != BotStatus.RUNNING or fresh.mode != BotMode.SIMULATION:
            return
        binding = await AgentGroupBinding.get_or_none(bot_id=bot.id, group_id=group_id).prefetch_related("group")
        if not binding or await AgentGroupRun.filter(bot_ref=bot.id, status__in=ACTIVE_RUNS).exists():
            return
        group = binding.group
        context = {
            "strategy_id": str(strategy.id),
            "strategy_hash": digest(version.source_code),
            "source": source,
            "risk": risk,
            "risk_hash": digest(risk),
            "trigger": {"reason": str(trigger.get("reason") or "")[:1500]},
            "roles": group.roles,
            "manifest": group.manifest,
        }
        try:
            context["routing"] = await contract.resolve_roles(group.roles)
        except GroupError as exc:
            await AgentGroupRun.get_or_create(
                bot_ref=bot.id,
                feed=feed,
                bar_time=bar_time,
                defaults={
                    "group_id": group_id,
                    "bot_id": bot.id,
                    "strategy_version_id": version.id,
                    "context": context,
                    "status": "BLOCKED",
                    "reason": str(exc),
                },
            )
            return
        account = await ensure_paper_account(fresh)
        context["account"] = {"currency": account.currency, "cash": str(account.current_cash)}
        news = await news_context_for_bot(fresh, source["symbol"], limit=5, up_to=bar_time + HOUR)
        context["news"] = [
            {
                key: str(row.get(key) or "")[:limit]
                for key, limit in (
                    ("id", 100),
                    ("headline", 300),
                    ("published_at", 60),
                    ("summary", 500),
                    ("source", 100),
                )
            }
            for row in news["events"]
        ]
        run, created = await AgentGroupRun.get_or_create(
            bot_ref=bot.id,
            feed=feed,
            bar_time=bar_time,
            defaults={
                "group_id": group_id,
                "bot_id": bot.id,
                "strategy_version_id": version.id,
                "context": context,
            },
        )
        if created:
            await record_event(
                fresh, "strategy_market_triggered", run_id=str(run.id), symbol=source["symbol"], group_mode=True
            )
            await record_event(fresh, "tick_enqueued", run_id=str(run.id), group_mode=True)


async def _finish(run, status, reason="", **more):
    await AgentGroupRun.filter(id=run.id, status="ANALYZING").update(
        status=status, reason=reason[:250], updated_at=now(), **more
    )


async def work_run(run_id):
    if not await AgentGroupRun.filter(id=run_id, status="QUEUED").update(status="ANALYZING", updated_at=now()):
        return
    run = await AgentGroupRun.get(id=run_id)
    role = None
    started = monotonic()
    try:
        if run.context["source"]["provider"] == "ccxt" and now() >= utc(run.bar_time) + 2 * HOUR:
            return await _finish(run, "BLOCKED", "RESEARCH_SIGNAL_STALE")
        version = await BotStrategyVersion.get_or_none(
            id=run.strategy_version_id, strategy_id=run.context["strategy_id"]
        )
        if not version or digest(version.source_code) != run.context["strategy_hash"]:
            raise GroupError("Snapshotted strategy changed or is unavailable.")
        bars = await history(run.feed, run.bar_time)
        if not bars or utc(bars[-1].time) != utc(run.bar_time):
            raise GroupError("Snapshotted market data is unavailable.")
        evidence = await backtest_evidence(run, version, bars)
        market = [[utc(bar.time).isoformat(), *pack(bar)] for bar in bars[-60:]]
        lessons = await lessons_for(run)
        lessons_map = {f"lesson:{row['id']}": row for row in lessons}
        run.context.update(evidence=evidence, market=market, lessons=lessons_map)
        await AgentGroupRun.filter(id=run.id, status="ANALYZING").update(context=run.context)
        if not evidence["passed"]:
            return await _finish(run, "BLOCKED", "BACKTEST_EVIDENCE_FAILED")
        refs = {
            "market": market,
            "backtest": evidence,
            **lessons_map,
            **{f"news:{row['id']}": row for row in run.context["news"]},
        }
        payload = {
            "as_of": (utc(run.bar_time) + HOUR).isoformat(),
            "manifest": run.context["manifest"],
            "source": run.context["source"],
            "risk": run.context["risk"],
            "account": run.context["account"],
            "trigger": run.context["trigger"],
            "evidence": refs,
            "shared_facts": await previous_facts(run),
            "instructions": "If a manifest preference is empty, choose the method yourself. Evidence references must be exact keys. "
            "Always cite market and backtest to claim a supported hypothesis, clear review, or PASS.",
        }
        for current in ROLES:
            if not await AgentGroupRun.filter(id=run.id, status="ANALYZING").exists():
                return
            role, started = current, monotonic()
            route = run.context["routing"][role]
            output, audit = await asyncio.wait_for(contract.invoke(role, route, payload), timeout=50)
            evidence_refs = set(output["evidence"])
            if not evidence_refs <= refs.keys():
                raise GroupError("Role referenced evidence outside this decision.")
            requires_support = role == "researcher" or output.get("verdict") in {"CLEAR", "PASS"}
            if requires_support and not {"market", "backtest"} <= evidence_refs:
                raise GroupError("Missing required market or backtest reference.")
            run.stages[role] = {"status": "OK", "output": output, **audit}
            await AgentGroupRun.filter(id=run.id, status="ANALYZING").update(stages=run.stages, updated_at=now())
            payload[role] = output
        if run.stages["reviewer"]["output"]["verdict"] != "CLEAR":
            return await _finish(run, "BLOCKED", "UNRESOLVED_REVIEW")
        judge = run.stages["judge"]["output"]["verdict"]
        if judge != "PASS":
            return await _finish(run, "DECLINED", judge)
        async with in_transaction():
            if not await AgentGroupRun.filter(id=run.id, status="ANALYZING").select_for_update().first():
                return
            group_signal = await register_signal(group_id=run.group_id, task_id=run.id, origin="strategy",
                source=run.context["source"], action="BUY", valid_until=now() + 2 * HOUR,
                reason=run.stages["judge"]["output"]["reason"], evidence_refs=sorted(evidence_refs), bot_id=run.bot_id,
                strategy_version_id=run.strategy_version_id,
                route={"strategy_id": run.context["strategy_id"], "strategy_hash": run.context["strategy_hash"],
                       "review_run_id": str(run.id)})
            await _finish(run, "SUBMITTED" if not group_signal.block_reason else "BLOCKED", group_signal.block_reason)
    except (GroupError, asyncio.TimeoutError) as exc:
        if role:
            route = run.context["routing"][role]
            run.stages[role] = {
                "status": "FAILED",
                "provider": route["name"],
                "model": route["model"],
                "elapsed_ms": round((monotonic() - started) * 1000),
                "reason": str(exc) or "Timed out.",
            }
        await _finish(run, "BLOCKED", str(exc) or "ROLE_TIMEOUT", stages=run.stages)
    except Exception as exc:
        log.warning("Group run %s failed (%s)", run.id, type(exc).__name__)
        await _finish(run, "BLOCKED", "RESEARCH_SERVICE_ERROR", stages=run.stages)


async def previous_facts(run):
    rows = (
        await AgentGroupRun.filter(
            group_id=run.group_id,
            status="CLOSED",
            feed=run.feed,
            strategy_version_id=run.strategy_version_id,
            last_exit_bar__lt=run.bar_time,
        )
        .order_by("-last_exit_bar")
        .limit(10)
    )
    return [{"run_id": str(row.id), "facts": row.recap["facts"]} for row in rows if row.recap.get("facts")][:3]


async def work_recap(run):
    # Claim before calling a model; a crashed recap still retains the QA-generated facts.
    pending = run.recap
    if not await AgentGroupRun.filter(id=run.id, recap_status="PENDING").update(
        recap_status="FACTS_ONLY", recap={**pending, "status": "FACTS_ONLY"}
    ):
        return
    route = run.context.get("routing", {}).get("judge")
    if not route:
        return
    forecast = {
        "facts": pending["facts"],
        "research": run.stages.get("researcher", {}).get("output"),
        "review": run.stages.get("reviewer", {}).get("output"),
        "judge": run.stages.get("judge", {}).get("output"),
    }
    try:
        output, audit = await asyncio.wait_for(
            contract.invoke("recap", route, forecast), timeout=50
        )
        await AgentGroupRun.filter(id=run.id).update(
            recap_status="COMPLETE", recap={**pending, **output, "status": "COMPLETE", "audit": audit}
        )
    except (GroupError, asyncio.TimeoutError):
        return


async def work_action(action):
    if not await AgentGroupAction.filter(id=action.id, status="QUEUED").update(status="RUNNING", updated_at=now()):
        return
    run = await AgentGroupRun.get(id=action.run_id)
    context = {
        "role": action.role,
        "task": action.instruction,
        "verified_facts": run.recap["facts"],
        "own_previous_output": run.stages.get(action.role, {}).get("output"),
        "original_evidence": run.context.get("evidence"),
    }
    try:
        output, audit = await asyncio.wait_for(
            contract.invoke("follow_up", run.context["routing"][action.role], context), timeout=50
        )
        status, result = "COMPLETE", {"unverified": output, "audit": audit}
    except (GroupError, asyncio.TimeoutError) as exc:
        status, result = "FAILED", {"reason": str(exc) or "Role timed out."}
    await AgentGroupAction.filter(id=action.id, status="RUNNING").update(status=status, result=result, updated_at=now())


async def process_signal(signal):
    if await expire_signal(signal.id):
        return
    bot = await BotInstance.get_or_none(id=signal.account_id)
    source, feed = signal.route["source"], signal.route["feed"]
    need = utc(datetime.fromisoformat(signal.route["next_bar"]))
    bar = await AgentGroupBar.get_or_none(feed=feed, time=need)
    if not bar and (source["provider"] == "mock" or need + HOUR <= now()):
        await _feed_step(bot, source, feed, must_include=need)
        bar = await AgentGroupBar.get_or_none(feed=feed, time=need)
    if bar:
        await execute_signal(signal.id, bar.time, bar.ohlcv)


async def sweep_market():
    async with _market_lock:
        bound = await AgentGroupBinding.all().prefetch_related("bot")
        for retired in _last_checked.keys() - {row.bot_id for row in bound}:
            del _last_checked[retired]
        # Keep protection running for positions opened on a prior configuration.
        group_by_bot = {binding.bot_id: binding.group_id for binding in bound}
        open_runs = await AgentGroupRun.filter(status="OPEN", bot_id__isnull=False)
        for run in open_runs:
            group_by_bot[run.bot_id] = run.group_id
        configs = await GroupExecutionConfig.filter(account_kind="paper", account_id__isnull=False)
        for cfg in configs:
            group_by_bot.setdefault(cfg.account_id, cfg.group_id)
        pending = await TradingSignal.filter(status="PENDING").order_by("created_at", "id").limit(200)
        for signal in pending:
            try:
                await asyncio.wait_for(process_signal(signal), timeout=30)
            except Exception as exc:
                log.warning("Group signal poll skipped %s (%s)", signal.id, type(exc).__name__)
        for bot_id, group_id in group_by_bot.items():
            try:
                bot = await BotInstance.get_or_none(id=bot_id)
                if bot:
                    await asyncio.wait_for(tick_bot(bot, group_id), timeout=90)
            except Exception as exc:
                log.warning("Group market poll skipped Bot %s (%s)", bot_id, type(exc).__name__)
        await deliver_feedback()
        # A registered holdout needs its original feed even if the operator stops or rebinds the Bot.
        for lesson in await AgentGroupLesson.filter(status="WAITING_WINDOW").prefetch_related("run"):
            run = lesson.run
            if await AgentGroupBar.filter(feed=run.feed, time__gte=utc(lesson.window_end) - HOUR).exists():
                continue
            if await AgentGroupRun.filter(bot_ref=run.bot_ref, feed=run.feed, status__in=ACTIVE_RUNS).exists():
                continue
            latest = await AgentGroupBar.filter(feed=run.feed).order_by("-time").first()
            if (
                latest
                and utc(latest.time) >= now().replace(minute=0, second=0, microsecond=0) - HOUR
                and run.context["source"]["provider"] == "ccxt"
            ):
                continue
            try:
                # Do not advance a running Mock replay twice in one sweep.
                bot = await BotInstance.get_or_none(id=run.bot_id) if run.bot_id else None
                if bot and bot.status == BotStatus.RUNNING and await AgentGroupBinding.filter(bot_id=bot.id).exists():
                    try:
                        _, _, source, _ = await configuration(bot)
                    except ValueError:
                        source = None
                    if source and feed_key(bot.id, source) == run.feed:
                        continue
                await asyncio.wait_for(_feed_step(None, run.context["source"], run.feed), timeout=90)
            except Exception as exc:
                log.warning("Group holdout poll skipped %s (%s)", lesson.id, type(exc).__name__)


async def recover_interrupted_work():
    stale = now() - timedelta(minutes=20)
    research = AgentGroupResearch.filter(status="ANALYZING", updated_at__lt=stale)
    # A configured role stage can run longer than the stale-work threshold.
    if active_dsh_work:
        research = research.exclude(id__in=list(active_dsh_work))
    await research.update(status="FAILED", reason="WORKER_INTERRUPTED")
    from quantagent.services.agent_group_workspace import recover_backtests

    await recover_backtests()
    await AgentGroupRun.filter(status="ANALYZING", updated_at__lt=stale).update(
        status="BLOCKED", reason="WORKER_INTERRUPTED"
    )
    await AgentGroupLesson.filter(status__in=["SCREENING", "EVALUATING"], updated_at__lt=stale).update(
        status="INSUFFICIENT", metrics={"reason": "Worker interrupted; the frozen window cannot be retried."}
    )

    await AgentGroupAction.filter(status="RUNNING", updated_at__lt=stale).update(
        status="FAILED", result={"reason": "Worker interrupted."}
    )


async def sweep_work():
    await recover_interrupted_work()
    run = await AgentGroupRun.filter(status="QUEUED").order_by("created_at").first()
    if run:
        await work_run(run.id)
    research = await AgentGroupResearch.filter(status="QUEUED", runtime="model_api").order_by("created_at").first()
    if research:
        await work_research(research.id)
    recap = await AgentGroupRun.filter(status="CLOSED", recap_status="PENDING").order_by("created_at").first()
    if recap and recap.recap.get("status") == "PENDING":
        await work_recap(recap)
    action = await AgentGroupAction.filter(status="QUEUED").order_by("created_at").first()
    if action:
        await work_action(action)
    lesson = await AgentGroupLesson.filter(status="QUEUED").order_by("created_at").first()
    if lesson:
        await work_lesson(lesson.id)
    else:
        waiting = await AgentGroupLesson.filter(status="WAITING_WINDOW").prefetch_related("run")
        for item in waiting:
            if await AgentGroupBar.filter(feed=item.run.feed, time__gte=utc(item.window_end) - HOUR).exists():
                await work_lesson(item.id)
                break


async def run_service():
    async def loop(fn, delay):
        while True:
            try:
                await fn()
            except Exception as exc:
                log.warning("Agent group worker %s failed (%s)", fn.__name__, type(exc).__name__)
            await asyncio.sleep(delay)

    from quantagent.services.agent_group_dsh import enqueue_closed_meetings, sweep_meetings

    # Single engine lifecycle, with compare-and-set claims and transactionally idempotent fills.
    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(loop(sweep_market, max(2, int(os.getenv("QUANTAGENT_GROUP_MARKET_POLL_SECONDS", "15")))))
        tasks.create_task(loop(sweep_work, 1))
        tasks.create_task(loop(enqueue_closed_meetings, 10))
        tasks.create_task(loop(sweep_meetings, 2))
