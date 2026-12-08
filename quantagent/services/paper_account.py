from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from quantagent.models.bot_instance import BotInstance
from quantagent.models.paper_account import BotPaperAccount, BotPaperLedgerEntry, BotPaperPosition, LedgerEntryType
from quantagent.models.trade_log import TradeLog


DEFAULT_INITIAL_CASH = Decimal("10000")
DEFAULT_FEE_RATE = Decimal("0.001")


def _decimal_or_default(value: Any, default: Decimal) -> Decimal:
    try:
        return Decimal(str(value))
    except Exception:
        return default


def normalize_paper_config(value: dict[str, Any] | None, risk_config: dict[str, Any] | None = None) -> dict[str, Any]:
    raw = value if isinstance(value, dict) else {}
    risk = risk_config if isinstance(risk_config, dict) else {}

    initial_cash = _decimal_or_default(raw.get("initial_cash"), DEFAULT_INITIAL_CASH)
    if initial_cash <= 0:
        initial_cash = DEFAULT_INITIAL_CASH

    currency = str(raw.get("currency") or "USDT").strip().upper()
    if not currency or len(currency) > 12:
        currency = "USDT"

    fee_source = raw.get("fee_rate", risk.get("fee_rate", DEFAULT_FEE_RATE))
    fee_rate = _decimal_or_default(fee_source, DEFAULT_FEE_RATE)
    if fee_rate < 0 or fee_rate > Decimal("0.05"):
        fee_rate = DEFAULT_FEE_RATE

    return {
        "initial_cash": initial_cash,
        "currency": currency,
        "fee_rate": fee_rate,
    }


def serialize_paper_config(config: dict[str, Any]) -> dict[str, Any]:
    normalized = normalize_paper_config(config)
    return {
        "initial_cash": float(normalized["initial_cash"]),
        "currency": normalized["currency"],
        "fee_rate": float(normalized["fee_rate"]),
    }


def paper_account_config_for_bot(bot: BotInstance) -> dict[str, Any]:
    return normalize_paper_config(
        getattr(bot, "paper_config", None),
        getattr(bot, "risk_config", None),
    )


def _empty_position_state() -> dict[str, Any]:
    return {
        "side": "FLAT",
        "quantity": Decimal("0"),
        "average_price": Decimal("0"),
        "realized_pnl": Decimal("0"),
    }


def apply_paper_fill_to_position_state(
    state: dict[str, Any] | None,
    side: str,
    quantity: Decimal,
    price: Decimal,
    *,
    allow_short: bool,
) -> dict[str, Any]:
    current = dict(_empty_position_state())
    if isinstance(state, dict):
        current.update(state)
    current["quantity"] = _decimal_or_default(current.get("quantity"), Decimal("0"))
    current["average_price"] = _decimal_or_default(current.get("average_price"), Decimal("0"))
    current["realized_pnl"] = _decimal_or_default(current.get("realized_pnl"), Decimal("0"))
    current["side"] = str(current.get("side") or "FLAT").upper()
    if current["quantity"] <= 0:
        current["side"] = "FLAT"
        current["average_price"] = Decimal("0")

    side_upper = side.upper()
    if quantity <= 0 or price <= 0:
        return {**current, "rejected": True, "reason": "Paper fill quantity and price must be positive."}

    if side_upper == "BUY":
        if current["side"] in {"FLAT", "LONG"}:
            total_qty = current["quantity"] + quantity
            average = ((current["average_price"] * current["quantity"]) + (price * quantity)) / total_qty
            return {**current, "side": "LONG", "quantity": total_qty, "average_price": average, "rejected": False}
        closing = min(quantity, current["quantity"])
        realized = (current["average_price"] - price) * closing
        remaining_short = current["quantity"] - closing
        if quantity > closing:
            long_qty = quantity - closing
            return {
                **current,
                "side": "LONG",
                "quantity": long_qty,
                "average_price": price,
                "realized_pnl": current["realized_pnl"] + realized,
                "rejected": False,
            }
        return {
            **current,
            "side": "SHORT" if remaining_short > 0 else "FLAT",
            "quantity": remaining_short,
            "average_price": current["average_price"] if remaining_short > 0 else Decimal("0"),
            "realized_pnl": current["realized_pnl"] + realized,
            "rejected": False,
        }

    if side_upper == "SELL":
        if current["side"] in {"FLAT", "SHORT"}:
            if not allow_short and current["side"] == "FLAT":
                return {**current, "rejected": True, "reason": "Naked paper short is not enabled for this Bot."}
            total_qty = current["quantity"] + quantity
            average = ((current["average_price"] * current["quantity"]) + (price * quantity)) / total_qty
            return {**current, "side": "SHORT", "quantity": total_qty, "average_price": average, "rejected": False}
        closing = min(quantity, current["quantity"])
        realized = (price - current["average_price"]) * closing
        remaining_long = current["quantity"] - closing
        if quantity > closing:
            if not allow_short:
                return {
                    **current,
                    "rejected": True,
                    "reason": "Naked paper short is not enabled for this Bot.",
                }
            short_qty = quantity - closing
            return {
                **current,
                "side": "SHORT",
                "quantity": short_qty,
                "average_price": price,
                "realized_pnl": current["realized_pnl"] + realized,
                "rejected": False,
            }
        return {
            **current,
            "side": "LONG" if remaining_long > 0 else "FLAT",
            "quantity": remaining_long,
            "average_price": current["average_price"] if remaining_long > 0 else Decimal("0"),
            "realized_pnl": current["realized_pnl"] + realized,
            "rejected": False,
        }

    return {**current, "rejected": True, "reason": f"Unsupported paper fill side: {side}."}


def bot_allows_paper_short(bot: BotInstance) -> bool:
    risk_config = getattr(bot, "risk_config", None) or {}
    directions = risk_config.get("allowed_directions") or []
    return "SHORT" in {str(item).upper() for item in directions}


async def ensure_paper_account(bot: BotInstance) -> BotPaperAccount:
    account = await BotPaperAccount.filter(bot=bot).order_by("created_at").first()
    if account:
        return account
    config = paper_account_config_for_bot(bot)
    initial_cash = config["initial_cash"]
    account = await BotPaperAccount.create(
        id=uuid.uuid4(),
        bot=bot,
        currency=config["currency"],
        initial_cash=initial_cash,
        current_cash=initial_cash,
        realized_pnl=Decimal("0"),
        total_fees=Decimal("0"),
    )
    await BotPaperLedgerEntry.create(
        id=uuid.uuid4(),
        account=account,
        bot=bot,
        trade=None,
        entry_type=LedgerEntryType.INITIALIZE,
        amount=initial_cash,
        fee=Decimal("0"),
        cash_after=initial_cash,
        reason="Configured paper account initialized.",
        metadata={"paper_config": serialize_paper_config(config)},
    )
    return account


async def record_paper_trade(
    bot: BotInstance,
    trade: TradeLog | None,
    side: str,
    symbol: str,
    quantity: Decimal,
    price: Decimal,
    metadata: dict[str, Any] | None = None,
    *,
    fee_rate: Decimal | None = None,
) -> BotPaperLedgerEntry:
    account = await ensure_paper_account(bot)
    paper_config = paper_account_config_for_bot(bot)
    notional = (quantity * price).quantize(Decimal("0.00000001"))
    fee = (notional * (paper_config["fee_rate"] if fee_rate is None else fee_rate)).quantize(Decimal("0.00000001"))
    side_upper = side.upper()
    position = await BotPaperPosition.get_or_none(account=account, symbol=symbol)
    position_state = (
        {
            "side": position.side,
            "quantity": position.quantity,
            "average_price": position.average_price,
            "realized_pnl": position.realized_pnl,
        }
        if position
        else None
    )
    next_position = apply_paper_fill_to_position_state(
        position_state,
        side_upper,
        quantity,
        price,
        allow_short=bot_allows_paper_short(bot),
    )
    if next_position.get("rejected"):
        return await BotPaperLedgerEntry.create(
            id=uuid.uuid4(),
            account=account,
            bot=bot,
            trade=trade,
            entry_type=LedgerEntryType.REJECTED,
            symbol=symbol,
            side=side_upper,
            quantity=quantity,
            price=price,
            amount=notional,
            fee=fee,
            cash_after=account.current_cash,
            reason=str(next_position.get("reason") or "Paper position rejected."),
            metadata=metadata or {},
        )

    if side_upper == "BUY":
        cash_after = account.current_cash - notional - fee
        entry_type = LedgerEntryType.BUY
        if cash_after < 0:
            entry = await BotPaperLedgerEntry.create(
                id=uuid.uuid4(),
                account=account,
                bot=bot,
                trade=trade,
                entry_type=LedgerEntryType.REJECTED,
                symbol=symbol,
                side=side_upper,
                quantity=quantity,
                price=price,
                amount=notional,
                fee=fee,
                cash_after=account.current_cash,
                reason="Insufficient paper cash.",
                metadata=metadata or {},
            )
            return entry
    elif side_upper == "SELL":
        cash_after = account.current_cash + notional - fee
        entry_type = LedgerEntryType.SELL
    else:
        cash_after = account.current_cash
        entry_type = LedgerEntryType.REJECTED

    account.current_cash = cash_after
    account.total_fees += fee
    account.realized_pnl += Decimal(str(next_position["realized_pnl"])) - (
        Decimal(str(position.realized_pnl)) if position else Decimal("0")
    )
    await account.save()
    if position:
        position.side = next_position["side"]
        position.quantity = next_position["quantity"]
        position.average_price = next_position["average_price"]
        position.realized_pnl = next_position["realized_pnl"]
        await position.save()
    else:
        await BotPaperPosition.create(
            id=uuid.uuid4(),
            account=account,
            bot=bot,
            symbol=symbol,
            side=next_position["side"],
            quantity=next_position["quantity"],
            average_price=next_position["average_price"],
            realized_pnl=next_position["realized_pnl"],
        )
    return await BotPaperLedgerEntry.create(
        id=uuid.uuid4(),
        account=account,
        bot=bot,
        trade=trade,
        entry_type=entry_type,
        symbol=symbol,
        side=side_upper,
        quantity=quantity,
        price=price,
        amount=notional,
        fee=fee,
        cash_after=cash_after,
        reason="Simulated order ledger entry.",
        metadata={**(metadata or {}), "position": {key: str(value) for key, value in next_position.items() if key != "rejected"}},
    )


async def paper_position_summary(account: BotPaperAccount) -> list[dict[str, Any]]:
    rows = await BotPaperPosition.filter(account=account).order_by("symbol")
    return [
        {
            "id": str(row.id),
            "symbol": row.symbol,
            "side": row.side,
            "quantity": float(row.quantity),
            "average_price": float(row.average_price),
            "realized_pnl": float(row.realized_pnl),
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }
        for row in rows
    ]


def serialize_paper_account(account: BotPaperAccount, positions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "id": str(account.id),
        "currency": account.currency,
        "initial_cash": float(account.initial_cash),
        "current_cash": float(account.current_cash),
        "realized_pnl": float(account.realized_pnl),
        "total_fees": float(account.total_fees),
        "positions": positions or [],
        "created_at": account.created_at.isoformat() if account.created_at else None,
        "updated_at": account.updated_at.isoformat() if account.updated_at else None,
    }
