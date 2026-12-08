from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from math import isfinite

from quantagent.models import (
    AgentGroupBar,
    AgentGroupLesson,
    AgentGroupRun,
    BotStrategyVersion,
)
from quantagent.services.agent_group_contract import HOUR, GroupError, digest, utc
from quantagent.services.python_strategy_runtime import execute_python_backtest
from quantagent.services.strategy_engine import Candle

HISTORY = 5000
WARMUP = 240
MIN_TRADES = 30
WINDOW = timedelta(days=90)


def bar_as_candle(row: AgentGroupBar) -> Candle:
    return Candle(
        time=utc(row.time).replace(tzinfo=None),
        open=row.ohlcv[0],
        high=row.ohlcv[1],
        low=row.ohlcv[2],
        close=row.ohlcv[3],
        volume=row.ohlcv[4],
    )


async def history(feed, until, limit=HISTORY) -> list[Candle]:
    rows = await AgentGroupBar.filter(feed=feed, time__lte=until).order_by("-time").limit(limit)
    return [bar_as_candle(row) for row in reversed(rows)]


def continuous(candles: list[Candle]) -> bool:
    return all(right.time - left.time == HOUR for left, right in zip(candles, candles[1:]))


async def evaluate(code, candles, risk, symbol, feed, start) -> dict:
    if not code or len(candles) < WARMUP + 1 or not continuous(candles):
        raise GroupError("Backtest has insufficient or discontinuous historical evidence.")
    metrics, _, result = await execute_python_backtest(
        code, candles, risk, feed, [symbol], evaluation_start_at=start, paper_group=True
    )
    if result.get("status") != "COMPLETED":
        raise GroupError("The strategy sandbox did not complete the backtest.")
    if metrics.get("paper_policy") != "agent_group_v1":
        raise GroupError("Rebuild the strategy sandbox: its group backtest policy is unavailable.")
    meta = result.get("meta") or {}
    if meta.get("timeframe") != "1h" or [str(s).upper().replace("/", "_") for s in meta.get("symbols", [])] != [symbol]:
        raise GroupError("The backtested strategy has a different symbol or timeframe.")
    if not metrics.get("evaluation_start") or utc(datetime.fromisoformat(metrics["evaluation_start"])) != utc(start):
        raise GroupError("The backtest did not evaluate the whole assigned window.")
    rows = result.get("trades") or []
    losses = {}
    violations = 0
    for row in rows:
        pnl = float(row["pnl_percent"]) / 100
        day = (utc(datetime.fromisoformat(row["closed_at"])) + HOUR).date().isoformat()
        if (
            not isfinite(pnl)
            or row["direction"] != "LONG"
            or float(row["leverage"]) != 1
            or float(row["position_pct"]) > risk["max_position_pct"]
            or not 0 < float(row["stop_loss_price"]) < float(row["entry_price"]) < float(row["take_profit_price"])
        ):
            violations += 1
        losses[day] = losses.get(day, 0.0) + max(0, -pnl)
    violations += sum(amount > risk["max_daily_loss_pct"] for amount in losses.values())
    stats = {
        "net_return": float(metrics["net_return"]),
        "max_drawdown": abs(float(metrics["max_drawdown"])),
        "trade_count": sum(row.get("reason") != "end of backtest" for row in rows),
        "risk_violations": violations,
        "fee_rate": float(metrics["fee_rate"]),
    }
    if not all(isfinite(value) for value in stats.values()) or stats["fee_rate"] != risk["fee_rate"]:
        raise GroupError("Invalid backtest metrics or inconsistent fees.")
    return {**stats, "start": utc(start).isoformat(), "end": utc(candles[-1].time).isoformat()}


async def backtest_evidence(run, version, bars) -> dict:
    prior = (
        await AgentGroupRun.filter(
            bot_ref=run.bot_ref,
            group_id=run.group_id,
            feed=run.feed,
            strategy_version_id=run.strategy_version_id,
            bar_time__lt=run.bar_time,
            bar_time__gte=run.bar_time - timedelta(days=7),
        )
        .order_by("-bar_time")
        .limit(20)
    )
    for item in prior:
        if (
            item.context.get("risk_hash") == run.context["risk_hash"]
            and item.context.get("strategy_hash") == run.context["strategy_hash"]
            and item.context.get("evidence", {}).get("passed")
        ):
            return item.context["evidence"]
    if len(bars) < 1000 or not continuous(bars):
        raise GroupError("At least 1,000 contiguous closed bars are needed for backtest evidence.")
    risk, symbol = run.context["risk"], run.context["source"]["symbol"]
    span = (len(bars) - WARMUP) // 3
    windows = []
    for index in range(3):
        first = WARMUP + index * span
        last = WARMUP + (index + 1) * span if index < 2 else len(bars)
        # Warm-up only uses earlier candles; embargo one bar before each scored segment.
        windows.append(
            await evaluate(
                version.source_code, bars[first - WARMUP : last], risk, symbol, run.feed, bars[first + 1].time
            )
        )
    total = sum(window["trade_count"] for window in windows)
    passed = (
        total >= MIN_TRADES
        and all(w["risk_violations"] == 0 and w["trade_count"] > 0 for w in windows)
        and sum(w["net_return"] >= 0 for w in windows) >= 2
        and sum(w["net_return"] for w in windows) > 0
    )
    return {
        "passed": passed,
        "trade_count": total,
        "windows": windows,
        "embargo_bars": 1,
        "source": run.context["source"],
        "as_of": utc(run.bar_time).isoformat(),
        "origin_run_id": str(run.id),
        "input_hash": digest([(bar.time, bar.open, bar.high, bar.low, bar.close, bar.volume) for bar in bars]),
    }


def promote(baseline: dict, candidate: dict) -> str:
    if min(baseline["trade_count"], candidate["trade_count"]) < MIN_TRADES:
        return "INSUFFICIENT"
    if (
        candidate["net_return"] > baseline["net_return"]
        and candidate["max_drawdown"] <= baseline["max_drawdown"]
        and candidate["risk_violations"] == 0
    ):
        return "VERIFIED"
    return "REJECTED"


async def lessons_for(run) -> list[dict]:
    rows = (
        await AgentGroupLesson.filter(
            run__group_id=run.group_id,
            run__strategy_version_id=run.strategy_version_id,
            status="VERIFIED",
            window_end__lte=run.bar_time,
        )
        .order_by("-window_end")
        .limit(30)
        .prefetch_related("run")
    )
    return [
        {"id": str(row.id), "hypothesis": row.hypothesis, "results": row.metrics["final"]}
        for row in rows
        if row.run.context["source"] == run.context["source"]
        and row.run.context["risk_hash"] == run.context["risk_hash"]
    ][:5]


async def work_lesson(lesson_id) -> None:
    lesson = await AgentGroupLesson.get(id=lesson_id).prefetch_related("run")
    initial = lesson.status == "QUEUED"
    if not initial and lesson.status != "WAITING_WINDOW":
        return
    run = lesson.run
    newest = await AgentGroupBar.filter(feed=run.feed).order_by("-time").first()
    if not newest or (not initial and utc(newest.time) + HOUR < utc(lesson.window_end)):
        return
    working = "SCREENING" if initial else "EVALUATING"
    if not await AgentGroupLesson.filter(id=lesson.id, status=lesson.status).update(
        status=working, updated_at=datetime.now(timezone.utc)
    ):
        return
    lesson.status = working
    risk, symbol = lesson.snapshot["risk"], run.context["source"]["symbol"]
    try:
        if initial:
            cutoff = utc(run.last_exit_bar)
            bars = await history(run.feed, cutoff)
            if len(bars) < 1000:
                raise GroupError("Not enough pre-freeze data.")
            # The earlier 70% is available for development, the later 30% is the initial screen.
            start = bars[int(len(bars) * 0.70)].time
        else:
            end = utc(lesson.window_end)
            start = utc(lesson.freeze_at)
            bars = await history(run.feed, end - HOUR, limit=int(WINDOW / HOUR) + WARMUP)
            if (
                len(bars) != int(WINDOW / HOUR) + WARMUP
                or utc(bars[0].time) != start - WARMUP * HOUR
                or utc(bars[-1].time) != end - HOUR
                or not continuous(bars)
            ):
                raise GroupError("Final window is incomplete; gaps or missing warm-up data cannot be substituted.")
        baseline, candidate = await _pair(lesson, bars, risk, symbol, start)
        pair = {
            "baseline": baseline,
            "candidate": candidate,
            "input_hash": digest([(bar.time, bar.open, bar.high, bar.low, bar.close, bar.volume) for bar in bars]),
        }
        if initial:
            lesson.metrics = {"screen": pair}
            if (
                candidate["risk_violations"]
                or candidate["net_return"] <= baseline["net_return"]
                or not candidate["trade_count"]
            ):
                lesson.status = "REJECTED"
                lesson.metrics["reason"] = (
                    "Historical screen: the candidate did not improve net return with completed, compliant trades."
                )
            else:
                newest = await AgentGroupBar.filter(feed=run.feed).order_by("-time").first()
                now = datetime.now(timezone.utc)
                next_real_hour = now.replace(minute=0, second=0, microsecond=0) + HOUR
                lesson.freeze_at = utc(newest.time) + HOUR
                if run.context["source"]["provider"] == "ccxt":
                    lesson.freeze_at = max(lesson.freeze_at, next_real_hour)
                lesson.window_end = lesson.freeze_at + WINDOW
                lesson.status = "WAITING_WINDOW"
        else:
            lesson.metrics = {**lesson.metrics, "final": pair}
            lesson.status = promote(baseline, candidate)
            if lesson.status == "INSUFFICIENT":
                lesson.metrics["reason"] = "Both arms must complete at least 30 trades in the registered window."
            else:
                failures = []
                if candidate["net_return"] <= baseline["net_return"]:
                    failures.append("net return did not improve")
                if candidate["max_drawdown"] > baseline["max_drawdown"]:
                    failures.append("drawdown increased")
                if candidate["risk_violations"]:
                    failures.append("candidate had risk violations")
                lesson.metrics["reason"] = (
                    "; ".join(failures)
                    if failures
                    else "Net return improved with no additional drawdown or risk violations."
                )
    except (GroupError, asyncio.TimeoutError) as exc:
        lesson.metrics = {**lesson.metrics, "reason": str(exc) or "Strategy sandbox timed out."}
        lesson.status = "INSUFFICIENT"
    except Exception:
        lesson.metrics = {**lesson.metrics, "reason": "Backtest service failed; this result cannot establish evidence."}
        lesson.status = "INSUFFICIENT"
    await lesson.save()


async def _pair(lesson, bars, risk, symbol, start):
    versions = await BotStrategyVersion.filter(id__in=[lesson.run.strategy_version_id, lesson.candidate_version_id])
    codes = {str(version.id): version.source_code for version in versions}
    a = codes.get(str(lesson.run.strategy_version_id))
    b = codes.get(str(lesson.candidate_version_id))
    if (
        not a
        or not b
        or digest(a) != lesson.snapshot["baseline_hash"]
        or digest(b) != lesson.snapshot["candidate_hash"]
    ):
        raise GroupError("A snapshotted strategy artifact changed or became unavailable.")
    return (
        await evaluate(a, bars, risk, symbol, lesson.run.feed, start),
        await evaluate(b, bars, risk, symbol, lesson.run.feed, start),
    )
