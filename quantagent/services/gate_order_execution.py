"""Gate execution lifecycle with an injected transport; not registered by the app."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, localcontext
from hashlib import sha256
from typing import Literal, Protocol
from uuid import UUID

import ccxt
from tortoise import connections
from tortoise.backends.base.client import TransactionalDBClient
from tortoise.transactions import in_transaction

from quantagent.models import ExchangeAdapter
from quantagent.models.live_execution import (
    ExecutionAuditEvent,
    ExecutionEnvironment,
    LiveFill,
    LiveOrder,
    LiveOrderIntent,
)
from quantagent.services.gate_order_contract import (
    GateExecutionError,
    MarketOrder,
    build_request,
    quantity,
)

TERMINAL = {"FILLED", "CANCELLED", "REJECTED"}
READ_FAILURE = (TimeoutError, OSError, ccxt.BaseError)


@dataclass(frozen=True)
class OrderReport:
    exchange_id: str
    client_id: str | None
    state: Literal["ACCEPTED", "PARTIAL", "FILLED", "CANCELLED", "REJECTED"]
    # Cumulative BASE quantity on spot (including quote-budget buys), contracts on swaps.
    filled: Decimal


@dataclass(frozen=True)
class Fill:
    exchange_id: str
    order_id: str
    amount: Decimal
    price: Decimal
    fee: Decimal | None = None
    fee_currency: str | None = None


@dataclass(frozen=True)
class OrderScope:
    adapter_id: UUID
    product: str
    symbol: str
    client_id: str


class DefinitiveRejection(Exception):
    """The transport has verified a venue rejection, not just an HTTP/network failure."""


class GateTransport(Protocol):
    async def create(self, scope: OrderScope, wire: dict) -> OrderReport: ...
    async def get_order(self, scope: OrderScope, exchange_id: str) -> OrderReport | None: ...
    async def find_orders(self, scope: OrderScope, *, finished: bool) -> Sequence[OrderReport]: ...
    async def get_fills(self, scope: OrderScope, exchange_id: str) -> Sequence[Fill]: ...


def _key(*parts):
    return sha256("\0".join(map(str, parts)).encode()).hexdigest()


def _valid_id(value):
    return isinstance(value, str) and 0 < len(value) <= 160 and "\0" not in value


def _scope(order):
    return OrderScope(
        order.adapter_id,
        order.submission["product"],
        order.submission["symbol"],
        order.client_order_id,
    )


async def _audit(order, event, **payload):
    intent = await LiveOrderIntent.get(id=order.intent_id)
    await ExecutionAuditEvent.create(
        bot_id=intent.bot_id,
        environment=intent.environment,
        event_type=event,
        payload={
            "order_id": str(order.id),
            "client_order_id": order.client_order_id,
            **payload,
        },
    )


async def prepare(
    *,
    order_id: UUID,
    intent: LiveOrderIntent,
    adapter: ExchangeAdapter,
    exchange,
    spec: MarketOrder,
    position=None,
    reference_price=None,
):
    """A caller must reuse order_id for the same logical order, including after restart."""
    snapshot = build_request(exchange, order_id, spec, position=position, reference_price=reference_price)
    market_scope = f"{spec.product}:{spec.symbol}"
    async with in_transaction():
        adapter = await ExchangeAdapter.select_for_update().get(id=adapter.id)
        intent = await LiveOrderIntent.get(id=intent.id)
        if not (
            intent.environment == ExecutionEnvironment.TESTNET
            and adapter.is_testnet
            and adapter.exchange_code in {"gate", "gateio"}
        ):
            raise GateExecutionError("GATE_LIVE_EXECUTION_DISABLED")
        old = await LiveOrder.get_or_none(id=order_id)
        if old:
            if old.intent_id != intent.id or old.adapter_id != adapter.id or old.submission != snapshot:
                raise GateExecutionError("ORDER_ID_REUSED")
            return old
        if await LiveOrder.filter(adapter_id=adapter.id, market_scope=market_scope, reconcile_pending=True).exists():
            raise GateExecutionError("PRIOR_ORDER_NOT_RECONCILED")
        row = await LiveOrder.create(
            id=order_id,
            intent_id=intent.id,
            adapter_id=adapter.id,
            market_scope=market_scope,
            client_order_id=snapshot["wire"]["text"],
            submission=snapshot,
            reconcile_pending=True,
            order_role=spec.action or "SPOT",
            order_type="market",
            side=snapshot["side"],
            amount=Decimal(snapshot["submitted_amount"]),
            reduce_only=snapshot["reduce_only"],
            status="PREPARED",
        )
        await _audit(row, "gate_order_prepared")
        return row


async def _waiting(order_id, reason):
    async with in_transaction():
        row = await LiveOrder.select_for_update().get(id=order_id)
        if not row.reconcile_pending or row.reconcile_reason == reason:
            return row
        if row.status == "SUBMITTING":
            row.status = "UNKNOWN"
        row.reconcile_reason = reason
        await row.save(update_fields=["status", "reconcile_reason", "updated_at"])
        await _audit(row, "gate_reconciliation_pending", reason=reason)
        return row


async def submit(order_id: UUID, transport: GateTransport):
    # A savepoint inside a caller transaction would not make the claim durable.
    if isinstance(connections.get("default"), TransactionalDBClient):
        raise GateExecutionError("SUBMIT_REQUIRES_TOP_LEVEL_TRANSACTION")
    # Commit the claim before any I/O. SUBMITTING is never retried, even after a crash.
    async with in_transaction():
        row = await LiveOrder.get(id=order_id)
        if row.status != "PREPARED":
            return row
        intent = await LiveOrderIntent.get(id=row.intent_id)
        adapter = await ExchangeAdapter.get_or_none(id=row.adapter_id)
        if not (
            intent.environment == ExecutionEnvironment.TESTNET
            and adapter
            and adapter.is_testnet
            and adapter.exchange_code in {"gate", "gateio"}
        ):
            raise GateExecutionError("GATE_LIVE_EXECUTION_DISABLED")
        if not await LiveOrder.filter(id=order_id, status="PREPARED").update(status="SUBMITTING"):
            return await LiveOrder.get(id=order_id)
        await _audit(row, "gate_order_submitting")
    try:
        report = await transport.create(_scope(row), row.submission["wire"])
    except DefinitiveRejection:
        async with in_transaction():
            row = await LiveOrder.select_for_update().get(id=order_id)
            if not row.exchange_order_id and row.status in {"SUBMITTING", "UNKNOWN"}:
                row.status, row.reconcile_pending, row.reconcile_reason = (
                    "REJECTED",
                    False,
                    None,
                )
                await row.save(
                    update_fields=[
                        "status",
                        "reconcile_pending",
                        "reconcile_reason",
                        "updated_at",
                    ]
                )
                await _audit(row, "gate_order_rejected")
            return row
    except READ_FAILURE:
        return await _waiting(order_id, "SUBMISSION_UNCONFIRMED")
    return await _record(order_id, report, (), require_client=True)


async def reconcile(order_id: UUID, transport: GateTransport):
    row = await LiveOrder.get(id=order_id)
    if not row.reconcile_pending or row.status == "PREPARED":
        return row
    scope = _scope(row)
    try:
        if row.exchange_order_id:
            report = await transport.get_order(scope, row.exchange_order_id)
        else:
            # Include history: a spot order might have finished before the first read.
            opens = await transport.find_orders(scope, finished=False)
            finished = await transport.find_orders(scope, finished=True)
            matches = {item.exchange_id: item for item in (*opens, *finished) if item.client_id == scope.client_id}
            if len(matches) > 1:
                return await _waiting(order_id, "AMBIGUOUS_CLIENT_ORDER_ID")
            report = next(iter(matches.values()), None)
        if report is None:
            return await _waiting(order_id, "ORDER_UNCONFIRMED")
        if not _matches(row, report, require_client=not row.exchange_order_id):
            return await _waiting(order_id, "ORDER_IDENTITY_MISMATCH")
    except READ_FAILURE:
        return await _waiting(order_id, "RECONCILIATION_UNAVAILABLE")
    try:
        fills = await transport.get_fills(scope, report.exchange_id) if report.filled else ()
    except READ_FAILURE:
        # Retain the exact venue ID and latest accepted state even if fills are temporarily unavailable.
        row = await _record(order_id, report, (), require_client=not row.exchange_order_id)
        if row.exchange_order_id == report.exchange_id:
            return await _waiting(order_id, "FILL_LOOKUP_UNAVAILABLE")
        return row
    return await _record(order_id, report, fills, require_client=not row.exchange_order_id)


def _matches(row, report, *, require_client):
    return (
        _valid_id(report.exchange_id)
        and (not row.exchange_order_id or row.exchange_order_id == report.exchange_id)
        and (report.client_id == row.client_order_id or (report.client_id is None and not require_client))
    )


async def _record(order_id, report, fills, *, require_client):
    row = await LiveOrder.get(id=order_id)
    if report is None or not _matches(row, report, require_client=require_client):
        return await _waiting(order_id, "ORDER_IDENTITY_MISMATCH")
    try:
        cumulative = quantity(report.filled, positive=False)
        if (
            cumulative < 0
            or report.state not in TERMINAL | {"ACCEPTED", "PARTIAL"}
            or (report.state in {"ACCEPTED", "REJECTED"} and cumulative != 0)
            or (report.state in {"PARTIAL", "FILLED"} and cumulative == 0)
            or (row.submission["amount_unit"] != "quote_budget" and cumulative > row.amount)
            or (row.submission["product"] == "usdt_swap" and cumulative != cumulative.to_integral_value())
        ):
            raise GateExecutionError("INVALID_ORDER_REPORT")
        confirmed = {}
        for fill in fills:
            if fill.order_id != report.exchange_id or not _valid_id(fill.exchange_id):
                raise GateExecutionError("INVALID_FILL_IDENTITY")
            values = {
                "exchange_fill_id": fill.exchange_id,
                "amount": quantity(fill.amount),
                "price": quantity(fill.price),
                "fee": quantity(fill.fee, positive=False) if fill.fee is not None else None,
                "raw_payload": {"fee_currency": fill.fee_currency} if fill.fee_currency else {},
            }
            if (
                row.submission["product"] == "usdt_swap" and values["amount"] != values["amount"].to_integral_value()
            ) or (fill.exchange_id in confirmed and confirmed[fill.exchange_id] != values):
                raise GateExecutionError("INVALID_FILL_REPORT")
            confirmed[fill.exchange_id] = values
        return await _commit_report(order_id, report, cumulative, confirmed, require_client=require_client)
    except GateExecutionError:
        return await _waiting(order_id, "INCONSISTENT_VENUE_REPORT")


async def _commit_report(order_id, report, cumulative, confirmed, *, require_client):
    async with in_transaction():
        row = await LiveOrder.select_for_update().get(id=order_id)
        if not row.reconcile_pending:
            return row
        if not _matches(row, report, require_client=require_client):
            raise GateExecutionError("ORDER_IDENTITY_MISMATCH")
        if row.reported_filled is not None and cumulative < row.reported_filled:
            return row  # An older poll cannot roll back the execution state.
        if row.status in TERMINAL and row.status != report.state:
            return row
        scope = _scope(row)
        venue_order_key = _key(scope.adapter_id, scope.product, scope.symbol, report.exchange_id)
        if await LiveOrder.filter(venue_order_key=venue_order_key).exclude(id=row.id).exists():
            raise GateExecutionError("VENUE_ORDER_ALREADY_LINKED")
        stored = {fill.exchange_fill_id: fill for fill in await LiveFill.filter(order_id=row.id)}
        for fill_id, values in confirmed.items():
            if fill_id in stored and any(getattr(stored[fill_id], field) != value for field, value in values.items()):
                raise GateExecutionError("VENUE_FILL_CHANGED")
        new_fills = {fill_id: values for fill_id, values in confirmed.items() if fill_id not in stored}
        with localcontext() as ctx:
            ctx.prec = 40
            booked = sum((fill.amount for fill in stored.values()), Decimal(0))
            booked += sum((values["amount"] for values in new_fills.values()), Decimal(0))
        if booked > cumulative:
            raise GateExecutionError("FILL_TOTAL_EXCEEDS_VENUE_REPORT")
        for fill_id, values in new_fills.items():
            await LiveFill.create(order_id=row.id, venue_fill_key=_key(venue_order_key, fill_id), **values)
        changed = row.status != report.state or row.reported_filled != cumulative or new_fills
        row.venue_order_key, row.exchange_order_id = venue_order_key, report.exchange_id
        row.status, row.reported_filled = report.state, cumulative
        row.reconcile_pending = report.state not in TERMINAL or booked < cumulative
        row.reconcile_reason = "FILL_DETAILS_PENDING" if booked < cumulative else None
        await row.save(
            update_fields=[
                "venue_order_key",
                "exchange_order_id",
                "status",
                "reported_filled",
                "reconcile_pending",
                "reconcile_reason",
                "updated_at",
            ]
        )
        if changed:
            await _audit(
                row,
                "gate_order_reconciled",
                status=row.status,
                exchange_order_id=row.exchange_order_id,
                new_fill_count=len(new_fills),
                filled=str(cumulative),
                booked=str(booked),
            )
        return row
