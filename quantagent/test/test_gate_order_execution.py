import asyncio
import json
from decimal import Decimal
from uuid import uuid4

import ccxt.async_support as ccxt
import pytest
from tortoise import Tortoise
from tortoise.transactions import in_transaction

from quantagent.models import BotInstance, ExchangeAdapter
from quantagent.models.live_execution import (
    ExecutionAuditEvent,
    LiveFill,
    LiveOrderIntent,
)
from quantagent.services import gate_order_execution as execution
from quantagent.services.gate_order_contract import (
    GateExecutionError,
    MarketOrder,
    Position,
    build_request,
)
from quantagent.services.gate_order_execution import (
    DefinitiveRejection,
    Fill,
    OrderReport,
)

SPOT, SWAP = "BTC/USDT", "BTC/USDT:USDT"


@pytest.fixture
async def gate():
    client = ccxt.gate({"apiKey": "offline-test", "secret": "offline-test"})
    common = {
        "id": "BTC_USDT",
        "base": "BTC",
        "quote": "USDT",
        "baseId": "BTC",
        "quoteId": "USDT",
        "active": True,
        "margin": False,
        "option": False,
        "future": False,
    }
    client.set_markets(
        [
            {
                **common,
                "symbol": SPOT,
                "type": "spot",
                "spot": True,
                "contract": False,
                "swap": False,
                "precision": {"amount": 0.000001, "price": 0.01},
                "limits": {"amount": {"min": 0.00001}, "cost": {"min": 5}},
            },
            {
                **common,
                "symbol": SWAP,
                "type": "swap",
                "spot": False,
                "contract": True,
                "swap": True,
                "linear": True,
                "settle": "USDT",
                "settleId": "usdt",
                "contractSize": 0.0001,
                "precision": {"amount": 1, "price": 0.1},
                "limits": {"amount": {"min": 1, "max": 1000}},
            },
        ]
    )
    yield client
    await client.close()


def spot(side="buy", unit="quote_budget", amount="100"):
    return MarketOrder(SPOT, "spot", unit, Decimal(amount), side=side)


def swap(direction="SHORT", action="CLOSE", amount="3"):
    return MarketOrder(
        SWAP,
        "usdt_swap",
        "contracts",
        Decimal(amount),
        direction=direction,
        action=action,
    )


def position(value, account="single", margin="isolated"):
    return Position(account, margin, Decimal(value))


def test_spot_amount_units_on_signed_wire(gate):
    for spec, expected in [
        (spot(amount="100.129"), "100.12"),
        (spot("sell", "base_quantity", "0.0010019"), "0.001001"),
    ]:
        order = build_request(gate, uuid4(), spec, reference_price=Decimal(100_000))
        signed = gate.sign("spot/orders", ["private", "spot"], "POST", order["wire"])
        body = json.loads(signed["body"])
        assert body["amount"] == expected
        assert body["account"] == "spot" and body["side"] == spec.side
        assert body["time_in_force"] == "ioc" and body["text"].startswith("t-")
        assert order["amount_currency"] == ("USDT" if spec.side == "buy" else "BTC")


@pytest.mark.parametrize(
    ("direction", "action", "current", "signed_size"),
    [
        ("LONG", "OPEN", 0, 3),
        ("SHORT", "OPEN", 0, -3),
        ("LONG", "REDUCE", 4, -3),
        ("SHORT", "REDUCE", -4, 3),
        ("LONG", "CLOSE", 3, -3),
        ("SHORT", "CLOSE", -3, 3),
    ],
)
def test_swap_direction_and_reduce_only_on_signed_wire(gate, direction, action, current, signed_size):
    order = build_request(gate, uuid4(), swap(direction, action), position=position(current))
    signed = gate.sign("futures/{settle}/orders", ["private", "futures"], "POST", order["wire"])
    body = json.loads(signed["body"])
    assert signed["url"].endswith("/futures/usdt/orders")
    assert body["size"] == signed_size and body["price"] == "0" and body["tif"] == "ioc"
    assert body["reduce_only"] is (action != "OPEN")
    assert "close" not in body and "auto_size" not in body
    assert len(body["text"]) == 28


@pytest.mark.parametrize(
    ("spec", "current", "price", "error"),
    [
        (spot(unit="base_quantity"), None, "100000", "ORDER_UNIT_MISMATCH"),
        (spot("sell", "quote_budget"), None, "100000", "ORDER_UNIT_MISMATCH"),
        (spot(amount="4.9999"), None, "100000", "OUTSIDE_MARKET_LIMITS"),
        (
            spot("sell", "base_quantity", "0.0000499"),
            None,
            "100000",
            "OUTSIDE_MARKET_LIMITS",
        ),
        (spot(), None, None, "REFERENCE_PRICE_REQUIRED"),
        (swap("LONG", "OPEN"), position(-3), None, "OPPOSITE_POSITION_MUST_BE_CLOSED"),
        (swap(), position(-3, account="dual"), None, "UNSUPPORTED_POSITION_MODE"),
        (swap(), position(-3, margin="cross"), None, "UNSUPPORTED_POSITION_MODE"),
        (
            swap("SHORT", "CLOSE"),
            position(-4),
            None,
            "CLOSE_REQUIRES_FULL_POSITION_SIZE",
        ),
        (swap("SHORT", "REDUCE"), position(-3), None, "INVALID_REDUCTION_SIZE"),
        (swap("SHORT", "OPEN", "2.5"), position(0), None, "WHOLE_CONTRACTS_REQUIRED"),
        (swap("SHORT", "OPEN", "1001"), position(0), None, "OUTSIDE_MARKET_LIMITS"),
    ],
)
def test_fail_closed_on_unverified_order(gate, spec, current, price, error):
    with pytest.raises(GateExecutionError, match=error):
        build_request(gate, uuid4(), spec, position=current, reference_price=price)


@pytest.fixture
async def database(tmp_path):
    uri = "sqlite://" + (tmp_path / "gate.sqlite3").as_posix()

    async def connect():
        await Tortoise.init(db_url=uri, modules={"models": ["quantagent.models"]})

    await connect()
    await Tortoise.generate_schemas()
    bot = await BotInstance.create(name="fixture", system_prompt="")
    intent = await LiveOrderIntent.create(
        bot=bot,
        environment="TESTNET",
        symbol=SWAP,
        direction="SHORT",
        leverage=1,
        position_size=3,
        stop_loss=110,
        take_profit=90,
    )
    adapter = await ExchangeAdapter.create(name="Gate offline", exchange_code="gate", is_testnet=True)
    yield intent, adapter, connect
    await Tortoise.close_connections()


class OfflineGate:
    def __init__(self):
        self.submissions = []
        self.fills = []
        self.orders = {}
        self.client = None
        self.on_create = None
        self.reads = []

    async def create(self, scope, wire):
        self.submissions.append(wire)
        self.client = scope.client_id
        if self.on_create:
            return await self.on_create(scope)
        raise TimeoutError

    async def get_order(self, scope, exchange_id):
        self.reads.append("get_order")
        return self.orders.get(exchange_id)

    async def find_orders(self, scope, *, finished):
        self.reads.append("finished" if finished else "open")
        return tuple(order for order in self.orders.values() if (order.state in execution.TERMINAL) == finished)

    async def get_fills(self, scope, exchange_id):
        self.reads.append("get_fills")
        return self.fills


async def prepare(gate, database, *, order_id=None, spec=None, current=None):
    intent, adapter, _ = database
    return await execution.prepare(
        order_id=order_id or uuid4(),
        intent=intent,
        adapter=adapter,
        exchange=gate,
        spec=spec or swap(),
        position=current or position(-3),
    )


async def test_timeout_after_partial_fill_and_restart(database, gate):
    venue = OfflineGate()
    prepared = await prepare(gate, database)
    _, _, reconnect = database

    async def accepted_but_lost(scope):
        venue.orders["17"] = OrderReport("17", scope.client_id, "CANCELLED", Decimal(1))
        venue.orders["18"] = OrderReport("18", "t-other", "FILLED", Decimal(3))
        venue.fills = [Fill("1001", "17", Decimal(1), Decimal(100), Decimal("0.01"), "USDT")]
        raise TimeoutError

    venue.on_create = accepted_but_lost
    unknown = await execution.submit(prepared.id, venue)
    assert unknown.status == "UNKNOWN" and unknown.reconcile_pending
    with pytest.raises(GateExecutionError, match="PRIOR_ORDER_NOT_RECONCILED"):
        await prepare(gate, database)
    await Tortoise.close_connections()
    await reconnect()
    assert (await execution.submit(prepared.id, venue)).status == "UNKNOWN"
    result = await execution.reconcile(prepared.id, venue)
    assert result.status == "CANCELLED" and not result.reconcile_pending
    assert result.exchange_order_id == "17" and result.reported_filled == 1
    assert venue.reads == ["open", "finished", "get_fills"]
    await execution.reconcile(prepared.id, venue)
    assert len(venue.submissions) == 1
    fill = await LiveFill.get(order_id=prepared.id)
    assert fill.amount == 1 and fill.fee == Decimal("0.01")
    assert await ExecutionAuditEvent.filter(event_type="gate_order_reconciled").count() == 1
    with pytest.raises(GateExecutionError, match="OPPOSITE_POSITION_MUST_BE_CLOSED"):
        await prepare(gate, database, spec=swap("LONG", "OPEN", "2"), current=position(-2))


async def test_repeated_poll_while_partial_then_finish(database, gate):
    prepared, venue = await prepare(gate, database), OfflineGate()

    async def ack(scope):
        return OrderReport("17", scope.client_id, "ACCEPTED", Decimal(0))

    venue.on_create = ack
    assert (await execution.submit(prepared.id, venue)).status == "ACCEPTED"
    assert not await LiveFill.exists()
    venue.orders["17"] = OrderReport("17", None, "PARTIAL", Decimal(1))
    fill = Fill("1", "17", Decimal(1), Decimal(100))
    venue.fills = [fill, fill]
    for _ in range(2):
        assert (await execution.reconcile(prepared.id, venue)).status == "PARTIAL"
    assert await LiveFill.all().count() == 1
    venue.orders["17"] = OrderReport("17", None, "FILLED", Decimal(3))
    assert (await execution.reconcile(prepared.id, venue)).reconcile_reason == "FILL_DETAILS_PENDING"
    with pytest.raises(GateExecutionError, match="PRIOR_ORDER_NOT_RECONCILED"):
        await prepare(gate, database, spec=swap("LONG", "OPEN", "2"), current=position(0))
    venue.fills.append(Fill("2", "17", Decimal(2), Decimal(100)))
    assert not (await execution.reconcile(prepared.id, venue)).reconcile_pending
    assert await LiveFill.all().count() == 2
    assert (await prepare(gate, database, spec=swap("LONG", "OPEN", "2"), current=position(0))).status == "PREPARED"


async def test_missing_or_ambiguous_order_never_retries(database, gate):
    prepared, venue = await prepare(gate, database), OfflineGate()
    await execution.submit(prepared.id, venue)
    pending = await execution.reconcile(prepared.id, venue)
    assert pending.status == "UNKNOWN" and pending.reconcile_reason == "ORDER_UNCONFIRMED"
    for order_id in ("17", "18"):
        venue.orders[order_id] = OrderReport(order_id, venue.client, "ACCEPTED", Decimal(0))
    assert (await execution.reconcile(prepared.id, venue)).reconcile_reason == "AMBIGUOUS_CLIENT_ORDER_ID"
    assert (await execution.submit(prepared.id, venue)).status == "UNKNOWN"
    assert len(venue.submissions) == 1 and not await LiveFill.exists()


async def test_submit_claim_is_committed_before_io_and_rejection_is_final(database, gate):
    prepared, venue = await prepare(gate, database), OfflineGate()
    entered, release = asyncio.Event(), asyncio.Event()

    async def reject(scope):
        entered.set()
        await release.wait()
        raise DefinitiveRejection

    venue.on_create = reject
    first = asyncio.create_task(execution.submit(prepared.id, venue))
    try:
        await asyncio.wait_for(entered.wait(), 1)
        assert (await execution.submit(prepared.id, venue)).status == "SUBMITTING"
    finally:
        release.set()
        result = await asyncio.wait_for(first, 1)
    assert result.status == "REJECTED" and not result.reconcile_pending
    assert len(venue.submissions) == 1


async def test_live_disabled_and_same_order_id_cannot_change_payload(database, gate):
    _, adapter, _ = database
    adapter.is_testnet = False
    await adapter.save(update_fields=["is_testnet"])
    with pytest.raises(GateExecutionError, match="GATE_LIVE_EXECUTION_DISABLED"):
        await prepare(gate, database)
    adapter.is_testnet = True
    await adapter.save(update_fields=["is_testnet"])
    row = await prepare(gate, database)
    assert (await prepare(gate, database, order_id=row.id)).id == row.id
    with pytest.raises(GateExecutionError, match="ORDER_ID_REUSED"):
        await prepare(gate, database, order_id=row.id, spec=swap(action="REDUCE", amount="1"))


async def test_crash_after_send_reconciles_submitting_without_resend(database, gate):
    prepared, venue = await prepare(gate, database), OfflineGate()

    async def exit_after_accepting(scope):
        venue.orders["17"] = OrderReport("17", scope.client_id, "ACCEPTED", Decimal(0))
        raise asyncio.CancelledError

    async with in_transaction():
        with pytest.raises(GateExecutionError, match="SUBMIT_REQUIRES_TOP_LEVEL_TRANSACTION"):
            await execution.submit(prepared.id, venue)
    venue.on_create = exit_after_accepting
    with pytest.raises(asyncio.CancelledError):
        await execution.submit(prepared.id, venue)
    await Tortoise.close_connections()
    await database[2]()
    assert (await execution.submit(prepared.id, venue)).status == "SUBMITTING"
    recovered = await execution.reconcile(prepared.id, venue)
    assert recovered.status == "ACCEPTED" and recovered.exchange_order_id == "17"
    assert len(venue.submissions) == 1


async def test_unavailable_fills_keep_the_venue_id(database, gate, monkeypatch):
    prepared, venue = await prepare(gate, database), OfflineGate()
    await execution.submit(prepared.id, venue)
    venue.orders["17"] = OrderReport("17", venue.client, "PARTIAL", Decimal(1))

    async def unavailable(*args):
        raise ccxt.NetworkError

    monkeypatch.setattr(venue, "get_fills", unavailable)
    recovered = await execution.reconcile(prepared.id, venue)
    assert recovered.status == "PARTIAL" and recovered.exchange_order_id == "17"
    assert recovered.reconcile_pending and recovered.reconcile_reason == "FILL_LOOKUP_UNAVAILABLE"
    assert await LiveFill.all().count() == 0
