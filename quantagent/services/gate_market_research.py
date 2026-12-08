from __future__ import annotations

import asyncio
import json
import math
import zlib
from collections import deque
from datetime import datetime, timezone
from decimal import InvalidOperation
from time import monotonic
from typing import Literal

import httpx
from pydantic import AwareDatetime, Field, field_validator

from quantagent.services.agent_group_contract import Contract, digest
from quantagent.services.agent_group_tool_errors import ToolRejection
from quantagent.services.gate_book_archive import (
    BOOK_KIND, BOOK_MAX_AGE_MS, BOOK_SCOPE, MINUTE_MS, Sample, clock_ms, configured_pairs, decimal_text, normalize_book, save_book, utc_iso,
)
from quantagent.services.research_markets import PAIR_PATTERN

OPERATIONS = frozenset({"order_book", "funding_rate", "open_interest", "liquidations"})
INTERVALS = {"5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400}
REST = "https://api.gateio.ws/api/v4"
ARCHIVE = "https://download.gatedata.org/spot/orderbooks_slice/"
DETAIL_LIMIT = 1000
DETAIL_SUBQUERIES = 12
MAX_BODY = 1_500_000
MAX_EXPANDED_BOOK = 8_000_000
_stats_fields = {
    "open_interest": {"open_interest": "contracts", "open_interest_usd": "USDT", "mark_price": "mark_price"},
    "liquidations": {f"{side}_liq_{field}": unit for side in ("long", "short")
                     for field, unit in (("size", "contracts"), ("amount", "base"), ("usd", "USDT"))},
}
_rate_lock = asyncio.Lock()
_next_request = 0.0


class ResearchQuery(Contract):
    symbol: str = Field(pattern=PAIR_PATTERN, max_length=25)
    exchange: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9]{0,39}$")
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None
    mode: Literal["snapshot", "history"] = "history"
    interval: Literal["5m", "15m", "30m", "1h", "4h", "1d"] | None = None
    detail: Literal["aggregate", "sample"] | None = None

    @field_validator("start_at", "end_at", mode="before")
    @classmethod
    def require_iso_datetime(cls, value):
        if value is not None and (not isinstance(value, str) or len(value) > 40 or "T" not in value):
            raise ValueError("Use an ISO 8601 timestamp with a timezone")
        return value


class UpstreamError(Exception):
    def __init__(self, status, retry_after=None):
        self.status, self.retry_after = status, retry_after


async def gate_request(client, url, params=None, *, archive=False):
    global _next_request
    async with _rate_lock:
        await asyncio.sleep(max(0, _next_request - monotonic()))
        _next_request = monotonic() + .25
    async with client.stream("GET", url, params=params) as response:
        if response.status_code == 429:
            retry = response.headers.get("Retry-After", "")
            reset = response.headers.get("X-Gate-RateLimit-Reset-Timestamp", "")
            if not (retry.isascii() and retry.isdecimal() and len(retry) <= 9):
                retry = str(max(0, int(reset) - clock_ms() // 1000)) if (
                    reset.isascii() and reset.isdecimal() and len(reset) <= 10
                ) else None
            raise UpstreamError("rate_limited", retry)
        if archive and response.status_code == 404:
            return None
        body = bytearray()
        async for chunk in (response.aiter_raw(8192) if archive else response.aiter_bytes(8192)):
            body.extend(chunk)
            if len(body) > MAX_BODY:
                raise UpstreamError("unavailable")
        if response.status_code == 400:
            try:
                label = json.loads(body).get("label")
            except (ValueError, AttributeError):
                label = None
            if label in {"INVALID_CURRENCY_PAIR", "CURRENCY_PAIR_NOT_FOUND", "CONTRACT_NOT_FOUND", "INVALID_CONTRACT"}:
                raise UpstreamError("unsupported")
        response.raise_for_status()
        return bytes(body) if archive else json.loads(body)


def point(raw, stamp, observed, fields):
    record = {"data_time": utc_iso(stamp * 1000), "observed_at": utc_iso(observed)}
    for field in fields:
        if raw.get(field) is None:
            record[field] = None
        else:
            record[field] = decimal_text(raw[field])
    return record


def unique_timed(rows, field, start, end):
    if not isinstance(rows, list):
        raise UpstreamError("unavailable")
    selected = {}
    for row in rows:
        if not isinstance(row, dict) or type(row.get(field)) is not int:
            raise UpstreamError("unavailable")
        stamp = row[field]
        if start <= stamp < end:
            if stamp in selected and selected[stamp] != row:
                raise UpstreamError("unavailable")
            selected[stamp] = row
    return sorted(selected.items())


async def funding_history(client, contract, start, end):
    rows = await gate_request(client, REST + "/futures/usdt/funding_rate",
                              {"contract": contract, "from": start, "to": end - 1, "limit": 100})
    observed = clock_ms()
    items = [point(row, stamp, observed, ("r",)) for stamp, row in unique_timed(rows, "t", start, end)]
    partial = len(rows) >= 100 or any(item["r"] is None for item in items)
    return items[:100], {"bounded_by_provider_limit": len(rows) >= 100, "settled_only": True}, partial


async def contract_stats(client, contract, start, end, interval, kind):
    step = INTERVALS[interval]
    # Gate anchors the returned range on `to` and may include rows before `from`. Reapply the exact window.
    desired = range(math.ceil(start / step) * step, end, step)
    rows = await gate_request(client, REST + "/futures/usdt/contract_stats",
                              {"contract": contract, "from": start, "to": end - 1,
                               "interval": interval, "limit": len(desired) + 2})
    observed = clock_ms()
    items = [point(row, stamp, observed, _stats_fields[kind])
             for stamp, row in unique_timed(rows, "time", start, end) if stamp in desired]
    absent = len(desired) - len(items)
    coverage = {"interval": interval, "expected_points": len(desired), "missing_points": absent,
                "timestamp_semantics": "provider_stat_timestamp"}
    primary = ("open_interest",) if kind == "open_interest" else ("long_liq_size", "short_liq_size")
    return items, coverage, absent > 0 or any(item[field] is None for item in items for field in primary)


async def liquidation_samples(client, contract, start, end):
    queue = deque([(start, end, [])])
    resolved, unresolved, samples = [], [], []
    requests = 0
    interrupted = retry_after = None
    deadline = monotonic() + 15
    while queue:
        left, right, parent_rows = queue.popleft()
        initial = requests == 0
        try:
            if interrupted == "rate_limited":
                raise UpstreamError("rate_limited")
            if requests > DETAIL_SUBQUERIES or monotonic() >= deadline:
                raise UpstreamError("partial")
            requests += 1
            async with asyncio.timeout_at(asyncio.get_running_loop().time() + (deadline - monotonic())):
                rows = await gate_request(client, REST + "/futures/usdt/liq_orders",
                                          {"contract": contract, "from": left, "to": right - 1, "limit": DETAIL_LIMIT})
            if not isinstance(rows, list) or any(not isinstance(row, dict) or type(row.get("time")) is not int
                                                 or row.get("contract") != contract for row in rows):
                raise UpstreamError("unavailable")
            observed = clock_ms()
            own = [(row, observed) for row in rows if left <= row["time"] < right]
        except (UpstreamError, httpx.HTTPError, ValueError, TimeoutError) as exc:
            if initial:
                raise
            interrupted = exc.status if isinstance(exc, UpstreamError) else "unavailable"
            if isinstance(exc, UpstreamError) and exc.retry_after:
                retry_after = exc.retry_after
            unresolved.append([utc_iso(left * 1000), utc_iso(right * 1000)])
            samples.extend(parent_rows)
            continue
        if len(rows) >= DETAIL_LIMIT:
            if right - left > 1 and requests <= DETAIL_SUBQUERIES:
                mid = (left + right) // 2
                queue.append((left, mid, [entry for entry in own if entry[0]["time"] < mid]))
                queue.append((mid, right, [entry for entry in own if entry[0]["time"] >= mid]))
            else:
                unresolved.append([utc_iso(left * 1000), utc_iso(right * 1000)])
                samples.extend(own)
        else:
            resolved.append((left, right))
            samples.extend(own)
    selected = sorted(samples, key=lambda item: item[0]["time"], reverse=True)[:100]
    items = [point(row, row["time"], observed, ("size", "order_size", "left", "order_price", "fill_price"))
             for row, observed in selected]
    coverage = {"complete_feed": False, "unsaturated_subwindows": len(resolved), "unresolved_windows": unresolved,
                "upstream_requests": requests, "sample_truncated": len(samples) > len(selected)}
    if interrupted:
        coverage["incomplete_reason"] = interrupted
    if retry_after:
        coverage["retry_after"] = retry_after
    return items, coverage, bool(unresolved or coverage["sample_truncated"])


async def local_books(symbol, start, end, cutoff=None):
    query = Sample.filter(kind=BOOK_KIND, scope=BOOK_SCOPE, symbol=symbol,
                          bucket_ms__gte=(start // 60) * MINUTE_MS, bucket_ms__lt=end * 1000)
    if cutoff is not None:
        query = query.filter(observed_ms__lte=cutoff)
    rows = await query.order_by("bucket_ms").limit(60).values_list("payload", flat=True)
    return [row for row in rows if start * 1000 <= row["data_ms"] < end * 1000]


async def historical_books(client, symbol, start, end):
    hour = datetime.fromtimestamp(start, timezone.utc)
    url = ARCHIVE + f"{hour:%Y%m}/{symbol}-{hour:%Y%m%d%H}.gz"
    blob = await gate_request(client, url, archive=True)
    if blob is None:
        return []
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    data = decoder.decompress(blob, MAX_EXPANDED_BOOK + 1)
    if not decoder.eof or len(data) > MAX_EXPANDED_BOOK:
        raise UpstreamError("unavailable")
    now, buckets = clock_ms(), {}
    for line in data.splitlines():
        row = json.loads(line)
        stamp = int(row["current"])
        if start * 1000 <= stamp < end * 1000:
            minute = stamp // MINUTE_MS
            if minute not in buckets or stamp < buckets[minute]["data_ms"]:
                buckets[minute] = normalize_book(row, "gate_archive", now)
    return [buckets[minute] for minute in sorted(buckets)]


def milliseconds(stamp):
    return int(stamp.timestamp() * 1000)


def validate_window(kind, query, cutoff):
    if query.interval is not None and (kind not in {"open_interest", "liquidations"} or query.detail == "sample"):
        raise ToolRejection("MARKET_INVALID_ARGUMENTS", "interval is only for OI or aggregate liquidations.")
    if query.detail is not None and kind != "liquidations":
        raise ToolRejection("MARKET_INVALID_ARGUMENTS", "detail is only for liquidations.")
    if kind == BOOK_KIND and query.mode == "snapshot" and query.start_at is None and query.end_at is None:
        return None, None
    if query.mode != "history" or query.start_at is None or query.end_at is None:
        raise ToolRejection("MARKET_INVALID_WINDOW", "Use history with start_at and end_at, or order_book snapshot without dates.")
    start, end = int(query.start_at.timestamp()), int(query.end_at.timestamp())
    if query.start_at.microsecond or query.end_at.microsecond or not 0 < start < end or query.end_at > cutoff:
        raise ToolRejection("MARKET_INVALID_WINDOW", "Use ascending UTC second boundaries with end no later than the task cutoff.")
    span = end - start
    if kind == BOOK_KIND and start // 3600 != (end - 1) // 3600:
        raise ToolRejection("MARKET_INVALID_WINDOW", "Keep historical order book queries within one UTC clock hour.")
    if (kind == "funding_rate" and span > 30 * 86400) or (query.detail == "sample" and span > 3600):
        raise ToolRejection("MARKET_INVALID_WINDOW", "Funding allows up to 30 days; liquidation samples allow up to one hour.")
    if kind in {"open_interest", "liquidations"} and query.detail != "sample":
        step = INTERVALS[query.interval or "5m"]
        if start % step or end % step or span // step > 72:
            raise ToolRejection("MARKET_INVALID_WINDOW", "Align to the selected statistics interval and request at most 72 points.")
    return start, end


def unit_map(kind, base, quote, detail):
    if kind == BOOK_KIND:
        return {"price": f"{quote}/{base}", "size": base, "spread": f"{quote}/{base}"}
    if kind == "funding_rate":
        return {"r": "fraction_per_settlement"}
    if kind == "open_interest":
        return {"open_interest": "contracts", "open_interest_usd": quote, "mark_price": f"{quote}/{base}"}
    if detail == "sample":
        return {"size": "contracts", "order_size": "signed_contracts", "left": "contracts",
                "order_price": f"{quote}/{base}", "fill_price": f"{quote}/{base}"}
    return {field: base if unit == "base" else quote if unit == "USDT" else unit for field, unit in _stats_fields[kind].items()}


async def save_packet(symbol, kind, scope, end, packet, observed):
    # Preserve prior revisions. A later lookup cannot retroactively change what a replay can see.
    revision = digest([[{key: value for key, value in item.items() if key != "observed_at"}
                        for item in packet["items"]], packet["coverage"]])
    await Sample.bulk_create([Sample(symbol=symbol, kind=kind, scope=scope, revision=revision, bucket_ms=end * 1000,
                                     observed_ms=observed, payload=packet)], ignore_conflicts=True)


async def saved_packet(symbol, kind, scope, end, cutoff):
    row = await Sample.filter(symbol=symbol, kind=kind, scope=scope, bucket_ms=end * 1000,
                              observed_ms__lte=cutoff).order_by("-observed_ms", "-id").first()
    return row.payload if row else None


def result_packet(meta, status, items=(), coverage=None, **extra):
    # Stay below the 128k bridge limit even for wide prices and 20 levels on both sides.
    selected, size = [], 0
    for item in items:
        size += len(json.dumps(item, ensure_ascii=True))
        if size > 95_000:
            coverage = {**(coverage or {}), "output_truncated": True}
            status = "partial"
            break
        selected.append(item)
    result = {**meta, "status": status, "items": selected, "coverage": coverage or {}, **extra}
    return {**result, "key": "market:" + digest(result)} if selected else result


async def query_gate_research(kind, args, cutoff, *, strict=False):
    query = ResearchQuery.model_validate(args)
    symbol = query.symbol.upper().replace("/", "_")
    base, quote = symbol.split("_")
    detail = query.detail or ("aggregate" if kind == "liquidations" else None)
    meta = {"operation": kind, "exchange": "gate", "provider": "gate_public", "symbol": symbol.replace("_", "/"),
            "instrument_id": symbol, "market_type": "spot" if kind == BOOK_KIND else "usdt_perpetual",
            "units": unit_map(kind, base, quote, detail), "mode": query.mode}
    if detail:
        meta["detail"] = detail
    if kind != BOOK_KIND and quote != "USDT":
        return result_packet(meta, "unsupported", guidance="Use a USDT-settled Gate perpetual contract.")
    start, end = validate_window(kind, query, cutoff)
    cutoff_ms = milliseconds(cutoff)
    if strict and start is None:
        return result_packet(meta, "unsupported", guidance="Strict replay cannot use a current order book snapshot.")
    if start is not None:
        meta.update(start_at=utc_iso(start * 1000), end_at=utc_iso(end * 1000))
    interval = query.interval or "5m"
    scope = digest([start, end, interval, detail])
    if strict and kind != BOOK_KIND:
        saved = await saved_packet(symbol, kind, scope, end, cutoff_ms)
        return (result_packet(meta, saved["status"], saved["items"], saved["coverage"], archive_only=True) if saved
                else result_packet(meta, "empty", archive_only=True, guidance="No saved result for this window was visible at the replay cutoff."))
    allowed_errors = (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError, InvalidOperation, OSError, OverflowError, zlib.error)
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(5, connect=3), trust_env=False, follow_redirects=False) as client:
            if kind == BOOK_KIND and start is None:
                raw = await gate_request(client, REST + "/spot/order_book",
                                         {"currency_pair": symbol, "limit": 20, "with_id": "true"})
                observed = clock_ms()
                snapshot = normalize_book(raw, "gate_rest", observed)
                updated = milliseconds(datetime.fromisoformat(snapshot["book_updated_at"]))
                status = "stale" if observed - updated > BOOK_MAX_AGE_MS else "available"
                if status == "available" and symbol in configured_pairs():
                    await save_book(symbol, snapshot, observed)
                return result_packet(meta, status, [snapshot], {"snapshot_only": True})
            if kind == BOOK_KIND:
                local = await local_books(symbol, start, end, cutoff_ms if strict else None)
                expected = (end - 1) // 60 - start // 60 + 1
                archive_status = retry_after = None
                if strict and len(local) < expected:
                    saved = await saved_packet(symbol, kind, scope, end, cutoff_ms)
                    if saved:
                        by_minute = {item["data_ms"] // MINUTE_MS: item for item in saved["items"]}
                        by_minute.update({item["data_ms"] // MINUTE_MS: item for item in local})
                        local = [by_minute[minute] for minute in sorted(by_minute)]
                elif not strict and len(local) < expected:
                    try:
                        async with asyncio.timeout(9):
                            remote = await historical_books(client, symbol, start, end)
                        if remote:
                            archive = result_packet(meta, "partial" if len(remote) < expected else "available", remote)
                            await save_packet(symbol, kind, scope, end, archive, clock_ms())
                        by_minute = {item["data_ms"] // MINUTE_MS: item for item in remote}
                        by_minute.update({item["data_ms"] // MINUTE_MS: item for item in local})
                        local = [by_minute[minute] for minute in sorted(by_minute)]
                    except (UpstreamError, *allowed_errors) as exc:
                        archive_status = exc.status if isinstance(exc, UpstreamError) else "unavailable"
                        retry_after = exc.retry_after if isinstance(exc, UpstreamError) else None
                status = ((archive_status or "empty") if not local else "available" if len(local) == expected else "partial")
                coverage = {"expected_minutes": expected, "missing_minutes": expected - len(local),
                            "archive_status": archive_status}
                if retry_after is not None:
                    coverage["retry_after"] = retry_after
                return result_packet(meta, status, local, coverage, archive_only=strict)
            async with asyncio.timeout(18):
                if kind == "funding_rate":
                    items, coverage, partial = await funding_history(client, symbol, start, end)
                elif detail == "sample":
                    items, coverage, partial = await liquidation_samples(client, symbol, start, end)
                else:
                    items, coverage, partial = await contract_stats(client, symbol, start, end, interval, kind)
            status = "partial" if partial and (items or detail == "sample") else "available" if items else "empty"
            result = result_packet(meta, status, items, coverage)
            if items:
                await save_packet(symbol, kind, scope, end, result, clock_ms())
            return result
    except UpstreamError as exc:
        return result_packet(meta, exc.status, **({"retry_after": exc.retry_after} if exc.retry_after else {}))
    except allowed_errors:
        return result_packet(meta, "unavailable", guidance="Gate did not return usable research data for this request.")
