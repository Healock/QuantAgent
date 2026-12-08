from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import AwareDatetime, Field, field_validator

from quantagent.models.news import NewsEvent
from quantagent.services.agent_group_contract import Contract, digest, utc
from quantagent.services.agent_group_tool_errors import ToolRejection

GATE_NEWS_URL = "https://api.gatemcp.ai/mcp/news"
PROTOCOL = "2025-03-26"
SCAN_LIMIT = 50
MAX_REPLY = 512_000


class NewsQuery(Contract):
    kind: Literal["media", "announcement"]
    start_at: AwareDatetime
    end_at: AwareDatetime
    keyword: str = Field(default="", max_length=100)
    limit: int = Field(default=5, ge=1, le=8, strict=True)

    @field_validator("start_at", "end_at", mode="before")
    @classmethod
    def require_iso_datetime(cls, value):
        if not isinstance(value, str) or not re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T", value):
            raise ValueError("Use an ISO 8601 timestamp with a timezone")
        return value


class NewsUnavailable(Exception):
    pass


def news_now():
    return datetime.now(timezone.utc)


def public_url(value):
    if isinstance(value, str) and len(value) <= 2048 and not any(c.isspace() for c in value):
        try:
            parsed = urlsplit(value)
        except ValueError:
            return None
        if parsed.scheme in {"https", "http"} and parsed.hostname and parsed.username is None:
            return value
    return None


def timestamp(value):
    if type(value) is int or (isinstance(value, str) and re.fullmatch(r"[0-9]{1,12}", value)):
        return datetime.fromtimestamp(int(value), tz=timezone.utc)
    raise ValueError("Invalid Gate publication timestamp")


def has_ticker(text, coin):
    return re.search(rf"(?<![A-Za-z0-9]){re.escape(coin)}(?![A-Za-z0-9])", text) is not None


def gate_item(raw, kind, coin, observed):
    if kind == "media":
        meta = raw["metadata"]
        title, source, url, text = meta["title"], meta["platform"], meta["url"], raw["text"]
        if meta["platform_type"] != "website":
            return None
        tickers = (meta.get("labels") or {}).get("tickers") or []
        if coin not in {ticker.upper() for ticker in tickers} and not has_ticker(f"{title} {text}", coin):
            return None
        published = timestamp(raw["create_time"])
    else:
        title, source, url, text = raw["title"], raw["platform"], raw["url"], raw["content"]
        if not has_ticker(f"{raw.get('coin_name', '')} {title} {text}", coin):
            return None
        url = public_url(url)
        if not url or source.lower() != "gate" or urlsplit(url).hostname not in {"gate.com", "www.gate.com"}:
            return None
        if not re.search(r"/(?:announcements|announcements/article)/[0-9]+/?$", urlsplit(url).path):
            return None
        published = timestamp(raw["publish_time"])
    provider_id = str(raw["id"])
    url = public_url(url)
    if raw["id"] is None or not title.strip() or not source.strip() or not url or not 0 < len(provider_id) <= 200:
        raise ValueError("Incomplete Gate news item")
    return {"key": "news:gate:" + digest([kind, source, provider_id]), "provider_id": provider_id,
            "kind": kind, "provider": "gate", "source": source[:100], "url": url,
            "headline": title.strip()[:300], "summary": text.strip()[:1200],
            "published_at": published.isoformat(), "first_observed_at": observed.isoformat()}


async def gate_rpc(client, method, params=None, *, rpc_id=None, url=GATE_NEWS_URL):
    payload = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        payload["params"] = params
    if rpc_id is not None:
        payload["id"] = rpc_id
    async with client.stream("POST", url, json=payload) as response:
        response.raise_for_status()
        if rpc_id is None:
            if response.status_code != 202:
                raise NewsUnavailable
            return None, response.headers
        data = bytearray()
        async for part in response.aiter_bytes(16_384):
            data.extend(part)
            if len(data) > MAX_REPLY:
                raise NewsUnavailable
        media_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if media_type == "text/event-stream":
            messages = ("\n".join(line[5:].lstrip(" ") for line in block.splitlines() if line.startswith("data:"))
                        for block in data.decode().replace("\r\n", "\n").split("\n\n"))
            replies = (json.loads(message) for message in messages if message)
            reply = next((entry for entry in replies if isinstance(entry, dict) and entry.get("id") == rpc_id), None)
        else:
            reply = json.loads(data)
        if not isinstance(reply, dict) or reply.get("id") != rpc_id or not isinstance(reply.get("result"), dict):
            raise NewsUnavailable
        return reply["result"], response.headers


async def gate_search(coin, query):
    if query.kind == "media":
        name = "news_feed_search_news"
        args = {"coin": coin, "sort_by": "time", "limit": SCAN_LIMIT,
                "start_time": str(int(query.start_at.timestamp())), "end_time": str(int(query.end_at.timestamp()))}
    else:
        name = "news_feed_get_exchange_announcements"
        args = {"coin": coin, "exchange": "gate", "from": int(query.start_at.timestamp()), "to": int(query.end_at.timestamp()),
                "limit": SCAN_LIMIT}
    async with asyncio.timeout(10), httpx.AsyncClient(
        headers={"Accept": "application/json, text/event-stream"}, timeout=httpx.Timeout(5, connect=3),
        follow_redirects=False, trust_env=False,
    ) as client:
        hello, headers = await gate_rpc(client, "initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
            "clientInfo": {"name": "quantagent-news", "version": "1"}}, rpc_id=1)
        if hello.get("protocolVersion") != PROTOCOL:
            raise NewsUnavailable
        client.headers["MCP-Protocol-Version"] = PROTOCOL
        if session := headers.get("Mcp-Session-Id"):
            client.headers["Mcp-Session-Id"] = session
        await gate_rpc(client, "notifications/initialized")
        result, _ = await gate_rpc(client, "tools/call", {"name": name, "arguments": args}, rpc_id=2)
    structured = result.get("structuredContent")
    if result.get("isError") or not isinstance(structured, dict) or not isinstance(structured.get("items"), list):
        raise NewsUnavailable
    raw = structured["items"]
    observed = news_now()
    items = []
    invalid = 0
    for entry in raw[:SCAN_LIMIT]:
        try:
            item = gate_item(entry, query.kind, coin, observed)
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError, OSError):
            invalid += 1
            continue
        if item is not None:
            items.append(item)
    if raw and invalid == min(len(raw), SCAN_LIMIT):
        raise NewsUnavailable
    return items, len(raw) >= SCAN_LIMIT or (
        isinstance(structured.get("total"), int) and structured["total"] > len(raw))


async def archive_search(symbol, query, cutoff):
    rows = await NewsEvent.filter(symbol=symbol, created_at__lte=cutoff, published_at__gte=query.start_at,
                                  published_at__lte=query.end_at).order_by("-published_at", "-id").limit(SCAN_LIMIT)
    items = []
    for row in rows:
        raw = row.raw_payload or {}
        kind = raw.get("kind") or raw.get("platform_type") or raw.get("event_source_type") or raw.get("mode")
        if kind in {"exchange", "announcement"}:
            kind = "announcement"
        elif kind in {"mock", "media"}:
            kind = "media"
        if kind != query.kind:
            continue
        items.append({"key": f"news:archive:{row.id}", "provider_id": str(row.id), "kind": kind,
                      "provider": "archive", "source": row.source, "url": public_url(raw.get("url")),
                      "headline": row.headline, "summary": (row.summary or "")[:1200],
                      "published_at": utc(row.published_at).isoformat(), "first_observed_at": utc(row.created_at).isoformat()})
    return items, len(rows) == SCAN_LIMIT


async def search_news(source, args, *, evidence_at, archived_only=False, snapshots=None):
    query = NewsQuery.model_validate(args)
    now = news_now()
    cutoff = min(now, evidence_at) if archived_only else now
    if not timedelta(0) < query.end_at - query.start_at <= timedelta(days=7) or query.end_at > cutoff:
        raise ToolRejection("NEWS_INVALID_WINDOW", f"Use an ascending ISO 8601 window of at most seven days ending at or before {cutoff.isoformat()}.")
    symbol = source.get("symbol", "").upper().replace("/", "_")
    coin = symbol.split("_", 1)[0]
    if not re.fullmatch(r"[A-Z0-9]{1,20}", coin):
        raise ToolRejection("NEWS_MARKET_UNAVAILABLE", "Configure a market for this group before querying news.")
    result = {"provider": "archive" if archived_only else "gate", "symbol": symbol, "kind": query.kind,
              "start_at": utc(query.start_at).isoformat(), "end_at": utc(query.end_at).isoformat(),
              "market_evidence_at": evidence_at.isoformat(), "query_at": now.isoformat(),
              "keyword": query.keyword, "scan_limit": SCAN_LIMIT}
    if not archived_only and query.kind == "announcement":
        result["exchange"] = "gate"
    try:
        items, truncated = (await archive_search(symbol, query, cutoff) if archived_only else await gate_search(coin, query))
    except (NewsUnavailable, httpx.HTTPError, ValueError, TimeoutError):
        return {**result, "status": "unavailable", "items": [],
                "guidance": "The news provider did not return a usable response. Retry once if needed or proceed without new news."}
    keyword = query.keyword.casefold()
    matches = {}
    for item in items:
        if snapshots is not None:
            item = snapshots.get(item["key"], item)
        if not query.start_at <= datetime.fromisoformat(item["published_at"]) <= query.end_at:
            continue
        if keyword and keyword not in f"{item['headline']} {item['summary']}".casefold():
            continue
        matches.setdefault(item["key"], item)
    ordered = sorted(matches.values(), key=lambda item: (item["published_at"], item["key"]), reverse=True)
    return {**result, "status": "available" if ordered else "empty", "items": ordered[:query.limit],
            "truncated": truncated or len(ordered) > query.limit}
