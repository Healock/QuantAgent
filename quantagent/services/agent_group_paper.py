from __future__ import annotations

from datetime import datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from uuid import UUID

from tortoise.transactions import in_transaction

from quantagent.models import (
    AgentGroupRun,
    BotEventLog,
    BotInstance,
    BotMode,
    BotPaperPosition,
    BotStatus,
    BotStrategy,
    BotStrategyVersion,
    LedgerEntryType,
    TradeLog,
    TradeResult,
)
from quantagent.models.execution import TradingSignal
from quantagent.services.agent_group_contract import (
    ACTIVE_RUNS,
    HOUR,
    MONEY,
    QUANTITY,
    GroupError,
    digest,
    utc,
    valid_ohlcv,
)
from quantagent.services.execution_signals import block_signal, emit, now, validate_route
from quantagent.services.paper_account import (
    ensure_paper_account,
    paper_account_config_for_bot,
    record_paper_trade,
)


def money(value) -> Decimal:
    return Decimal(str(value)).quantize(MONEY)


def profile(bot: BotInstance) -> dict:
    risk = bot.risk_config or {}
    paper = paper_account_config_for_bot(bot)
    directions = list(risk.get("allowed_directions") or ["LONG"])
    # Snapshot the same fee and effective long-only execution policy for both evaluation arms.
    return {
        "fee_rate": float(paper["fee_rate"]),
        "currency": paper["currency"],
        "max_position_pct": float(risk.get("max_position_pct", 0.10)),
        "max_daily_loss_pct": float(risk.get("max_daily_loss_pct", 0.20)),
        "max_consecutive_losses": int(risk.get("max_consecutive_losses", 3)),
        "allowed_directions": ["LONG"] if "LONG" in directions else [],
        "allowed_symbols": sorted(str(s).upper().replace("/", "_") for s in (bot.allowed_symbols or [])),
        "default_leverage": 1,
        "max_leverage": 1,
    }


async def assert_flat(bot_id) -> None:
    if await BotPaperPosition.filter(bot_id=bot_id).exclude(quantity=0).exists():
        raise GroupError("The Bot must be flat.")
    if await AgentGroupRun.filter(bot_ref=bot_id, status__in=ACTIVE_RUNS).exists():
        raise GroupError("The Bot has an active group decision or position.")


def exit_for_bar(values: list, stop: Decimal, target: Decimal):
    o, high, low, _, _ = map(money, values)
    if o < stop:
        return o, "STOP_GAP"
    if low <= stop:
        return stop, "STOP"
    if high >= target:
        return target, "TARGET"
    return None


async def _block(run: AgentGroupRun, reason: str) -> None:
    run.status, run.reason = "BLOCKED", reason
    await run.save(update_fields=["status", "reason", "updated_at"])


async def enter(run_id, bar_time: datetime, values: list) -> None:
    """Retire a pre-beta READY row without acquiring paper exposure."""
    async with in_transaction():
        run = await AgentGroupRun.select_for_update().get_or_none(id=run_id, status="READY")
        if run:
            await _block(run, "LEGACY_CANDIDATE")


async def _enter(run_id, bar_time: datetime, values: list, signal, stop, target) -> None:
    async with in_transaction():
        candidate = await AgentGroupRun.get(id=run_id)
        if not candidate.bot_id:
            return
        # The same row serializes binding, group lifecycle and fills for this account.
        bot = await BotInstance.select_for_update().get(id=candidate.bot_id)
        run = await AgentGroupRun.select_for_update().get(id=run_id)
        close_at = utc(bar_time) + HOUR
        if run.status != "READY" or close_at <= utc(run.ready_after):
            return
        if close_at > utc(run.ready_after) + 2 * HOUR:
            return await _block(run, "ENTRY_EXPIRED")
        if bot.status != BotStatus.RUNNING or bot.mode != BotMode.SIMULATION:
            return await _block(run, "BOT_NOT_RUNNING_PAPER")
        risk = profile(bot)
        if digest(risk) != run.context["risk_hash"]:
            return await _block(run, "RISK_CHANGED")
        symbol = run.context["source"]["symbol"]
        if "LONG" not in risk["allowed_directions"] or (
            risk["allowed_symbols"] and symbol not in risk["allowed_symbols"]
        ):
            return await _block(run, "SYMBOL_OR_DIRECTION_BLOCKED")
        if (
            not 0 < risk["max_position_pct"] <= 1
            or not 0 < risk["max_daily_loss_pct"] <= 1
            or risk["max_consecutive_losses"] < 1
        ):
            return await _block(run, "INVALID_RISK_LIMITS")
        if await BotPaperPosition.filter(bot_id=bot.id).exclude(quantity=0).exists():
            return await _block(run, "POSITION_EXISTS")
        price = money(values[3])
        stop, target = money(stop), money(target)
        if not 0 < stop < price < target:
            return await _block(run, "INVALID_ENTRY_PROTECTION")
        account = await ensure_paper_account(bot)
        if account.currency != risk["currency"] or not symbol.endswith("_" + account.currency):
            return await _block(run, "UNSUPPORTED_QUOTE_CURRENCY")
        day = close_at.replace(hour=0, minute=0, second=0, microsecond=0)
        day_fills = await AgentGroupRun.filter(
            bot_ref=bot.id,
            status="CLOSED",
            last_exit_bar__gte=day - HOUR,
            last_exit_bar__lt=day + timedelta(days=1) - HOUR,
        ).values_list("settlement", flat=True)
        daily_losses = sum((max(Decimal(0), -Decimal(row["net_pnl"])) for row in day_fills), Decimal(0))
        recent = (
            await AgentGroupRun.filter(
                bot_ref=bot.id, status="CLOSED", last_exit_bar__gte=day - HOUR, last_exit_bar__lte=bar_time
            )
            .order_by("-last_exit_bar")
            .limit(min(risk["max_consecutive_losses"], 100))
            .values_list("settlement", flat=True)
        )
        streak_limit = min(risk["max_consecutive_losses"], 100)
        if len(recent) >= streak_limit and all(Decimal(row["net_pnl"]) < 0 for row in recent):
            return await _block(run, "CONSECUTIVE_LOSS_LIMIT")
        fee = Decimal(str(risk["fee_rate"]))
        max_cost = account.current_cash * Decimal(str(risk["max_position_pct"]))
        available_loss = account.current_cash * Decimal(str(risk["max_daily_loss_pct"])) - daily_losses
        if available_loss <= 0 or max_cost <= 0:
            return await _block(run, "PAPER_BUDGET_EXHAUSTED")
        unit_loss = price - stop + fee * (price + stop)
        quantity = min(max_cost / (price * (1 + fee)), available_loss / unit_loss).quantize(
            QUANTITY, rounding=ROUND_DOWN
        )
        if quantity <= 0 or money(quantity * price) <= 0:
            return await _block(run, "ORDER_BELOW_PRECISION")
        await emit(signal, "risk_decision", decision="APPROVED")
        trade = await TradeLog.create(
            bot=bot,
            symbol=symbol,
            direction="LONG",
            entry_price=price,
            reasoning=signal.reason,
            market_context={"source": "agent_group", "run_id": str(run.id), "signal_id": str(signal.id)},
            indicators={},
        )
        ledger = await record_paper_trade(bot, trade, "BUY", symbol, quantity, price, {"group_run_id": str(run.id)})
        if ledger.entry_type != LedgerEntryType.BUY:
            raise GroupError("Paper ledger rejected the validated opening fill.")
        signal.status = "FILLED"
        await signal.save(update_fields=["status", "updated_at"])
        await emit(signal, "fill", side="BUY", price=str(price), quantity=str(quantity), filled_at=close_at.isoformat(), trade_id=str(trade.id))
        await emit(signal, "ledger", ledger_id=str(ledger.id), fee=str(ledger.fee), cash_after=str(ledger.cash_after))
        run.trade = trade
        run.status = "OPEN"
        run.last_exit_bar = bar_time
        run.settlement = {
            "entry_at": close_at.isoformat(),
            "entry_price": str(price),
            "entry_fee": str(ledger.fee),
            "entry_ledger_id": str(ledger.id),
            "quantity": str(quantity),
            "stop": str(stop),
            "target": str(target),
        }
        await run.save()
        await BotEventLog.create(
            bot=bot,
            event_type="trade_created",
            payload={"run_id": str(run.id), "trade_id": str(trade.id), "mode": "SIMULATION"},
        )
        await BotEventLog.create(
            bot=bot,
            event_type="paper_ledger_entry",
            payload={"run_id": str(run.id), "ledger_id": str(ledger.id), "side": "BUY"},
        )


async def protect(run_id, bar_time: datetime, values: list) -> None:
    async with in_transaction():
        candidate = await AgentGroupRun.get(id=run_id)
        if not candidate.bot_id:
            return
        bot = await BotInstance.select_for_update().get(id=candidate.bot_id)
        run = await AgentGroupRun.select_for_update().get(id=run_id)
        if bot.mode != BotMode.SIMULATION or run.status != "OPEN" or utc(bar_time) <= utc(run.last_exit_bar):
            return
        if utc(bar_time) != utc(run.last_exit_bar) + HOUR:
            return  # Do not skip a missing candle that might have hit protection.
        position = run.settlement
        outcome = exit_for_bar(values, Decimal(position["stop"]), Decimal(position["target"]))
        run.last_exit_bar = bar_time
        run.reason = ""
        if not outcome:
            await run.save(update_fields=["last_exit_bar", "reason", "updated_at"])
            return
        await _settle(bot, run, bar_time, outcome)


async def _settle(bot, run, bar_time, outcome, closing_signal=None):
    position = run.settlement
    price, reason = outcome
    quantity = Decimal(position["quantity"])
    trade = await TradeLog.get(id=run.trade_id)
    current = await BotPaperPosition.select_for_update().get_or_none(bot_id=bot.id, symbol=trade.symbol)
    if not current or current.side != "LONG" or current.quantity != quantity:
        # Never let a close turn into a short or consume a position unrelated to this run.
        await AgentGroupRun.filter(id=run.id, status="OPEN").update(reason="PAPER_POSITION_MISMATCH")
        return False
    ledger = await record_paper_trade(
        bot,
        trade,
        "SELL",
        trade.symbol,
        quantity,
        price,
        {"group_run_id": str(run.id), "exit_reason": reason},
        fee_rate=Decimal(str(run.context["risk"]["fee_rate"])),
    )
    if ledger.entry_type != LedgerEntryType.SELL:
        raise GroupError("Paper ledger rejected the validated closing fill.")
    entry_price = Decimal(position["entry_price"])
    net = money((price - entry_price) * quantity - Decimal(position["entry_fee"]) - ledger.fee)
    closed = utc(bar_time) + HOUR
    trade.exit_price, trade.closed_at = price, closed
    trade.pnl_percent = float(net / (entry_price * quantity) * 100)
    trade.result = TradeResult.LOSS if net < 0 else (TradeResult.WIN if net > 0 else TradeResult.FLAT)
    await trade.save(update_fields=["exit_price", "closed_at", "pnl_percent", "result"])
    run.status = "CLOSED"
    run.settlement = {
        **position,
        "exit_at": closed.isoformat(),
        "exit_price": str(price),
        "exit_fee": str(ledger.fee),
        "exit_ledger_id": str(ledger.id),
        "net_pnl": str(net),
        "exit_reason": reason,
    }
    if net < 0:
        run.recap_status = "PENDING"
        run.recap = {"status": "PENDING", "facts": run.settlement, "hypotheses": [], "actions": {}}
    await run.save()
    await BotEventLog.create(
        bot=bot,
        event_type="paper_ledger_entry",
        payload={"run_id": str(run.id), "ledger_id": str(ledger.id), "side": "SELL"},
    )
    await BotEventLog.create(
        bot=bot,
        event_type="pnl_updated",
        payload={"run_id": str(run.id), "trade_id": str(trade.id), "net_pnl": str(net)},
    )
    opening_signal = await TradingSignal.select_for_update().get_or_none(id=run.id)
    if opening_signal:
        opening_signal.status = "SETTLED"
        await opening_signal.save(update_fields=["status", "updated_at"])
        if not closing_signal:
            await emit(opening_signal, "fill", side="SELL", price=str(price), quantity=str(quantity),
                       filled_at=closed.isoformat(), trade_id=str(trade.id), reason=reason)
            await emit(opening_signal, "ledger", ledger_id=str(ledger.id), fee=str(ledger.fee), cash_after=str(ledger.cash_after))
        await emit(opening_signal, "settlement", trade_id=str(trade.id), **run.settlement)
    if closing_signal:
        closing_signal.status = "SETTLED"
        await closing_signal.save(update_fields=["status", "updated_at"])
        await emit(closing_signal, "risk_decision", decision="APPROVED")
        await emit(closing_signal, "fill", side="SELL", price=str(price), quantity=str(quantity), filled_at=closed.isoformat(), trade_id=str(trade.id))
        await emit(closing_signal, "ledger", ledger_id=str(ledger.id), fee=str(ledger.fee), cash_after=str(ledger.cash_after))
        await emit(closing_signal, "settlement", trade_id=str(trade.id), **run.settlement)
    return True


async def _locked_signal(signal_id):
    candidate = await TradingSignal.get_or_none(id=signal_id, status="PENDING")
    if not candidate:
        return None, None
    bot = await BotInstance.select_for_update().get_or_none(id=candidate.account_id)
    signal = await TradingSignal.select_for_update().get_or_none(id=signal_id, status="PENDING")
    if not signal:
        return None, None
    reason = await validate_route(signal, bot) if bot else "ACCOUNT_ROUTE_REVOKED"
    if reason:
        await block_signal(signal, reason)
        return None, None
    if bot.status != BotStatus.RUNNING:
        await block_signal(signal, "BOT_NOT_RUNNING_PAPER")
        return None, None
    return bot, signal


async def expire_signal(signal_id):
    async with in_transaction():
        _, signal = await _locked_signal(signal_id)
        return signal is None


async def execute_signal(signal_id, bar_time, values):
    from quantagent.services.agent_group_service import account_market_source

    async with in_transaction():
        bot, signal = await _locked_signal(signal_id)
        if not signal:
            return
        bar_time = utc(bar_time)
        close_at = bar_time + HOUR
        if bar_time.isoformat() != signal.route["next_bar"]:
            return
        source = signal.route["source"]
        if source["provider"] == "ccxt" and close_at > now():
            return
        if (source["provider"] == "ccxt" and (close_at <= utc(signal.ready_at) or close_at > utc(signal.valid_until)
                                            or now() >= close_at + HOUR)) or not valid_ohlcv(values):
            return await block_signal(signal, "MARKET_DATA_STALE_OR_INVALID")
        try:
            current_source = await account_market_source(bot, signal.symbol)
        except (ValueError, KeyError):
            current_source = None
        if current_source != source:
            return await block_signal(signal, "SOURCE_CHANGED")
        if signal.strategy_version_id:
            version = await BotStrategyVersion.get_or_none(id=signal.strategy_version_id)
            if not version or digest(version.source_code) != signal.route.get("strategy_hash") or not await BotStrategy.filter(
                id=signal.route.get("strategy_id"), bot_id=bot.id, is_active=True,
                current_version_id=signal.strategy_version_id, status="ACTIVE_SIMULATION",
            ).exists():
                return await block_signal(signal, "STRATEGY_CHANGED")
        if signal.intent == "CLOSE":
            return await _close_signal(bot, signal, bar_time, values)
        if signal.intent != "OPEN" or signal.direction != "LONG":
            return await block_signal(signal, "UNSUPPORTED_EXECUTION_SHAPE")
        if await AgentGroupRun.filter(bot_ref=bot.id, status="OPEN").exists():
            return await block_signal(signal, "POSITION_EXISTS")
        if await AgentGroupRun.filter(bot_ref=bot.id, feed=signal.route["feed"], bar_time=bar_time).exists():
            return await block_signal(signal, "BAR_ALREADY_USED")
        risk = profile(bot)
        try:
            stop_pct = Decimal(str((bot.risk_config or {}).get("stop_loss_pct", "0.02")))
            target_pct = Decimal(str((bot.risk_config or {}).get("take_profit_pct", "0.04")))
        except ArithmeticError:
            return await block_signal(signal, "INVALID_ENTRY_PROTECTION")
        if not (stop_pct.is_finite() and target_pct.is_finite() and 0 < stop_pct < 1 and 0 < target_pct <= 1):
            return await block_signal(signal, "INVALID_ENTRY_PROTECTION")
        price = money(values[3])
        review_id = signal.route.get("review_run_id")
        review = await AgentGroupRun.get_or_none(id=review_id, group_id=signal.group_id, bot_ref=bot.id,
                                                status="SUBMITTED") if review_id else None
        run = await AgentGroupRun.create(id=signal.id, group_id=signal.group_id, bot_id=bot.id, bot_ref=bot.id,
            # Older run records require a UUID here. The formal signal stores NULL for direct research decisions.
            strategy_version_id=signal.strategy_version_id or UUID(int=0), feed=signal.route["feed"],
            bar_time=bar_time, status="READY", ready_after=bar_time,
            context={**(review.context if review else {}), "source": source, "risk": risk, "risk_hash": digest(risk)},
            stages=review.stages if review else {},
        )
        await _enter(run.id, bar_time, values, signal, price * (1 - stop_pct), price * (1 + target_pct))
        run = await AgentGroupRun.get(id=signal.id)
        if run.status != "OPEN":
            await block_signal(signal, run.reason or "ENTRY_REJECTED")


async def _close_signal(bot, signal, bar_time, values):
    run = await AgentGroupRun.select_for_update().filter(group_id=signal.group_id, bot_id=bot.id, status="OPEN").first()
    if not run or run.context.get("source", {}).get("symbol") != signal.symbol:
        return await block_signal(signal, "NO_PROTECTED_LONG")
    if run.feed != signal.route["feed"] or utc(run.last_exit_bar) + HOUR < bar_time:
        return await block_signal(signal, "MISSING_PROTECTION_CANDLE")
    if bar_time <= utc(run.bar_time) or bar_time < utc(run.last_exit_bar):
        return await block_signal(signal, "STALE_CLOSE_CANDLE")
    position = run.settlement
    protected = exit_for_bar(values, Decimal(position["stop"]), Decimal(position["target"]))
    if protected:
        if await _settle(bot, run, bar_time, protected):
            return await block_signal(signal, "POSITION_CLOSED_BY_PROTECTION")
        return await block_signal(signal, "PAPER_POSITION_MISMATCH")
    if not await _settle(bot, run, bar_time, (money(values[3]), "SIGNAL_CLOSE"), closing_signal=signal):
        return await block_signal(signal, "PAPER_POSITION_MISMATCH")
