from datetime import datetime, timezone

from quantagent.api.core import create_app
from quantagent.api.routers.bots import (
    build_chat_honesty_guard,
    candle_window_is_stale,
    choose_market_tool_limit,
    choose_market_tool_timeframe,
    extract_requested_symbol,
    extract_requested_timeframe,
    is_market_analysis_intent,
    resolve_recent_requested_symbol,
    summarize_context_evidence,
)
from quantagent.services.display_time import normalize_user_time_to_utc


def test_extract_requested_symbol_detects_common_crypto_mentions():
    assert extract_requested_symbol("帮我看看BTC昨天晚上的行情，据说有点激烈？") == "BTC_USDT"
    assert extract_requested_symbol("比特币 5月26日 22:20 左右的震荡是怎么回事") == "BTC_USDT"
    assert extract_requested_symbol("ETH_USDT 现在多空怎么看") == "ETH_USDT"
    assert extract_requested_symbol("以太坊最近怎么样") == "ETH_USDT"
    assert extract_requested_symbol("最近行情怎么样") is None


def test_candle_window_is_stale_compares_latest_candle_to_timeframe():
    now = datetime(2026, 5, 26, 21, 30, tzinfo=timezone.utc)

    assert candle_window_is_stale(datetime(2026, 5, 26, 9, 0, tzinfo=timezone.utc), "1h", now=now) is True
    assert candle_window_is_stale(datetime(2026, 5, 26, 21, 0, tzinfo=timezone.utc), "1h", now=now) is False
    assert candle_window_is_stale(None, "1h", now=now) is True


def test_recent_symbol_context_can_be_reused_for_follow_up_questions():
    assert (
        resolve_recent_requested_symbol(
            "刚才出了点问题，现在你应该能正常获取5月26号 22:20左右的行情了",
            [
                "我想问的是BTC 5月26号 22:20左右的震荡是怎么回事",
                "帮我看看BTC昨天晚上的行情",
            ],
        )
        == "BTC_USDT"
    )


def test_market_tool_timeframe_uses_five_minutes_for_specific_clock_questions():
    assert choose_market_tool_timeframe("我想问的是5月26号 22:20左右的震荡是怎么回事", None, "1h") == "5m"
    assert choose_market_tool_timeframe("看一下1D长线趋势", "1d", "1h") == "1d"


def test_market_tool_limit_expands_for_specific_clock_questions():
    assert choose_market_tool_limit("我想问的是5月26号 22:20左右的震荡是怎么回事", "5m") == 200
    assert choose_market_tool_limit("最近行情怎么样", "1h") == 30


def test_normalize_user_time_to_utc_uses_display_timezone(monkeypatch):
    monkeypatch.setenv("QUANTAGENT_DISPLAY_TIMEZONE", "Asia/Shanghai")

    result = normalize_user_time_to_utc("2026-05-26 22:20:00")

    assert result["timezone"] == "Asia/Shanghai"
    assert result["utc"] == "2026-05-26T14:20:00Z"


def test_data_sources_public_list_route_accepts_no_trailing_slash():
    app = create_app()
    routes = [
        (getattr(route, "path", None), getattr(route, "methods", set()))
        for route in app.routes
    ]

    assert any(path == "/api/data-sources" and "GET" in methods for path, methods in routes)


def test_data_sources_public_create_route_accepts_no_trailing_slash():
    app = create_app()
    routes = [
        (getattr(route, "path", None), getattr(route, "methods", set()))
        for route in app.routes
    ]

    assert any(path == "/api/data-sources" and "POST" in methods for path, methods in routes)


def test_strategy_backtests_routes_are_exposed():
    app = create_app()
    routes = [
        (getattr(route, "path", None), getattr(route, "methods", set()))
        for route in app.routes
    ]

    assert any(path == "/api/strategies/{strategy_id}/backtests" and "GET" in methods for path, methods in routes)
    assert any(path == "/api/strategies/{strategy_id}/backtests" and "POST" in methods for path, methods in routes)


def test_market_analysis_intent_detects_trading_questions():
    assert is_market_analysis_intent("最近以太坊行情怎么样？怎么做单比较好？") is True
    assert is_market_analysis_intent("ETH_USDT 现在多空怎么看，止损放哪里？") is True
    assert is_market_analysis_intent("帮我把策略名字改一下") is False


def test_context_evidence_summary_exposes_market_news_and_account():
    summary = summarize_context_evidence(
        {
            "market_context": {
                "provider": "ccxt",
                "exchange": "gate",
                "symbol": "ETH_USDT",
                "timeframe": "1h",
                "window_candles": 20,
                "window_start": "2026-05-25T14:00:00",
                "window_end": "2026-05-26T09:00:00",
                "close_change_pct": -1.555281,
                "candles": [{"close": 2103.8}, {"close": 2071.08}],
            },
            "news_context": {
                "profile": {"name": "Mock News Timeline", "mode": "mock"},
                "events": [{"headline": "Exchange liquidity disruption reported", "sentiment": -0.9}],
            },
            "account_context": {"current_cash": 10000, "realized_pnl": 0},
            "strategy_context": {"active": {"name": "Bollinger Strategy", "version": "1.0.0"}},
        }
    )

    assert summary["market"]["symbol"] == "ETH_USDT"
    assert summary["market"]["latest_close"] == 2071.08
    assert summary["market"]["close_change_pct"] == -1.555281
    assert summary["news"]["event_count"] == 1
    assert summary["account"]["current_cash"] == 10000
    assert summary["strategy"]["active_name"] == "Bollinger Strategy"


def test_chat_honesty_guard_requires_evidence_for_specific_market_claims():
    guard = build_chat_honesty_guard()

    assert "Do not invent prices" in guard
    assert "market_context" in guard
    assert "tool result" in guard


def test_extract_requested_timeframe_detects_daily_market_questions():
    assert extract_requested_timeframe("你能看一下，1D时间周期，总结一下长线的趋势吗") == "1d"
    assert extract_requested_timeframe("请看 ETH_USDT 日线 K 线") == "1d"
    assert extract_requested_timeframe("show BTC 4H timeframe trend") == "4h"
    assert extract_requested_timeframe("最近20个小时行情怎么样") is None
