from quantagent.api.core import create_app
from quantagent.api.routers.agent_tools import AgentCodeRunPayload, require_agent_code_admin
from quantagent.services.agent_tools import (
    AGENT_LEGACY_SDK_FILENAME,
    AGENT_RUN_FILENAME,
    AGENT_SDK_PACKAGE_DIR,
    AgentToolError,
    build_agent_sdk_code,
    build_agent_tool_manifest,
    classify_analysis_status,
    create_agent_tool_context,
    extract_analysis_report_from_stdout,
    get_agent_tool_context,
    parse_lookback_to_limit,
    summarize_tool_result,
    write_agent_sdk_files,
)
from quantagent.models import AgentRun, AgentToolCall
from pydantic import ValidationError


def test_agent_tools_routes_are_exposed():
    app = create_app()
    routes = [(getattr(route, "path", None), getattr(route, "methods", set())) for route in app.routes]

    assert any(path == "/api/agent-tools/run-code" and "POST" in methods for path, methods in routes)
    assert any(path == "/api/agent-tools/rpc" and "POST" in methods for path, methods in routes)


def test_agent_tool_context_rejects_invalid_token():
    context = create_agent_tool_context(permissions={"market.snapshot"})

    try:
        get_agent_tool_context(context.run_id, "wrong-token")
    except AgentToolError as exc:
        assert "Invalid agent tool token" in str(exc)
    else:
        raise AssertionError("invalid token should be rejected")


def test_agent_tool_context_enforces_permissions():
    context = create_agent_tool_context(permissions={"market.snapshot"})

    context.assert_can_call("market.snapshot")
    try:
        context.assert_can_call("portfolio.paper_state")
    except AgentToolError as exc:
        assert "not allowed" in str(exc)
    else:
        raise AssertionError("unlisted tool should be rejected")


def test_agent_tool_manifest_is_self_describing():
    manifest = build_agent_tool_manifest()

    assert "tool_selection" in manifest
    assert "predefined_methods" in manifest
    assert "analysis" in manifest["tool_layers"]
    names = {tool["name"] for tool in manifest["tools"]}
    assert {
        "market.list_data_sources",
        "market.list_symbols",
        "market.get_candles",
        "market.get_candles_frame",
        "market.analyze_trend",
        "market.volatility_stats",
        "market.volume_spikes",
        "market.indicator_snapshot",
        "news.get_recent",
        "portfolio.get_state",
    }.issubset(names)
    for tool in manifest["tools"]:
        assert tool["docstring"]
        assert tool["signature"].startswith(tool["name"].split(".")[-1] + "(")
        assert isinstance(tool["parameters"], list)
        assert tool["layer"] in {"fact", "analysis", "validation", "report"}
        assert tool["preferred_when"]
        assert isinstance(tool["intent_examples"], list)


def test_agent_tool_manifest_teaches_semantic_tool_selection():
    manifest = build_agent_tool_manifest()
    tools = {tool["name"]: tool for tool in manifest["tools"]}

    trend = tools["market.analyze_trend"]
    raw = tools["market.get_candles"]
    volatility = tools["market.volatility_stats"]

    assert trend["layer"] == "analysis"
    assert "trend" in trend["capability"]
    assert "year-to-date" in " ".join(trend["intent_examples"])
    assert "Use before raw candle access" in trend["preferred_when"]
    assert raw["layer"] == "fact"
    assert "Prefer analysis tools first" in raw["avoid_when"]
    assert "largest single-candle" in " ".join(volatility["intent_examples"])


def test_low_level_candle_summary_suggests_analysis_tools():
    summary = summarize_tool_result(
        "market.get_candles",
        {
            "symbol": "SOL_USDT",
            "timeframe": "1d",
            "lookback": "ytd",
            "count": 146,
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-05-26T00:00:00Z",
            "candles": [{"close": 83.73}],
        },
    )

    assert summary["suggested_next_tools"][0]["tool"] == "market.analyze_trend"
    assert "trend" in summary["suggested_next_tools"][0]["reason"].lower()



def test_agent_sdk_exposes_market_tools_without_order_execution():
    sdk = build_agent_sdk_code("http://engine:7800", "run-1", "secret-token")

    assert 'tool_name": tool_name' in sdk
    assert "market.get_candles" in sdk
    assert "market.snapshot" in sdk
    assert "TOOL_MANIFEST" in sdk
    assert "execute_order" not in sdk.lower()
    assert "place_order" not in sdk.lower()
    assert "submit_trade" not in sdk.lower()


def test_agent_sdk_refreshes_market_data_by_default():
    sdk = build_agent_sdk_code("http://engine:7800", "run-1", "secret-token")

    assert 'def get_candles(self, symbol: str = "ETH_USDT", timeframe: str = "1h", lookback=None, start_at=None, end_at=None, limit=None, data_source_id=None, force_refresh: bool = True)' in sdk
    assert '"""Return OHLCV candles as structured data.' in sdk
    assert 'Prefer lookback="7d"' in sdk


def test_parse_lookback_to_limit_uses_timeframe():
    assert parse_lookback_to_limit("7d", "4h") == 42
    assert parse_lookback_to_limit("7d", "1h") == 168
    assert parse_lookback_to_limit("24h", "15m") == 96
    assert parse_lookback_to_limit("ytd", "1d", now_utc="2026-05-27T00:00:00Z") == 147


def test_agent_sdk_exposes_analysis_data_and_report_helpers():
    sdk = build_agent_sdk_code("http://engine:7800", "run-1", "secret-token")

    assert "import atexit" in sdk
    assert "class _CandleResult(list)" in sdk
    assert "class _Data" in sdk
    assert "def candles(" in sdk
    assert "def get_candles_frame(" in sdk
    assert "def analyze_trend(" in sdk
    assert "def volatility_stats(" in sdk
    assert "def volume_spikes(" in sdk
    assert "def indicator_snapshot(" in sdk
    assert "class _News" in sdk
    assert "class _Portfolio" in sdk
    assert "max_rows=20000" in sdk
    assert "class _Report" in sdk
    assert "def log(self, text)" in sdk
    assert "def metric(self, name, value)" in sdk
    assert "def table(self, name, rows, limit=50)" in sdk
    assert "def conclusion(self, text)" in sdk
    assert "def remember(self, text, category=" in sdk
    assert "def dream(self, title, text" in sdk
    assert "def print_json_if_not_empty(self)" in sdk
    assert "atexit.register(report.print_json_if_not_empty)" in sdk
    assert "data = _Data()" in sdk
    assert "news = _News()" in sdk
    assert "portfolio = _Portfolio()" in sdk
    assert "report = _Report()" in sdk


def test_agent_tool_manifest_exposes_memory_and_dream_helpers():
    manifest = build_agent_tool_manifest()
    names = {tool["name"] for tool in manifest["tools"]}

    assert "memory.append" in names
    assert "dreams.append" in names
    memory_tool = next(tool for tool in manifest["tools"] if tool["name"] == "memory.append")
    assert "stable" in memory_tool["docstring"].lower()
    dreams_tool = next(tool for tool in manifest["tools"] if tool["name"] == "dreams.append")
    assert "reflection" in dreams_tool["docstring"].lower()


def test_agent_sdk_market_get_candles_is_dataframe_friendly():
    namespace: dict[str, object] = {}
    exec(build_agent_sdk_code("http://engine:7800", "run-1", "secret-token"), namespace)

    namespace["_call_tool"] = lambda _tool, _args=None: {
        "symbol": "ETH_USDT",
        "count": 1,
        "candles": [{"time": "2026-05-27T12:00:00Z", "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 10}],
    }
    result = namespace["market"].get_candles()

    assert result.get("count") == 1
    assert result["candles"][0]["close"] == 1.5
    assert list(result)[0]["open"] == 1


def test_agent_sdk_forwards_lookback_to_market_tool():
    namespace: dict[str, object] = {}
    exec(build_agent_sdk_code("http://engine:7800", "run-1", "secret-token"), namespace)
    calls = []
    namespace["_call_tool"] = lambda tool, args=None: calls.append((tool, args)) or {"candles": []}

    namespace["market"].get_candles(symbol="BTC_USDT", lookback="7d", timeframe="4h")

    assert calls == [
        (
            "market.get_candles",
            {
                "symbol": "BTC_USDT",
                "timeframe": "4h",
                "lookback": "7d",
                "start_at": None,
                "end_at": None,
                "limit": None,
                "data_source_id": None,
                "force_refresh": True,
            },
        )
    ]


def test_agent_sdk_forwards_limit_to_high_level_trend_tool():
    namespace: dict[str, object] = {}
    exec(build_agent_sdk_code("http://engine:7800", "run-1", "secret-token"), namespace)
    calls = []
    namespace["_call_tool"] = lambda tool, args=None: calls.append((tool, args)) or {"change_pct": 0}

    namespace["market"].analyze_trend(symbol="BTC_USDT", timeframe="4h", limit=50)

    assert calls == [
        (
            "market.analyze_trend",
            {
                "symbol": "BTC_USDT",
                "lookback": "7d",
                "timeframe": "4h",
                "start_at": None,
                "end_at": None,
                "limit": 50,
                "data_source_id": None,
                "force_refresh": True,
            },
        )
    ]


def test_agent_sdk_forwards_ytd_and_dates_to_high_level_trend_tool():
    namespace: dict[str, object] = {}
    exec(build_agent_sdk_code("http://engine:7800", "run-1", "secret-token"), namespace)
    calls = []
    namespace["_call_tool"] = lambda tool, args=None: calls.append((tool, args)) or {"change_pct": 0}

    namespace["market"].analyze_trend(symbol="SOL_USDT", timeframe="1d", lookback="ytd", start_at="2026-01-01T00:00:00Z", end_at="2026-05-27T00:00:00Z")

    assert calls == [
        (
            "market.analyze_trend",
            {
                "symbol": "SOL_USDT",
                "lookback": "ytd",
                "timeframe": "1d",
                "start_at": "2026-01-01T00:00:00Z",
                "end_at": "2026-05-27T00:00:00Z",
                "limit": None,
                "data_source_id": None,
                "force_refresh": True,
            },
        )
    ]


def test_agent_sdk_rejects_unknown_tool_parameters_locally():
    namespace: dict[str, object] = {}
    exec(build_agent_sdk_code("http://engine:7800", "run-1", "secret-token"), namespace)

    try:
        namespace["market"].get_candles_frame(symbol="BTC_USDT", provider="ccxt", exchange="gate")
    except TypeError as exc:
        assert "unexpected keyword argument" in str(exc)
    else:
        raise AssertionError("unknown kwargs should be rejected before RPC")


def test_high_level_tool_summaries_do_not_include_raw_candles():
    summary = summarize_tool_result(
        "market.analyze_trend",
        {
            "data_source": {"name": "CCXT GATE", "provider": "ccxt", "exchange": "gate"},
            "symbol": "BTC_USDT",
            "timeframe": "4h",
            "lookback": "7d",
            "count": 42,
            "start": "2026-05-20T00:00:00Z",
            "end": "2026-05-27T00:00:00Z",
            "change_pct": -2.4,
            "summary": "BTC weakened over the weekly window.",
            "raw_candles": [{"close": 1}],
        },
    )

    assert summary["symbol"] == "BTC_USDT"
    assert summary["change_pct"] == -2.4
    assert summary["count"] == 42
    assert summary["evidence_sections"]["tool_facts"]
    assert "BTC_USDT" in summary["evidence_sections"]["tool_facts"][0]
    assert summary["evidence_sections"]["inference_hints"]
    assert any("interpretation" in item.lower() for item in summary["evidence_sections"]["missing_evidence"])
    assert "raw_candles" not in summary


def test_volatility_summary_separates_facts_from_inference_hints():
    summary = summarize_tool_result(
        "market.volatility_stats",
        {
            "symbol": "SOL_USDT",
            "timeframe": "1d",
            "lookback": "365d",
            "count": 365,
            "start": "2025-05-26T00:00:00Z",
            "end": "2026-05-26T00:00:00Z",
            "average_amplitude_pct": 5.82,
            "max_gain_candle": {"time": "2026-02-06T00:00:00Z", "change_pct": 11.64},
            "max_loss_candle": {"time": "2026-02-05T00:00:00Z", "change_pct": -14.95},
            "highest_volume_candle": {"time": "2025-10-10T00:00:00Z", "volume": 1987588.22},
        },
    )

    sections = summary["evidence_sections"]
    assert any("average amplitude" in item.lower() for item in sections["tool_facts"])
    assert any("support" in item.lower() for item in sections["inference_hints"])
    assert any("news" in item.lower() for item in sections["missing_evidence"])


def test_analysis_report_summary_does_not_include_raw_candles():
    summary = summarize_tool_result(
        "analysis.report",
        {
            "metrics": {"event_count": 3, "avg_rebound_pct": 8.2},
            "tables": {
                "events": [
                    {"time": "2026-05-26T14:20:00Z", "close": 2078.35},
                    {"time": "2026-05-26T14:25:00Z", "close": 2091.4},
                ]
            },
            "observations": ["MACD bullish divergence appeared 3 times."],
            "conclusion": "Sample is small but rebounds were positive.",
            "raw_candles": [{"time": "should-not-leak", "close": 1}],
        },
    )

    assert summary["metrics"]["event_count"] == 3
    assert summary["table_names"] == ["events"]
    assert summary["table_rows"]["events"] == 2
    assert summary["observations"] == ["MACD bullish divergence appeared 3 times."]
    assert summary["conclusion"] == "Sample is small but rebounds were positive."
    assert "raw_candles" not in summary
    assert "tables" not in summary


def test_extract_analysis_report_from_stdout_prefers_last_json_object():
    stdout = "\n".join(
        [
            "debug line",
            '{"metrics": {"event_count": 3}, "tables": {"events": [{"time": "2026-05-26T14:20:00Z"}]}, "observations": ["ok"], "conclusion": "done"}',
        ]
    )

    report = extract_analysis_report_from_stdout(stdout)

    assert report["metrics"] == {"event_count": 3}
    assert report["tables"]["events"] == [{"time": "2026-05-26T14:20:00Z"}]
    assert report["observations"] == ["ok"]
    assert report["conclusion"] == "done"


def test_analysis_status_fails_when_only_observations_are_logged():
    result = {
        "status": "COMPLETED",
        "stdout": '{"metrics": {}, "tables": {}, "observations": ["caught exception"], "conclusion": null}',
        "stderr": "",
    }
    report = extract_analysis_report_from_stdout(result["stdout"])
    result["analysis_report"] = report

    classified = classify_analysis_status(result)

    assert classified["execution_status"] == "COMPLETED"
    assert classified["analysis_status"] == "FAILED"
    assert "no metrics, tables, or conclusion" in classified["analysis_error"]


def test_analysis_status_fails_when_report_has_only_tool_call_observations():
    result = {
        "status": "COMPLETED",
        "tool_calls": [
            {
                "tool_name": "market.analyze_trend",
                "summary": {"change_pct": -2.1, "count": 42},
            }
        ],
        "analysis_report": {
            "metrics": {},
            "tables": {},
            "observations": ["trend result logged"],
            "conclusion": None,
        },
    }

    classified = classify_analysis_status(result)

    assert classified["analysis_status"] == "FAILED"
    assert "no metrics, tables, or conclusion" in classified["analysis_error"]


def test_analysis_status_passes_with_core_metrics():
    result = {
        "status": "COMPLETED",
        "analysis_report": {
            "metrics": {"change_pct": 1.2},
            "tables": {},
            "observations": [],
            "conclusion": None,
        },
    }

    classified = classify_analysis_status(result)

    assert classified["analysis_status"] == "PASSED"


def test_agent_sdk_auto_prints_report_on_exit(tmp_path):
    import subprocess
    import sys

    write_agent_sdk_files(tmp_path, "http://engine:7800", "run-1", "secret-token")
    (tmp_path / AGENT_RUN_FILENAME).write_text(
        "from quantagent.agent import report\n"
        "report.log('calculated stats')\n"
        "report.metric('max_change_pct', 1.23)\n",
        encoding="utf-8",
    )

    completed = subprocess.run(
        [sys.executable, AGENT_RUN_FILENAME],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert completed.returncode == 0
    report = extract_analysis_report_from_stdout(completed.stdout)
    assert report["metrics"]["max_change_pct"] == 1.23
    assert report["observations"] == ["calculated stats"]


def test_market_tool_summary_includes_utc_and_shanghai_times():
    summary = summarize_tool_result(
        "market.get_candles",
        {
            "symbol": "BTC_USDT",
            "timeframe": "5m",
            "count": 2,
            "start": "2026-05-26T14:15:00Z",
            "end": "2026-05-26T14:20:00Z",
            "candles": [{"time": "2026-05-26T14:20:00Z", "close": 76022.5}],
        },
    )

    assert summary["end_utc"] == "2026-05-26T14:20:00Z"
    assert summary["end_local"] == "2026-05-26 22:20:00 Asia/Shanghai"
    assert summary["timezone"] == "Asia/Shanghai"


def test_market_tool_summary_uses_configured_display_timezone(monkeypatch):
    monkeypatch.setenv("QUANTAGENT_DISPLAY_TIMEZONE", "UTC")

    summary = summarize_tool_result(
        "market.get_candles",
        {
            "symbol": "BTC_USDT",
            "timeframe": "5m",
            "count": 2,
            "start": "2026-05-26T14:15:00Z",
            "end": "2026-05-26T14:20:00Z",
            "candles": [{"time": "2026-05-26T14:20:00Z", "close": 76022.5}],
        },
    )

    assert summary["end_local"] == "2026-05-26 14:20:00 UTC"
    assert summary["timezone"] == "UTC"


def test_agent_sdk_package_names_use_quantagent_agent_namespace():
    assert AGENT_SDK_PACKAGE_DIR == ("quantagent", "agent")
    assert AGENT_LEGACY_SDK_FILENAME == "quantagent_agent.py"


def test_agent_audit_models_are_registered():
    assert AgentRun._meta.db_table == "agent_runs"
    assert AgentToolCall._meta.db_table == "agent_tool_calls"


def test_agent_code_payload_rejects_subprocess_executor():
    try:
        AgentCodeRunPayload(code="print('hello')", executor="subprocess")
    except ValidationError as exc:
        assert "executor" in str(exc)
    else:
        raise AssertionError("run-code should not accept host subprocess execution")


def test_agent_code_admin_token_required_when_configured(monkeypatch):
    monkeypatch.setenv("QUANTAGENT_AGENT_CODE_ADMIN_TOKEN", "secret-token")

    try:
        require_agent_code_admin("")
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 401
    else:
        raise AssertionError("missing admin token should be rejected")

    assert require_agent_code_admin("secret-token") is True
