from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from tortoise import Tortoise

from quantagent.services import gate_market_research as gate
from quantagent.services.agent_group_tool_errors import ToolRejection
from quantagent.services.agent_group_workspace import WorkTools
from quantagent.services.gate_book_archive import DAY_MS, MINUTE_MS, Sample, compact_archive, normalize_book, save_book

CUTOFF = datetime(2026, 11, 8, 22, tzinfo=timezone.utc)
END = int(CUTOFF.timestamp())
START = END - 3600
ARGS = {"symbol": "BTC/USDT", "start_at": "2026-11-08T21:00:00Z", "end_at": "2026-11-08T22:00:00Z"}


@pytest.fixture
async def db():
    await Tortoise.init(db_url="sqlite://:memory:", modules={"models": ["quantagent.models"]})
    await Tortoise.generate_schemas()
    try:
        yield
    finally:
        await Tortoise.close_connections()


def book(ms, bid="27411.2"):
    return {"t": ms, "current": ms, "update": ms, "bids": [[bid, "2"]], "asks": [["27411.3", "1"]]}


async def test_stats_are_bounded_freezeable_and_replay_safe(db, monkeypatch):
    stamp = END * 1000 + 1000
    monkeypatch.setattr(gate, "clock_ms", lambda: stamp)
    calls = []

    async def request(client, url, params, **_):
        calls.append(params)
        assert url.endswith("contract_stats") and params["interval"] == "5m"
        assert (params["from"], params["to"], params["limit"]) == (START, END - 1, 14)
        return [{"time": START - 300, "open_interest": 1}, {"time": START, "open_interest": 658947828,
                "open_interest_usd": 4987498354.288296, "mark_price": 75688.82},
                {"time": END - 300, "open_interest": 644428206}, {"time": END, "open_interest": 1}]

    monkeypatch.setattr(gate, "gate_request", request)
    packet = await gate.query_gate_research("open_interest", ARGS, CUTOFF)
    assert packet["status"] == "partial" and packet["coverage"]["missing_points"] == 10
    assert packet["market_type"] == "usdt_perpetual" and packet["units"]["open_interest"] == "contracts"
    first, last = (Decimal(row["open_interest"]) for row in packet["items"])
    assert ((last / first - 1) * 100).quantize(Decimal(".01")) == Decimal("-2.20")
    assert (await gate.query_gate_research("open_interest", ARGS, CUTOFF, strict=True))["status"] == "empty"
    later = datetime.fromtimestamp(END + 2, timezone.utc)
    archived = await gate.query_gate_research("open_interest", ARGS, later, strict=True)
    assert archived["archive_only"] and archived["items"] == packet["items"] and len(calls) == 1
    assert (await gate.query_gate_research("open_interest", {**ARGS, "symbol": "ETH/BTC"}, CUTOFF))["status"] == "unsupported"
    with pytest.raises(ToolRejection, match="MARKET_INVALID_WINDOW"):
        await gate.query_gate_research("open_interest", {**ARGS, "start_at": "2026-11-08T21:01:00Z"}, CUTOFF)

    row = SimpleNamespace(context={"kind": "review", "cited_market": {packet["key"]: packet}}, as_of=CUTOFF)
    for role in ("reviewer", "judge"):
        tools = WorkTools(row, role, None)
        if role == "reviewer":
            tools.phase = "blind"
            with pytest.raises(ToolRejection, match="MARKET_TOOL_NOT_ALLOWED"):
                await tools.call("qa_market", {"operation": "read", "key": packet["key"]})
            tools.phase = "revealed"
        assert await tools.call("qa_market", {"operation": "read", "key": packet["key"]}) == packet
        with pytest.raises(ToolRejection, match="MARKET_TOOL_NOT_ALLOWED"):
            await tools.call("qa_market", {"operation": "open_interest", **ARGS})
    assert len(calls) == 1


async def test_book_freshness_retention_and_historical_fallback(db, monkeypatch):
    now = END * 1000
    monkeypatch.setattr(gate, "clock_ms", lambda: now)
    events = []

    async def request(client, url, params=None, *, archive=False):
        events.append(url)
        if archive:
            assert url.endswith("BTC_USDT-2026110821.gz")
            return None
        # REST reports the time served as well as the last exchange book update.
        return {**book(now - 31_000), "current": now}

    monkeypatch.setattr(gate, "gate_request", request)
    assert (await gate.query_gate_research("order_book", ARGS, CUTOFF))["status"] == "empty"
    assert len(events) == 1 and ".gz" in events[0]
    assert (await gate.query_gate_research("order_book", {"symbol": "BTC/USDT", "mode": "snapshot"}, CUTOFF))["status"] == "stale"
    for ms in (now - 31 * DAY_MS, now - 8 * DAY_MS, now - 8 * DAY_MS + MINUTE_MS, now - MINUTE_MS):
        await save_book("BTC_USDT", normalize_book(book(ms), "gate_ws", ms), ms)
    await save_book("BTC_USDT", normalize_book(book(now - MINUTE_MS, "27411.1"), "gate_ws", now), now)
    await compact_archive(now)
    query = await gate.query_gate_research("order_book", ARGS, CUTOFF, strict=True)
    assert await Sample.all().count() == 2
    assert query["status"] == "partial" and query["items"][0]["spread"] == "0.1"
    assert len(events) == 2  # strict replay did not use the public archive or the live book


async def test_archive_decompresses_one_minute_sample_and_preserves_price(db, monkeypatch):
    import gzip
    import json

    start = int(datetime(2023, 4, 25, 5, tzinfo=timezone.utc).timestamp())

    async def request(client, url, params=None, *, archive=False):
        assert archive and url.endswith("BTC_USDT-2023042505.gz")
        return gzip.compress((json.dumps(book(start * 1000 + 1038)) + "\n").encode())

    monkeypatch.setattr(gate, "gate_request", request)
    packet = await gate.query_gate_research("order_book", {**ARGS, "start_at": "2023-04-25T05:00:00Z",
                                            "end_at": "2023-04-25T05:01:00Z"}, CUTOFF)
    assert packet["status"] == "available" and packet["items"][0]["spread"] == "0.1"
    assert packet["market_type"] == "spot" and packet["items"][0]["source"] == "gate_archive"


async def test_liquidation_sample_splits_and_never_claims_completeness(db, monkeypatch):
    monkeypatch.setattr(gate, "DETAIL_LIMIT", 2)
    monkeypatch.setattr(gate, "DETAIL_SUBQUERIES", 2)
    calls = []

    async def request(client, url, params, **_):
        assert url.endswith("liq_orders")
        calls.append(params)
        if len(calls) == 3:
            raise gate.UpstreamError("rate_limited", "30")
        return [{"contract": "BTC_USDT", "time": params["to"], "size": 7, "order_size": -7,
                 "left": 0, "fill_price": "100.5", "order_price": "98.5"}] * 2

    monkeypatch.setattr(gate, "gate_request", request)
    packet = await gate.query_gate_research("liquidations", {**ARGS, "detail": "sample"}, CUTOFF)
    assert len(calls) == 3 and packet["status"] == "partial" and not packet["coverage"]["complete_feed"]
    assert packet["coverage"]["retry_after"] == "30" and packet["coverage"]["unresolved_windows"]
    assert packet["items"][0]["order_size"] == "-7" and packet["items"][0]["fill_price"] == "100.5"


async def test_funding_settlements_and_http_rate_limited(db, monkeypatch):
    async def request(client, url, params, **_):
        assert url.endswith("funding_rate")
        return [{"t": END, "r": "0.9"}, {"t": START, "r": "0.0001"}]

    with monkeypatch.context() as mocked:
        mocked.setattr(gate, "gate_request", request)
        packet = await gate.query_gate_research("funding_rate", ARGS, CUTOFF)
        assert packet["coverage"]["settled_only"] and [row["r"] for row in packet["items"]] == ["0.0001"]

    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(429, headers={"Retry-After": "7"}))) as client:
        with pytest.raises(gate.UpstreamError) as info:
            await gate.gate_request(client, gate.REST + "/futures/usdt/funding_rate")
    assert (info.value.status, info.value.retry_after) == ("rate_limited", "7")


async def test_liquidation_budget_preserves_samples_when_first_subwindow_cannot_start(db, monkeypatch):
    monkeypatch.setattr(gate, "DETAIL_LIMIT", 1)
    elapsed = 0

    async def request(client, url, params, **_):
        nonlocal elapsed
        elapsed = 16
        return [{"contract": "BTC_USDT", "time": params["to"], "size": 7}]

    monkeypatch.setattr(gate, "gate_request", request)
    monkeypatch.setattr(gate, "monotonic", lambda: elapsed)
    packet = await gate.query_gate_research("liquidations", {**ARGS, "detail": "sample"}, CUTOFF)
    assert packet["status"] == "partial" and len(packet["items"]) == 1
    assert packet["coverage"]["upstream_requests"] == 1
    assert len(packet["coverage"]["unresolved_windows"]) == 2


async def test_book_collector_reconnects_without_backfilling_or_saving_stale_books(db, monkeypatch):
    import asyncio
    import json
    from contextlib import asynccontextmanager

    from quantagent.services import gate_book_archive as collector

    now = END * 1000 + 1000
    reconnects, subscriptions = [], []
    attempts = 0

    def update(ms):
        return {"channel": "spot.order_book", "event": "update", "result": {**book(ms), "s": "BTC_USDT"}}

    fake_streams = [[update(now), OSError()], [update(now), update(now - MINUTE_MS), OSError()]]

    @asynccontextmanager
    async def connect(url, **kwargs):
        nonlocal attempts, now
        stream = iter(fake_streams[attempts])
        attempts += 1
        if attempts == 2:
            now += 3 * MINUTE_MS

        async def send(payload):
            subscriptions.append(json.loads(payload)["payload"])

        async def recv():
            result = next(stream)
            if isinstance(result, Exception):
                raise result
            return json.dumps(result)

        yield SimpleNamespace(send=send, recv=recv)

    async def sleep(delay):
        reconnects.append(delay)
        if len(reconnects) == 2:
            raise asyncio.CancelledError

    monkeypatch.setattr(collector, "clock_ms", lambda: now)
    monkeypatch.setattr(collector, "connect", connect)
    monkeypatch.setattr(collector, "asyncio", SimpleNamespace(sleep=sleep, wait_for=asyncio.wait_for))
    with pytest.raises(asyncio.CancelledError):
        await collector.collect_books(("BTC_USDT",))
    assert subscriptions == [["BTC_USDT", "20", "1000ms"]] * 2 and reconnects == [1, 2]
    assert await Sample.all().values_list("bucket_ms", flat=True) == [END * 1000]
