from __future__ import annotations

import asyncio
import math
from collections import OrderedDict
from datetime import datetime, timedelta, timezone

from quantagent.models import (
    BotInstance,
    BotMode,
    BotPaperAccount,
    BotPaperLedgerEntry,
    BotPaperPosition,
    ExchangeAdapter,
)
from quantagent.models.paper_account import LedgerEntryType


# Keep briefly usable read-only observations visible during a provider outage.
_LIVE_CACHE = OrderedDict()
_LIVE_CACHE_MAX_AGE = timedelta(minutes=5)


def now():
    return datetime.now(timezone.utc)


def section(source, data=None, *, status="available", updated_at=None):
    return {
        "source": source,
        "updated_at": updated_at.isoformat() if updated_at else None,
        "status": status,
        "data": data,
    }


def identity(row, kind):
    return {"id": str(row.id), "name": row.name, "kind": kind}


async def account_rows():
    paper = await BotInstance.filter(mode=BotMode.SIMULATION).order_by("name")
    live = await ExchangeAdapter.all().order_by("name")
    return [identity(row, "paper") for row in paper] + [
        identity(row, "testnet" if row.is_testnet else "live") for row in live
    ]


async def resolve_account(account_id):
    bot = await BotInstance.get_or_none(id=account_id, mode=BotMode.SIMULATION)
    if bot:
        return bot, "paper"
    adapter = await ExchangeAdapter.get_or_none(id=account_id)
    if adapter:
        return adapter, "testnet" if adapter.is_testnet else "live"
    return None, ""


async def paper_snapshot(bot):
    observed = now()
    account = await BotPaperAccount.filter(bot_id=bot.id).order_by("created_at").first()
    if account:
        positions = (
            await BotPaperPosition.filter(account_id=account.id)
            .exclude(quantity=0)
            .order_by("symbol")
        )
        fills = (
            await BotPaperLedgerEntry.filter(
                account_id=account.id,
                entry_type__in=[LedgerEntryType.BUY, LedgerEntryType.SELL],
            )
            .order_by("-created_at", "-id")
            .limit(20)
        )
        account_parts = {
            "balances": section(
                "ledger",
                {
                    account.currency: {
                        "available": str(account.current_cash),
                        "total": str(account.current_cash),
                    }
                },
                updated_at=account.updated_at,
            ),
            "positions": section(
                "ledger",
                [
                    {
                        "symbol": row.symbol,
                        "side": row.side,
                        "quantity": str(row.quantity),
                        "average_price": str(row.average_price),
                    }
                    for row in positions
                ],
                updated_at=max(
                    (row.updated_at for row in positions), default=account.updated_at
                ),
            ),
            "open_orders": section("ledger", [], updated_at=observed),
            "recent_trades": section(
                "ledger",
                [
                    {
                        "symbol": row.symbol,
                        "side": row.side,
                        "quantity": str(row.quantity),
                        "price": str(row.price),
                        "time": row.created_at.isoformat(),
                    }
                    for row in fills
                ],
                updated_at=fills[0].created_at if fills else account.updated_at,
            ),
        }
    else:
        account_parts = {
            name: section("ledger", status="uninitialized")
            for name in ("balances", "positions", "open_orders", "recent_trades")
        }
    from quantagent.services.agent_group_paper import profile

    risk = profile(bot)
    return {
        **identity(bot, "paper"),
        "observed_at": observed.isoformat(),
        **account_parts,
        "risk": section("platform", risk, updated_at=bot.updated_at),
        "runtime": section(
            "platform", {"status": bot.status.value}, updated_at=bot.updated_at
        ),
    }


def _safe_number(value):
    if (
        isinstance(value, (float, int))
        and not isinstance(value, bool)
        and math.isfinite(value)
    ):
        return str(value)
    return None


def _public_rows(rows, keys):
    result = []
    for row in rows[:20]:
        item = {}
        for key in keys:
            value = row.get(key)
            if key in {"symbol", "side", "status", "datetime"} and isinstance(
                value, str
            ):
                item["time" if key == "datetime" else key] = value[:80]
            elif (number := _safe_number(value)) is not None:
                item[key] = number
        result.append(item)
    return result


async def live_snapshot(adapter, kind):
    from quantagent.api.routers.adapters import _open_exchange

    observed = now()
    requests = {
        "balances": ("fetchBalance", "fetch_balance", ()),
        "positions": (
            "fetchPositions",
            "fetch_positions",
            ("symbol", "side", "contracts", "entryPrice", "datetime"),
        ),
        "open_orders": (
            "fetchOpenOrders",
            "fetch_open_orders",
            ("symbol", "side", "price", "amount", "status", "datetime"),
        ),
        "recent_trades": (
            "fetchMyTrades",
            "fetch_my_trades",
            ("symbol", "side", "price", "amount", "datetime"),
        ),
    }
    parts = {
        name: section("account_provider", status="unavailable") for name in requests
    }
    exchange = None
    try:
        exchange = await _open_exchange(adapter)
        async with asyncio.timeout(15):
            for name, (capability, method, keys) in requests.items():
                if not exchange.has.get(capability):
                    parts[name] = section("account_provider", status="unsupported")
                    continue
                try:
                    data = (
                        await getattr(exchange, method)(limit=20)
                        if name == "recent_trades"
                        else await getattr(exchange, method)()
                    )
                    if name == "balances":
                        total, free = data.get("total") or {}, data.get("free") or {}
                        result = {
                            str(currency)[:16]: {
                                "available": _safe_number(free.get(currency)),
                                "total": _safe_number(value),
                            }
                            for currency, value in list(total.items())[:100]
                            if value
                        }
                    else:
                        result = _public_rows(data, keys)
                    parts[name] = section("account_provider", result, updated_at=now())
                except Exception:
                    continue
    except Exception:
        pass
    finally:
        if exchange is not None:
            try:
                async with asyncio.timeout(3):
                    await exchange.close()
            except Exception:
                pass
    previous = _LIVE_CACHE.get(adapter.id, {})
    retained = {}
    for name, part in parts.items():
        if part["status"] == "available":
            retained[name] = part
        elif part["status"] == "unavailable" and name in previous:
            cached = previous[name]
            if (
                now() - datetime.fromisoformat(cached["updated_at"])
                <= _LIVE_CACHE_MAX_AGE
            ):
                retained[name] = cached
                parts[name] = {**cached, "status": "stale"}
    if retained:
        _LIVE_CACHE[adapter.id] = retained
        _LIVE_CACHE.move_to_end(adapter.id)
        if len(_LIVE_CACHE) > 64:
            _LIVE_CACHE.popitem(last=False)
    else:
        _LIVE_CACHE.pop(adapter.id, None)
    return {
        **identity(adapter, kind),
        "observed_at": observed.isoformat(),
        **parts,
        "risk": section("platform", {"execution_enabled": False}, updated_at=observed),
        "runtime": section("platform", {"status": "READ_ONLY"}, updated_at=observed),
    }


async def account_snapshot(row, kind):
    return (
        await paper_snapshot(row) if kind == "paper" else await live_snapshot(row, kind)
    )
