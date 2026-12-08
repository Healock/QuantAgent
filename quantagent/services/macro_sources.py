from __future__ import annotations

import asyncio
import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

import httpx

from quantagent.services.news_search import NewsUnavailable, PROTOCOL, gate_rpc

GATE = "https://api.gatemcp.ai/mcp/info"
BLS = "https://www.bls.gov/news.release/"
FRASER = "https://fraser.stlouisfed.org"
INDEX = "/title/consumer-price-index-6838"
SCAN = 100
ET = ZoneInfo("America/New_York")
MONTHS = {name.lower(): index for index, name in enumerate(calendar.month_name) if name}
MONTH = "|".join(MONTHS)
GATE_CPI = re.compile(rf"CPI Report \(({MONTH}) (\d{{4}}) data\)", re.I)
RELEASE_CPI = re.compile(rf"CONSUMER PRICE INDEX\s*[-–—]\s*({MONTH}) (\d{{4}})", re.I)
RELEASE_TIME = re.compile(rf"embargoed until\s+(\d{{1,2}}):(\d{{2}})\s+([ap])\.?m\.?\s*\(ET\)\s+"
                          rf"(?:[a-z]+,?\s+)?({MONTH}) (\d{{1,2}}), (\d{{4}})", re.I)
ARCHIVE_PATH = re.compile(rf'{INDEX}/(?:consumer-price-index-)?({MONTH})-(\d{{4}})-\d{{1,12}}(?=")', re.I)
BLS_ID = re.compile(r"\bUSDL[–-](\d{2})[–-](\d{3,6})\b", re.I)
NETWORK_ERRORS = (httpx.HTTPError, TimeoutError, NewsUnavailable, ValueError, KeyError, TypeError, OverflowError)


@dataclass(frozen=True)
class Batch:
    items: list
    status: str


def moment():
    return datetime.now(timezone.utc)


def stamp(value):
    return value.astimezone(timezone.utc).isoformat() if value is not None else None


def wall(day, hour, minute):
    naive = datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute)
    first, second = naive.replace(tzinfo=ET), naive.replace(tzinfo=ET, fold=1)
    return first if first.utcoffset() == second.utcoffset() else None


def report_period(month, year):
    return f"{year}-{MONTHS[month.lower()]:02}"


def gate_event(raw):
    if not isinstance(raw, dict):
        return None
    key, title, kind = (raw.get(name) for name in ("event_id", "event_name", "event_type"))
    if not (isinstance(key, str) and re.fullmatch(r"[\w-]{1,100}", key, re.ASCII)
            and isinstance(title, str) and 0 < len(title) <= 240
            and isinstance(kind, str) and re.fullmatch(r"[A-Za-z0-9 _-]{1,40}", kind)):
        return None
    # Gate encodes a calendar date at midnight UTC, with a separate ET wall clock.
    raw_fields = {name: value[:300] for name in ("event_date", "event_end_date", "event_time", "part_date", "status", "statement_url")
                  if isinstance(value := raw.get(name), str)}
    for name in ("has_press_conf", "has_projections"):
        if type(raw.get(name)) in (int, bool) and raw[name] in (0, 1):
            raw_fields[name] = raw[name]
    try:
        day = date.fromisoformat(raw_fields.get("event_date", "")[:10])
        last_day = date.fromisoformat(raw_fields["event_end_date"][:10]) if raw_fields.get("event_end_date") else day
        time = re.fullmatch(r"(\d{1,2}):(\d{2})\s+ET", raw_fields.get("event_time", ""))
        scheduled = wall(day, *map(int, time.groups())) if time and day == last_day else None
    except ValueError:
        return None
    period = GATE_CPI.fullmatch(title) if kind.upper() == "CPI" else None
    region = "US" if period else None
    day_utc = scheduled.astimezone(timezone.utc).date() if scheduled else day
    return {"source": "gate_info", "source_key": key, "url": GATE, "title": title, "region": region,
            "type": kind.upper(), "report_period": report_period(*period.groups()) if period else None,
            "event_day": day_utc.isoformat(), "source_day": day.isoformat(),
            "scheduled_at": stamp(scheduled), "actual_release_at": None, "release_not_before_at": None,
            "status": raw_fields.get("status"), "values": None, "raw": raw_fields}


async def gate_calendar(start, end):
    try:
        async with asyncio.timeout(10), httpx.AsyncClient(
            headers={"Accept": "application/json, text/event-stream"}, timeout=httpx.Timeout(5, connect=3),
            follow_redirects=False, trust_env=False,
        ) as client:
            hello, headers = await gate_rpc(client, "initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                "clientInfo": {"name": "quantagent-macro", "version": "1"}}, rpc_id=1, url=GATE)
            if hello.get("protocolVersion") != PROTOCOL:
                raise NewsUnavailable
            client.headers["MCP-Protocol-Version"] = PROTOCOL
            if session := headers.get("Mcp-Session-Id"):
                client.headers["Mcp-Session-Id"] = session
            await gate_rpc(client, "notifications/initialized", url=GATE)
            result, _ = await gate_rpc(client, "tools/call", {"name": "info_macro_get_economic_calendar", "arguments": {
                "start_date": (start - timedelta(days=1)).isoformat(), "end_date": end.isoformat(), "size": SCAN}}, rpc_id=2, url=GATE)
            data = result.get("structuredContent")
            if result.get("isError") or not isinstance(data, dict) or not isinstance(data.get("items"), list):
                raise NewsUnavailable
            entries = data["items"]
            items = [item for raw in entries[:SCAN] if (item := gate_event(raw))]
            duplicates = {key for key in {item["source_key"] for item in items}
                          if len([item for item in items if item["source_key"] == key]) > 1}
            partial = len(items) != len(entries) or len(entries) >= SCAN or bool(duplicates) or (
                type(data.get("total")) is int and data["total"] > len(entries))
            return Batch([item for item in items if item["source_key"] not in duplicates], "partial" if partial else "ok")
    except NETWORK_ERRORS:
        return Batch([], "unavailable")


class ReleaseText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_pre = False
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag == "pre":
            self.in_pre = True
        elif tag == "br" and self.in_pre:
            self.text.append(" ")

    def handle_endtag(self, tag):
        if tag == "pre":
            self.in_pre = False
            self.text.append(" ")

    def handle_data(self, data):
        if self.in_pre:
            self.text.append(data)


def change(text):
    if not text:
        return None
    match = re.fullmatch(r"(increased|rose|decreased|fell|declined) (\d{1,2}\.\d) percent", text, re.I)
    if not match:
        return 0.0 if text.lower() in {"was unchanged", "was essentially unchanged"} else None
    return float(match[2]) * (1 if match[1].lower() in {"increased", "rose"} else -1)


CHANGE = r"((?:increased|rose|decreased|fell|declined) \d{1,2}\.\d percent|was (?:essentially )?unchanged)"


def bls_event(html, url, expected_period=None):
    extractor = ReleaseText()
    extractor.feed(html)
    text = " ".join("".join(extractor.text).split())
    clock, issue, title = RELEASE_TIME.search(text[:1000]), BLS_ID.search(text[:1000]), RELEASE_CPI.search(text[:1800])
    if not (clock and issue and title and clock.start() < issue.start() < title.start()):
        return None
    period = report_period(*title.groups())
    hour, minute, half, month, day, year = clock.groups()
    day = date(int(year), MONTHS[month.lower()], int(day))
    if (expected_period and period != expected_period) or period >= day.isoformat()[:7] or not 1 <= int(hour) <= 12:
        return None
    declared = wall(day, int(hour) % 12 + (12 if half.lower() == "p" else 0), int(minute))
    if not declared:
        return None
    intro = text[title.end():title.end() + 560]
    if "Bureau of Labor Statistics" not in intro:
        return None
    monthly = re.search(r"^\s*The Consumer Price Index for All Urban Consumers \(CPI-U\) "
                        + CHANGE + r" on a seasonally adjusted basis", intro, re.I)
    annual = re.search(r"Over the last 12 months, the all items index " + CHANGE + r" before seasonal adjustment", intro, re.I)
    release_id = f"USDL-{issue[1]}-{issue[2]}"
    return {"source": "bls_cpi", "source_key": release_id, "url": url, "title": title[0], "region": "US", "type": "CPI",
            "report_period": period, "event_day": declared.astimezone(timezone.utc).date().isoformat(), "source_day": day.isoformat(),
            "scheduled_at": None, "actual_release_at": None, "release_not_before_at": stamp(declared), "status": "release_document",
            "values": {"actual": {"cpi_u_mom_sa_pct": change(monthly[1] if monthly else None),
                                  "cpi_u_yoy_nsa_pct": change(annual[1] if annual else None)},
                       "forecast": None, "previous": None, "revised": None},
            "raw": {"embargo": clock[0], "release_id": release_id}}


async def public_html(client, url):
    async with client.stream("GET", url) as response:
        response.raise_for_status()
        if "text/html" not in response.headers.get("content-type", ""):
            raise ValueError("Expected an HTML release")
        body = bytearray()
        async for part in response.aiter_bytes(32_768):
            body.extend(part)
            if len(body) > 3_000_000:
                raise ValueError("Release body too large")
        return body.decode(response.encoding or "utf-8", errors="replace")


async def bls_calendar(start, end, gate):
    """Read originally issued CPI releases, not a present-day time series."""
    async with httpx.AsyncClient(follow_redirects=False, trust_env=False, timeout=httpx.Timeout(5, connect=3)) as client:
        async def load(url, period=None):
            try:
                return bls_event(await public_html(client, url), url, period), False
            except NETWORK_ERRORS:
                return None, True

        # Also search the archival catalog independently of Gate's (shorter) coverage.
        async def archived():
            try:
                index = (await public_html(client, FRASER + INDEX)).replace("\\/", "/")
            except NETWORK_ERRORS:
                return [], False
            paths = {}
            for match in ARCHIVE_PATH.finditer(index):
                period = report_period(*match.groups())
                paths.setdefault(period, set()).add(match[0])
            periods = {item["report_period"] for item in gate if item["report_period"]}
            for day_offset in range((end - start).days + 2):
                day = start - timedelta(days=1) + timedelta(days=day_offset)
                for offset in (1, 2):
                    year, month = divmod(day.year * 12 + day.month - 1 - offset, 12)
                    periods.add(f"{year:04}-{month + 1:02}")
            selected = [(FRASER + next(iter(paths[period])) + "/fulltext", period)
                        for period in sorted(periods, reverse=True) if len(paths.get(period, ())) == 1]
            return await asyncio.gather(*(load(url, period) for url, period in selected[:5])), True

        official = [(BLS + "cpi.nr0.htm", None)]
        for item in (item for item in gate if item["report_period"] and item["source_day"] <= moment().date().isoformat()):
            day = date.fromisoformat(item["source_day"])
            official.append((BLS + f"archives/cpi_{day:%m%d%Y}.htm", item["report_period"]))
        direct, (archive, index_ok) = await asyncio.gather(
            asyncio.gather(*(load(url, period) for url, period in dict.fromkeys(official[:4]))), archived())
        matches = {}
        for item, _ in [*direct, *archive]:
            if item and start.isoformat() <= item["event_day"] <= end.isoformat():
                # Prefer the official endpoint. The mirror is transport, not a second publisher.
                matches.setdefault(item["source_key"], item)
        missing = any(item["report_period"] and item["source_day"] < moment().date().isoformat()
                      and not any(release["report_period"] == item["report_period"] for release in matches.values())
                      for item in gate)
        parsed = any(item for item, _ in [*direct, *archive])
        incomplete = any(any(value is None for value in item["values"]["actual"].values())
                         for item in matches.values())
        status = "partial" if missing or incomplete or any(error for _, error in archive) or not index_ok else "ok"
        if not parsed and (missing or not index_ok) and all(error for _, error in direct):
            status = "unavailable"
        return Batch(list(matches.values()), status)
