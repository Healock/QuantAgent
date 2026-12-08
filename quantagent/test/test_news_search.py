from datetime import datetime, timedelta, timezone

import httpx
import pytest

from quantagent.services import news_search as news
from quantagent.services.agent_group_tool_errors import ToolRejection

NOW = datetime(2026, 12, 7, 8, tzinfo=timezone.utc)
WINDOW = {"start_at": (NOW - timedelta(hours=6)).isoformat(), "end_at": NOW.isoformat()}
MARKET = {"symbol": "BTC_USDT"}


def media(id, title="BTC treasury expands", *, ticker="BTC", published=NOW, platform_type="website"):
    return {"id": id, "create_time": int(published.timestamp()), "text": title, "metadata": {
        "title": title, "url": f"https://example.org/news/{id}", "platform": "fixture", "platform_type": platform_type,
        "labels": {"tickers": [ticker]},
    }}


@pytest.mark.parametrize("kind", ["media", "announcement"])
async def test_gate_news_mcp_filters_and_normalizes(kind, monkeypatch):
    calls = []
    stamp = str(int((NOW - timedelta(minutes=1)).timestamp()))
    announcement = {"id": "42", "publish_time": stamp, "title": "BTC settlement", "content": "Official bulletin",
                    "platform": "gate", "url": "https://www.gate.com/announcements/article/42", "coin_name": "BTC"}
    original = httpx.AsyncClient

    def respond(request):
        import json

        payload = json.loads(request.content)
        calls.append(payload["method"])
        if payload["method"] == "initialize":
            return httpx.Response(200, headers={"Mcp-Session-Id": "fixture"}, json={"id": 1, "result": {"protocolVersion": news.PROTOCOL}})
        assert request.headers["Mcp-Session-Id"] == "fixture"
        assert request.headers["MCP-Protocol-Version"] == news.PROTOCOL
        if payload["method"] == "notifications/initialized":
            return httpx.Response(202)
        args = payload["params"]["arguments"]
        assert args["coin"] == "BTC" and "query" not in args
        if kind == "media":
            assert payload["params"]["name"] == "news_feed_search_news"
            assert type(args["start_time"]) is str and type(args["end_time"]) is str
            items = [media(1), media(2, "ETH treasury", ticker="ETH"), media(3, published=NOW + timedelta(seconds=1)),
                     media(4, "BTC flow"), media(5, platform_type="twitter")]
        else:
            assert payload["params"]["name"] == "news_feed_get_exchange_announcements"
            assert type(args["from"]) is int and type(args["to"]) is int and args["exchange"] == "gate"
            items = [announcement, {**announcement, "id": "43", "url": "https://blog.mexc.com/trends/43", "platform": "mexc"}]
        return httpx.Response(200, json={"id": 2, "result": {"structuredContent": {"items": items, "total": 60}}})

    monkeypatch.setattr(news, "news_now", lambda: NOW)
    monkeypatch.setattr(news.httpx, "AsyncClient", lambda **kwargs: original(**kwargs, transport=httpx.MockTransport(respond)))
    args = {**WINDOW, "kind": kind, "keyword": "treasury" if kind == "media" else "settlement"}
    output = await news.search_news(MARKET, args, evidence_at=NOW - timedelta(hours=1))
    assert calls == ["initialize", "notifications/initialized", "tools/call"]
    assert output["status"] == "available" and output["truncated"] is True
    assert output["market_evidence_at"] < output["query_at"]
    item, = output["items"]
    assert item["provider_id"] == ("1" if kind == "media" else "42")
    assert item["kind"] == kind and item["first_observed_at"] == NOW.isoformat()
    assert item["url"].startswith("https://") and item["key"].startswith("news:gate:")
    assert (await news.search_news(MARKET, args, evidence_at=NOW))["items"][0]["key"] == item["key"]


async def test_news_window_and_empty_upstream_failure(monkeypatch):
    async def unavailable(*_):
        raise httpx.ConnectError("upstream down")

    monkeypatch.setattr(news, "news_now", lambda: NOW)
    monkeypatch.setattr(news, "gate_search", unavailable)
    args = {**WINDOW, "kind": "media"}
    assert (await news.search_news(MARKET, args, evidence_at=NOW))["status"] == "unavailable"
    with pytest.raises(ToolRejection, match="NEWS_INVALID_WINDOW"):
        await news.search_news(MARKET, args, evidence_at=NOW - timedelta(hours=1), archived_only=True)

    async def no_results(*_):
        return [], False

    monkeypatch.setattr(news, "gate_search", no_results)
    assert (await news.search_news(MARKET, args, evidence_at=NOW))["status"] == "empty"
