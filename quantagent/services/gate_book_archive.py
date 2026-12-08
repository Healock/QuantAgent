from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from tortoise.expressions import Q
from websockets import connect
from websockets.exceptions import WebSocketException

from quantagent.models.market_research_sample import MarketResearchSample as Sample

log = logging.getLogger(__name__)
MINUTE_MS = 60_000
DAY_MS = MINUTE_MS * 1440
BOOK_KIND = "order_book"
BOOK_SCOPE = "minute"
PAIR = r"[A-Z0-9]{1,12}_[A-Z0-9]{1,12}"
BOOK_MAX_AGE_MS = 30_000
WS_URL = "wss://api.gateio.ws/ws/v4/"


def clock_ms():
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def utc_iso(stamp_ms):
    return datetime.fromtimestamp(stamp_ms / 1000, timezone.utc).isoformat()


def decimal_text(value):
    text = str(value)
    if not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]{1,2})?", text) or len(text) > 32:
        raise ValueError("Invalid numeric field")
    number = Decimal(text)
    if not number.is_finite():
        raise ValueError("Non-finite numeric field")
    return text


def normalize_book(raw, channel, observed_ms):
    event_ms = int(raw["t"] if channel == "gate_ws" else raw["update"])
    # Keep the exchange snapshot clock as well as its separate book-update clock when available.
    data_ms = int(raw.get("current", event_ms))
    if not 0 < event_ms <= data_ms <= observed_ms + 5_000:
        raise ValueError("Invalid order book time")
    bids, asks = [], []
    for side, result in (("bids", bids), ("asks", asks)):
        levels = raw[side]
        if not isinstance(levels, list):
            raise ValueError("Invalid order book side")
        for pair in levels[:20]:
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError("Invalid order book level")
            price, quantity = map(decimal_text, pair)
            if Decimal(price) <= 0 or Decimal(quantity) <= 0:
                raise ValueError("Invalid order book value")
            result.append([price, quantity])
        prices = [Decimal(pair[0]) for pair in result]
        if not prices or len(prices) != len(set(prices)) or prices != sorted(prices, reverse=side == "bids"):
            raise ValueError("Invalid order book ordering")
    spread = Decimal(asks[0][0]) - Decimal(bids[0][0])
    if spread < 0:
        raise ValueError("Crossed order book")
    return {"data_time": utc_iso(data_ms), "book_updated_at": utc_iso(event_ms), "observed_at": utc_iso(observed_ms),
            "data_ms": data_ms, "book_id": raw.get("lastUpdateId", raw.get("id")), "source": channel,
            "bids": bids, "asks": asks, "spread": str(spread)}


def configured_pairs():
    values = os.getenv("QUANTAGENT_GATE_BOOK_SYMBOLS", "").upper().replace("/", "_").split(",")
    return tuple(dict.fromkeys(value for item in values if re.fullmatch(PAIR, value := item.strip())))[:5]


async def save_book(symbol, snapshot, observed_ms):
    bucket = snapshot["data_ms"] // MINUTE_MS * MINUTE_MS
    await Sample.bulk_create([Sample(symbol=symbol, kind=BOOK_KIND, scope=BOOK_SCOPE, bucket_ms=bucket,
                                     observed_ms=observed_ms, payload=snapshot)], ignore_conflicts=True)


async def compact_archive(now):
    short, long = now - 7 * DAY_MS, now - 30 * DAY_MS
    await Sample.filter(kind=BOOK_KIND, scope=BOOK_SCOPE, bucket_ms__lt=long).delete()
    # Ids and timestamps are integers, so downsampling is portable across SQLite and PostgreSQL.
    old = Sample.filter(kind=BOOK_KIND, scope=BOOK_SCOPE, bucket_ms__gte=long, bucket_ms__lt=short)
    cursor = 0
    while rows := await old.filter(id__gt=cursor).order_by("id").limit(1000).values_list("id", "bucket_ms"):
        cursor = rows[-1][0]
        discard = [row_id for row_id, minute in rows if minute % (5 * MINUTE_MS)]
        if discard:
            await Sample.filter(id__in=discard).delete()
    await Sample.exclude(Q(kind=BOOK_KIND, scope=BOOK_SCOPE)).filter(observed_ms__lt=long).delete()


async def archive_maintenance():
    while True:
        try:
            await compact_archive(clock_ms())
        except Exception:
            log.exception("Gate research archive maintenance failed")
        await asyncio.sleep(3600)


async def collect_books(pairs):
    delay = 1
    last_buckets = {}
    while True:
        try:
            async with connect(WS_URL, open_timeout=8, close_timeout=3, max_size=65_536, max_queue=16) as ws:
                for pair in pairs:
                    await ws.send(json.dumps({"time": clock_ms() // 1000, "channel": "spot.order_book", "event": "subscribe",
                                              "payload": [pair, "20", "1000ms"]}))
                log.info("Gate spot book collector connected for %s", ", ".join(pairs))
                while True:
                    message = json.loads(await asyncio.wait_for(ws.recv(), 45))
                    if message.get("error"):
                        raise ValueError("Gate rejected the book subscription")
                    if message.get("channel") != "spot.order_book" or message.get("event") != "update":
                        continue
                    raw = message.get("result") or {}
                    symbol = raw.get("s")
                    if symbol not in pairs:
                        continue
                    now = clock_ms()
                    try:
                        snapshot = normalize_book(raw, "gate_ws", now)
                    except (InvalidOperation, KeyError, ValueError, TypeError, OverflowError, OSError):
                        continue
                    bucket = snapshot["data_ms"] // MINUTE_MS
                    if now - snapshot["data_ms"] > BOOK_MAX_AGE_MS or bucket <= last_buckets.get(symbol, -1):
                        continue
                    await save_book(symbol, snapshot, now)
                    last_buckets[symbol] = bucket
                    delay = 1
        except (OSError, TimeoutError, WebSocketException, ValueError):
            log.warning("Gate spot book collector disconnected; retrying in %ss", delay)
        except Exception:
            log.exception("Gate spot book collector failed; retrying in %ss", delay)
        await asyncio.sleep(delay)
        delay = min(delay * 2, 60)
