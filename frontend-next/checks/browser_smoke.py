"""Smoke-test the production preview with local HTTP fixtures, not a trading backend."""

import json
import os
import re
import socket
import subprocess
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PAPER = {
    "id": "paper-1", "name": "EMA 研究员", "description": "BTC · EMA 趋势研究",
    "mode": "SIMULATION", "status": "RUNNING", "allowed_symbols": ["BTC_USDT"],
    "resolved_market_config": {"provider": "mock", "timeframe": "1h"},
    "runtime_config": {"openclaw_enabled": True},
    "active_strategy": {"id": "strategy-1", "name": "EMA 趋势跟踪", "status": "ACTIVE", "source": "python"},
}
LIVE = {**PAPER, "id": "live-2", "name": "实盘观察员", "mode": "LIVE", "status": "STOPPED", "active_strategy": None, "resolved_market_config": {"provider": "ccxt", "timeframe": "1h"}}
EVENTS = [{"id": "event-1", "event_type": "strategy_market_triggered", "payload": {"symbol": "BTC_USDT"}, "created_at": "2026-12-01T03:45:00+00:00"}]
ROLE_OPTIONS = {role: {"model_group_id": "models-1", "scene_id": "scene-a", "instructions": ""}
                for role in ("researcher", "reviewer", "judge")}
GROUP = {"id": "group-1", "name": "模拟小组 A", "bot_ids": ["paper-1"], "roles": ROLE_OPTIONS, "manifest": {}}
RUN = {"id": "run-1", "bot_id": "paper-1", "status": "CLOSED", "reason": "", "source": {"symbol": "BTC_USDT", "provider": "mock"},
       "bar_time": "2026-12-01T03:45:00+00:00", "trade_id": "trade-1", "recap_status": "COMPLETE"}
RUN_DETAIL = {**RUN, "stages": {"researcher": {"status": "OK", "provider": "example", "model": "research", "elapsed_ms": 10,
              "output": {"hypothesis": "结构化研究理由"}}}, "settlement": {"net_pnl": "-20"}, "evidence": {}, "news": [], "market": [],
              "lessons_used": {}, "recap": {"facts": {"net_pnl": "-20"}, "hypotheses": ["待验证"], "actions": {"reviewer": "检查行情"}},
              "action_runs": [], "lessons": [{"id": "lesson-1", "status": "WAITING_WINDOW", "hypothesis": "验证过滤条件", "metrics": {}}]}
RESEARCH_PATH = "/api/agent-groups/group-1/research"
RESEARCH = {"id": "research-1", "status": "COMPLETED", "as_of": "2026-12-01T03:45:00Z", "verdict": "SUBMIT",
            "source": {"symbol": "ETH_USDT", "timeframe": "1h", "data_source_name": "趋势场景"}}
RESEARCH_DETAIL = {**RESEARCH, "reason": "", "objective": "检查趋势", "market": [], "news": [],
                   "result": {"reason": "复核通过", "proposal": {"action": "SELL", "rationale": "趋势走弱",
                              "valid_until": "2026-12-01T04:45:00Z", "symbol": "ETH_USDT"}},
                   "evidence": {"mode": "historical", "cutoff_at": "2026-12-01T03:45:00Z", "manifest_hash": "fixture-manifest-sha256",
                                "entries": [{"key": "macro:cpi:1", "kind": "macro", "scope": {"symbol": "ETH_USDT"}, "source": "BLS",
                                             "observed_at": "2026-12-01T04:10:00Z", "data_time": "2026-11-01",
                                             "data_window": {"start": "2026-11-01", "end": "2026-11-30"},
                                             "is_after_cutoff": True, "summary": "已归档美国 CPI 公布值"}]},
                   "runtime": "model_api", "stages": {"researcher": {"status": "OK", "provider": "fixture", "model": "fixture",
                       "output": {"hypothesis": "趋势转弱", "evidence": ["market"]}}}}

BETA_ACCOUNT = {"id": "paper-1", "name": "模拟研究账户", "kind": "paper"}
ACCOUNT_SNAPSHOT = {**BETA_ACCOUNT, "observed_at": "2026-12-01T03:45:00Z", **{
    key: {"status": "available", "source": "ledger", "updated_at": "2026-12-01T03:40:00Z", "data": value}
    for key, value in {"balances": {"USDT": {"available": "1000", "total": "1000"}}, "positions": [],
                       "open_orders": [], "recent_trades": [], "risk": {"max_position_pct": 0.1},
                       "runtime": {"status": "RUNNING"}}.items()}}
BETA_SIGNAL = {"id": "signal-1", "group_id": "group-1", "task_id": "research-1", "origin": "research",
               "symbol": "ETH_USDT", "direction": "LONG", "intent": "OPEN", "status": "BLOCKED", "reason": "基于冻结行情",
               "block_reason": "EXECUTION_DISABLED", "account_id": "paper-1", "account_kind": "paper",
               "created_at": "2026-12-01T03:45:00Z", "updated_at": "2026-12-01T03:45:00Z",
               "valid_until": "2026-12-01T04:45:00Z", "evidence_refs": ["market:example"]}
BETA_FACTORS = {"id": "factor-1", "name": "EMA 距离", "description": "价格偏离", "versions": [{"version": "1.0.0",
    "language": "dsl", "status": "PUBLISHED", "source_hash": "fixture-factor-hash", "inputs": ["close"], "outputs": {"deviation": "number"},
    "parameters": {"period": {"type": "integer", "default": 20}}, "dependencies": {}, "validation_errors": []}]}
BETA_CALENDAR = {"cutoff_at": "2026-12-01T04:45:00Z", "status": "partial", "truncated": False, "sources": {"bls_cpi": "ok"},
    "events": [{"event_id": "evt-1", "title": "美国 CPI", "type": "CPI", "event_day": "2026-12-01", "conflicts": [], "sources": [{
        "older_versions_omitted": False, "versions": [{"source": "bls_cpi", "observed_at": "2026-12-01T03:45:00Z", "revision": "fixture-revision-a",
          "values": {"actual": 0.1}}, {"source": "bls_cpi", "observed_at": "2026-12-01T04:45:00Z", "revision": "fixture-revision-b",
          "values": {"actual": 0.3, "previous": 0.2}, "missing_reasons": {"forecast": "not_provided"}}]}]}]}

ENGINE_LOGS = [
    {"time": "2026-12-01T03:45:00+00:00", "level": "WARNING", "module": "history-only", "msg": "retained warning"},
    *[{"time": "2026-12-01T03:46:00+00:00", "level": "INFO", "module": "engine", "msg": "engine ready"} for _ in range(100)],
]

STRATEGY_PATH = "/api/strategies/strategy-1"
BACKTESTS_PATH = f"{STRATEGY_PATH}/backtests"
STRATEGY = {"name": "EMA 趋势跟踪", "bot": {"id": "paper-1"}, "is_active": True, "current_version_id": "v1", "versions": [
    {"id": "v2", "version": "2", "validation_errors": ["bad syntax"]},
    {"id": "v1", "version": "1", "validation_errors": []},
]}
BACKTEST = {"id": "test-1", "strategy_version_id": "v1", "status": "PASSED", "reason": None,
            "trade_count": 1, "total_return": 0.05, "max_drawdown": -0.0134, "metrics": {"net_return": 0.0245},
            "dataset": {"provider": "mock", "data_source_name": "趋势场景", "symbol": "BTC_USDT", "timeframe": "1h"},
            "created_at": "2026-12-01T03:45:00+00:00"}

RESPONSES = {
    STRATEGY_PATH: STRATEGY,
    "/api/data-sources": [
        {"id": "ccxt-1", "name": "公开行情", "provider": "ccxt", "enabled": True, "is_default": True, "exchange": "gate"},
        {"id": "mock-1", "name": "趋势场景", "provider": "mock", "enabled": True, "mock_scenario": "clean_macd_long", "config": {"symbol": "ETH_USDT"}},
        {"id": "mock-2", "name": "已禁用场景", "provider": "mock", "enabled": False},
    ],
    "/api/data-sources/options": {"exchanges": ["gate", "okx"], "mock_scenarios": [{"id": "clean_macd_long", "label": "Clean MACD Long"}]},
    f"{BACKTESTS_PATH}/test-1/chart": {"signals": [
        {"trade_id": "trade-1", "phase": "ENTRY", "direction": "LONG", "time": "2026-12-01T01:45:00Z", "price": 100},
        {"trade_id": "trade-1", "phase": "EXIT", "direction": "LONG", "time": "2026-12-01T02:45:00Z", "price": 103, "pnl_percent": 2.45},
    ]},
    "/api/agent-groups": [GROUP],
    "/api/agent-groups/group-1/runs": [RUN],
    "/api/agent-groups/group-1/runs/run-1": RUN_DETAIL,
    "/api/models/groups": [{"id": "models-1", "name": "用户模型组", "bindings": [{"scene_id": "scene-a", "scene_name": "research",
                            "provider_name": "example", "model_name": "research"}]}],
    "/api/bots/": [PAPER, LIVE],
    "/api/sys/runtime": {"emergency_stop": True},
    "/api/sys/logs": ENGINE_LOGS,
    "/api/bots/paper-1": PAPER,
    "/api/bots/paper-1/events": EVENTS,
    "/api/bots/paper-1/runtime-logs": {"sandbox": {"container_name": "qa-bot-paper-1", "status": "running", "logs": ["sandbox ready"]}},
    "/api/bots/paper-1/openclaw-transcripts": {"openclaw": {"transcripts": [{"file": "sessions/test.jsonl", "records": [{"role": "assistant", "text": "策略信号：HOLD"}]}]}},
}


def expect_activity_at_bottom_right(page, capsule, bottom=16):
    expect(capsule).to_be_in_viewport()
    box = capsule.bounding_box()
    assert abs(page.evaluate("innerWidth") - box["x"] - box["width"] - 16) < 1
    assert abs(page.evaluate("innerHeight") - box["y"] - box["height"] - bottom) < 1


def exercise(url):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        calls, errors, unexpected = [], [], []
        fail_list_once = False
        empty_groups = False
        session_calls = 0
        saved_groups = []
        edited_groups = []
        selected_group = GROUP.copy()
        worker_available = False
        meeting_requests = []
        meeting_summary = None
        conversation_rows = []
        conversation_previews = {}
        chat_states = {}
        chat_requests = []
        command_requests = []
        active_items = []
        direct_messages = []
        backtest_requests = []
        research_requests = []
        source_requests = []
        source_rows = [item.copy() for item in RESPONSES["/api/data-sources"]]
        fail_markets_once = True
        architecture_path = "/api/agent-architectures"
        custom_path = f"{architecture_path}/cn.example.market-research/0.1.0"
        architecture_rows = []
        architecture_source = ""
        display_zone = "Asia/Shanghai"
        builtin_architectures = [
            {"id": "dsh", "name": "DeepSeek Harness (DSH)", "version": "0.2.2-rc.5", "runtime": "container", "status": "adapter_verified"},
            {"id": "claude-code", "name": "Claude Code", "version": None, "runtime": "cli_agent", "status": "not_integrated"},
            {"id": "openclaw", "name": "OpenClaw", "version": None, "runtime": None, "status": "legacy_only"},
        ]

        execution_settings = {"mode": "observe", "account_id": "paper-1"}
        execution_writes = []
        strategy_writes = []
        draft_version = {"id": "draft-v1", "version": "1", "validation_status": "PASSED", "strategy_json": {}}
        candidate_version = {**draft_version, "id": "v1", "strategy_json": {"promotion": {"group_id": "group-1", "account_id": "paper-1"}}}

        def fixture(route):
            nonlocal fail_list_once, session_calls, fail_markets_once, architecture_source, display_zone
            request = route.request
            path = request.url[len(url):].partition("?")[0]
            if not request.url.startswith(f"{url}/"):
                # The optional self-hosted fonts are absent in a fresh checkout.
                if request.resource_type != "font" or urlsplit(request.url).hostname != "cdn.fontshare.com":
                    unexpected.append(request.url)
                return route.abort()
            if not path.startswith("/api/"):
                return route.continue_()
            if path == "/api/auth/session":
                session_calls += 1
                return route.fulfill(json={"enabled": True, "authenticated": True})
            calls.append(path)
            if path == "/api/agent-groups/group-1/execution":
                if request.method == "PUT":
                    execution_writes.append(request.post_data_json)
                    execution_settings.update(request.post_data_json)
                return route.fulfill(json={**execution_settings, "group_id": "group-1", "account": ACCOUNT_SNAPSHOT, "recent_signals": [BETA_SIGNAL]})
            if path == "/api/strategies/group-drafts":
                return route.fulfill(json={"status": "success", "data": [{"id": "draft-1", "name": "窗口策略", "latest_version": draft_version}]})
            if path == "/api/strategies/":
                return route.fulfill(json={"status": "success", "data": []})
            if path == "/api/strategies/group-drafts/draft-1/versions/draft-v1/promote":
                assert request.method == "POST"
                strategy_writes.append(request.post_data_json)
                return route.fulfill(json={"status": "success", "data": {"id": "promoted-1"}})
            if path == "/api/strategies/promoted-1":
                return route.fulfill(json={"status": "success", "data": {**STRATEGY, "name": "窗口策略",
                    "latest_version": candidate_version, "is_active": len(strategy_writes) == 2}})
            if path == "/api/strategies/promoted-1/backtests":
                return route.fulfill(json={"status": "success", "data": [BACKTEST]})
            if path == "/api/strategies/promoted-1/versions/v1/activate":
                assert request.method == "POST"
                strategy_writes.append(request.post_data_json)
                return route.fulfill(json={"status": "success", "data": {"id": "promoted-1"}})
            beta = {
                "/api/accounts": {"items": [BETA_ACCOUNT, {"id": "live-2", "name": "实盘账户", "kind": "live"}]},
                "/api/accounts/paper-1": ACCOUNT_SNAPSHOT,
                "/api/signals": {"items": [BETA_SIGNAL]},
                "/api/signals/signal-1": {**BETA_SIGNAL, "events": [{"id": 1, "kind": "risk_decision", "payload": {"reason": "EXECUTION_DISABLED"},
                    "created_at": "2026-12-01T03:45:00Z", "delivered_at": "2026-12-01T03:45:00Z"}]},
                "/api/factors": {"items": [BETA_FACTORS]}, "/api/factors/factor-1": BETA_FACTORS,
                "/api/factors/factor-1/computations": {"items": [{"id": "calc-1", "version": "1.0.0", "status": "COMPLETED", "created_at": "2026-12-01T03:45:00Z"}]},
                "/api/factors/computations/calc-1": {"id": "calc-1", "version": "1.0.0", "status": "COMPLETED", "created_at": "2026-12-01T03:45:00Z",
                    "output": [{"time": "2026-12-01T03:00:00Z", "values": {"deviation": 2}}]},
                "/api/macro/sources": {"sources": {"bls_cpi": {"publisher": "BLS CPI", "coverage": "CPI-U", "kind": "original_release", "enabled": True}}, "modes": ["research", "as_of"]},
                "/api/macro/query": BETA_CALENDAR,
            }
            if path in beta:
                if path == "/api/macro/query":
                    assert request.method == "POST" and request.post_data_json["mode"] == "research"
                return route.fulfill(json=beta[path])
            if path == "/api/sys/activities":
                return route.fulfill(json={"status": "success", "data": {"items": active_items}})
            if path == "/api/sys/version":
                return route.fulfill(json={"status": "success", "data": {"version": "0.0.2-beta.1"}})
            if path == "/api/models/providers":
                return route.fulfill(json={"status": "success", "data": []})
            if path == "/api/sys/config/agent-runtime":
                return route.fulfill(json={"status": "success", "data": agent_runtime_fixture()})
            if path == "/api/sys/config/display":
                if request.method == "PUT":
                    display_zone = request.post_data_json["display_timezone"]
                return route.fulfill(json={"status": "success", "data": {
                    "display_timezone": display_zone, "timezone_options": ["Asia/Shanghai", "UTC", "America/New_York"],
                }})
            if path == architecture_path:
                if request.method == "GET":
                    return route.fulfill(json={"status": "success", "data": {"builtins": builtin_architectures, "custom": architecture_rows}})
                assert request.method == "POST"
                source = request.post_data
                if source == "schema_version: 9":
                    return route.fulfill(status=422, json={"detail": "schema_version 无效"})
                example = (ROOT / "src/agent-architectures/example.yaml").read_text(encoding="utf-8")
                assert source.splitlines() == example.splitlines()
                architecture_source = source
                record = {"id": "cn.example.market-research", "name": "我的行情研究架构", "version": "0.1.0", "runtime": "container", "status": "registered"}
                architecture_rows.append(record)
                return route.fulfill(status=201, json={"status": "success", "data": record})
            if path == custom_path:
                if request.method == "GET":
                    return route.fulfill(json={"status": "success", "data": {"manifest": architecture_source}})
                assert request.method == "DELETE"
                architecture_rows.clear()
                return route.fulfill(json={"status": "success", "data": None})
            if path == "/api/data-sources" and request.method == "POST":
                source_requests.append(request.post_data_json)
                record = {"id": "mock-custom", "is_default": False, **request.post_data_json}
                source_rows.append(record)
                return route.fulfill(json={"status": "success", "data": record})
            if path == "/api/data-sources" and request.method == "GET":
                return route.fulfill(json={"status": "success", "data": source_rows})
            if path == "/api/data-sources/mock-custom" and request.method == "PUT":
                source_requests.append(request.post_data_json)
                source_rows[-1].update(request.post_data_json)
                return route.fulfill(json={"status": "success", "data": source_rows[-1]})
            if path in ("/api/data-sources/ccxt-1/markets", "/api/data-sources/mock-1/markets"):
                if "ccxt-1" in path:
                    if fail_markets_once:
                        fail_markets_once = False
                        return route.fulfill(status=503, json={"detail": "公开行情目录暂不可用"})
                    query = parse_qs(urlsplit(request.url).query).get("q", [""])[0]
                    data = {"symbols": ["SOL/USDT"] if query == "SOL" else ["BTC/USDT", "ETH/USDT"], "timeframes": ["1m", "1h", "12h"], "more": not query}
                else:
                    data = {"symbols": ["ETH/USDT"], "timeframes": ["5m", "1h", "8h"], "more": False}
                return route.fulfill(json={"status": "success", "data": data})
            if request.method == "GET" and path == "/api/agent-groups/architecture-options":
                return route.fulfill(json={"status": "success", "data": [{"id": "dsh", "name": "DeepSeek Harness (DSH)", "status": "available" if worker_available else "pending_worker"}]})
            if request.method == "POST" and path == "/api/agent-groups/group-1/roles/researcher/commands":
                command_requests.append(request.post_data_json)
                command = request.post_data_json["command"]
                if command == "reset":
                    return route.fulfill(status=409, json={"detail": "CHAT_CONTEXT_BUSY"})
                if command == "context":
                    return route.fulfill(json={"status": "success", "data": {"command": command, "data": {
                        "summary": None, "recent": [{"speaker": "agent", "text": "之前核对了数据来源。"}],
                        "reset": False, "messages": 1, "message_limit": 12, "estimated_tokens": 56,
                        "token_limit": 3000, "metrics": None,
                    }}})
                assert command == "status"
                return route.fulfill(json={"status": "success", "data": {"command": command, "data": {
                    "status": "ANALYZING", "stage": "RUNNING", "last": "tool_call", "tool": "qa_market",
                }}})
            if request.method == "POST" and path == "/api/agent-groups/group-1/roles/judge/messages":
                direct_messages.append(request.post_data_json)
                return route.fulfill(status=202, json={"status": "success", "data": {"id": "direct-1"}})
            if request.method == "GET" and path == "/api/agent-groups/group-1/workspace":
                return route.fulfill(json={"status": "success", "data": {"items": [{"id": 1, "document_id": "note-1",
                    "work_id": "test-meeting", "revision": 1, "kind": "note", "title": "跨角色共享笔记", "author": "researcher",
                    "created_at": "2026-12-05T00:00:04Z", "provenance": {}}]}})
            if request.method == "GET" and "/api/agent-groups/group-1/timeline/" in path and path.endswith("/live"):
                return route.fulfill(status=204)
            if request.method == "GET" and "/api/agent-groups/group-1/timeline/" in path:
                role = path.rsplit("/", 1)[1]
                params = parse_qs(urlsplit(request.url).query)
                work = params.get("work", [None])[0]
                before = int(params.get("before", [2**63])[0])
                rows = [{**event, "work_id": event.get("work_id", "test-meeting")} for event in conversation_rows
                        if event["role"] == role and int(event["id"]) < before]
                if role == "judge" and direct_messages and before > 1000:
                    rows.append({"id": "1000", "role": "judge", "work_id": "direct-1", "kind": "user_message",
                                 "at": "2026-12-05T00:00:04Z", "data": {**direct_messages[-1], "status": "accepted"}})
                if work:
                    rows = [event for event in rows if event["work_id"] == work]
                rows.sort(key=lambda event: int(event["id"]))
                cursor = rows[-80]["id"] if len(rows) > 80 else None
                metadata = {"test-meeting": {"kind": "meeting", "status": "COMPLETED", "as_of": "2026-12-05T00:00:00Z"},
                            "direct-1": {"kind": "chat", "status": "QUEUED", "as_of": "2026-12-05T00:00:04Z"},
                            "review-1": {"kind": "review", "status": "ANALYZING", "as_of": "2026-12-05T00:01:00Z"}}
                state = chat_states.get(role)
                live = {"work_id": "test-meeting", "state": state} if state and work in {None, "test-meeting"} else None
                return route.fulfill(json={"status": "success", "data": {"events": rows[-80:], "live": live,
                    "older_before": cursor, "works": metadata,
                    **({"preview": conversation_previews[role]} if role in conversation_previews and not params.get("before") else {})}})
            if request.method == "GET" and path == "/api/agent-groups/group-1/conversation":
                params = parse_qs(urlsplit(request.url).query)
                if params.get("work") == ["direct-1"]:
                    return route.fulfill(json={"status": "success", "data": {"meeting_id": "direct-1", "truncated": False,
                        "meeting": {"kind": "chat", "status": "QUEUED", "reason": "", "result": {}, "as_of": "2026-12-05T00:00:04Z"},
                        "events": [{"id": "direct-1", "role": "judge", "kind": "user_message", "at": "2026-12-05T00:00:04Z",
                                    "data": {**direct_messages[-1], "status": "accepted"}}]}})
                if "role" in params:
                    return route.fulfill(json={"status": "success", "data": {"meeting_id": None, "events": [], "truncated": False}})
                return route.fulfill(json={"status": "success", "data": {"meeting_id": "test-meeting" if conversation_rows else None,
                    "events": conversation_rows, "truncated": False, "chat_states": chat_states,
                    **({"meeting": meeting_summary} if meeting_summary else {})}})
            if request.method == "POST" and path == "/api/agent-groups/group-1/conversation/test-meeting/researcher/messages":
                chat_requests.append(request.post_data_json)
                conversation_rows.append({"id": "4", "role": "researcher", "at": "2026-12-05T00:00:03Z", "kind": "user_message",
                                          "data": {"text": chat_requests[-1]["text"], "status": "answered"}})
                conversation_rows.append({"id": "5", "role": "researcher", "at": "2026-12-05T00:00:04Z", "kind": "message",
                                          "data": {"text": "观察前一根收盘 K 线。"}})
                return route.fulfill(status=202, json={"status": "success", "data": {"id": "4"}})
            if request.method == "PUT" and path == "/api/agent-groups/group-1/meeting-settings":
                config = request.post_data_json if request.post_data != "null" else None
                meeting_requests.append(config)
                selected_group["meeting_config"] = {**(config or selected_group.get("meeting_config", {})),
                    "enabled": bool(config and config["enabled"])}
                return route.fulfill(json={"status": "success", "data": selected_group})
            if request.method == "PUT" and path == "/api/agent-groups/group-1":
                edited_groups.append(request.post_data_json)
                selected_group.update(request.post_data_json)
                return route.fulfill(json={"status": "success", "data": selected_group})
            if request.method == "POST" and path == "/api/agent-groups":
                saved_groups.append(request.post_data_json)
                return route.fulfill(json={"status": "success", "data": GROUP})
            if request.method == "POST" and path == "/api/agent-groups/group-1/runs/run-1/recap/actions/reviewer":
                assert "x-quantagent-admin-token" not in request.headers
                return route.fulfill(json={"status": "success", "data": {"status": "QUEUED"}})
            if path == RESEARCH_PATH:
                if parse_qs(urlsplit(request.url).query).get("runtime") == ["dsh"]:
                    return route.fulfill(json={"status": "success", "data": [{**RESEARCH, "as_of": "2026-12-06T13:00:00Z"}] if meeting_summary else []})
                if request.method == "POST":
                    research_requests.append(request.post_data_json)
                    return route.fulfill(status=202, json={"status": "success", "data": {**RESEARCH, "status": "QUEUED"}})
                return route.fulfill(json={"status": "success", "data": [RESEARCH] if research_requests else []})
            if request.method == "GET" and path == f"{RESEARCH_PATH}/research-1":
                count = calls.count(path)
                if count >= 3:
                    data = RESEARCH_DETAIL
                else:
                    data = {**RESEARCH, "status": "QUEUED" if count == 1 else "ANALYZING", "runtime": "model_api",
                            "verdict": None, "stages": {}, "result": {}, "market": [], "news": []}
                    if count == 2:
                        data["stages"] = {"researcher": {"status": "RUNNING", "provider": "fixture", "model": "fixture"}}
                return route.fulfill(json={"status": "success", "data": data})
            if request.method == "GET" and path == BACKTESTS_PATH:
                assert parse_qs(urlsplit(request.url).query) == {"limit": ["10"]}
                return route.fulfill(json={"status": "success", "data": [BACKTEST] if len(backtest_requests) > 1 else []})
            if request.method == "POST" and path == BACKTESTS_PATH:
                backtest_requests.append(request.post_data_json)
                if len(backtest_requests) == 1:
                    return route.fulfill(status=503, json={"detail": "策略沙盒暂不可用"})
                return route.fulfill(json={"status": "success", "data": BACKTEST})
            if request.method != "GET" or path not in RESPONSES:
                unexpected.append(f"{request.method} {path}")
                return route.fulfill(status=404, json={"detail": "not found"})
            if path == "/api/agent-groups":
                if fail_list_once:
                    fail_list_once = False
                    return route.fulfill(status=503, json={"detail": "引擎暂时不可用"})
                return route.fulfill(json={"status": "success", "data": [] if empty_groups else [selected_group]})
            return route.fulfill(json={"status": "success", "data": RESPONSES[path]})

        page = browser.new_page(viewport={"width": 1380, "height": 900}, reduced_motion="reduce")
        page.route("**/*", fixture)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(url)
        expect(page.get_by_role("heading", name="交易工作台")).to_be_visible()
        expect(page.get_by_role("link", name="旧控制台")).to_have_attribute("href", "/legacy/")
        expect(page.get_by_text("已开启", exact=True)).to_be_visible()
        initial_sessions = session_calls
        assert initial_sessions == 1
        page.evaluate("window.qaSameDocument = true")
        nav = page.get_by_role("navigation", name="QuantAgent导航")
        expect(nav.get_by_role("link", name="交易员", exact=True)).to_have_count(0)
        nav.get_by_role("link", name="交易小组").click()
        expect(page).to_have_url(f"{url}/groups")
        page.get_by_role("navigation", name="当前位置").get_by_role("link", name="QuantAgent").click()
        expect(page.get_by_role("heading", name="交易工作台")).to_be_visible()
        assert page.evaluate("window.qaSameDocument === true"), "Workspace navigation reloaded the document"
        assert session_calls == initial_sessions, "Workspace navigation rechecked the session"
        expect(page.get_by_text("正在检查登录状态", exact=False)).to_have_count(0)
        nav.get_by_role("link", name="Agent 架构").click()
        expect(page).to_have_url(f"{url}/agent-architectures")
        expect(page.get_by_role("heading", name="Agent 架构", exact=True, level=2)).to_be_visible()
        expect(page.get_by_text("沙盒适配已验证", exact=True)).to_be_visible()
        expect(page.get_by_text("仅旧版接入", exact=True)).to_be_visible()
        expect(page.get_by_text("尚未登记自定义架构。")).to_be_visible()
        page.get_by_role("button", name="登记架构").click()
        form = page.get_by_role("dialog", name="登记自定义架构")
        expect(form.get_by_label("agent.yaml")).to_have_css("font-family", re.compile(r'^"?Maple Mono'))
        form.get_by_label("agent.yaml").fill("schema_version: 9")
        form.get_by_role("button", name="校验并登记").click()
        expect(form.get_by_role("alert")).to_have_text("schema_version 无效")
        form.get_by_label("agent.yaml").fill("")
        form.get_by_role("button", name="填入示例").click()
        form.get_by_role("button", name="校验并登记").click()
        page.get_by_role("button", name="查看声明：我的行情研究架构 0.1.0").click()
        detail = page.get_by_role("dialog", name="我的行情研究架构 · v0.1.0")
        expect(detail.get_by_label("agent.yaml")).to_have_value(architecture_source.replace("\r\n", "\n").replace("\r", "\n"))
        expect(detail.get_by_label("agent.yaml")).not_to_be_editable()
        detail.get_by_role("button", name="移除登记").click()
        detail.get_by_role("button", name="确认移除").click()
        expect(page.get_by_text("尚未登记自定义架构。")).to_be_visible()
        page.get_by_role("navigation", name="当前位置").get_by_role("link", name="QuantAgent").click()
        assert page.evaluate("window.qaSameDocument === true") and session_calls == initial_sessions
        fail_list_once = True
        page.get_by_role("link", name="查看交易小组").click()
        expect(page).to_have_url(f"{url}/groups")
        expect(page.get_by_role("alert")).to_contain_text("引擎暂时不可用")
        page.get_by_role("button", name="重试").click()
        expect(page.get_by_role("alert")).to_have_count(0)
        expect(page.get_by_role("link", name="进入 模拟小组 A")).to_be_visible()
        group_list = page.get_by_role("region", name="小组列表")
        expect(group_list.get_by_text("未设置", exact=True)).to_be_visible()
        expect(group_list.get_by_text("3 名", exact=True)).to_be_visible()
        expect(group_list.get_by_text("个运行配置")).to_have_count(0)
        if folder := os.getenv("QA_SCREEN_DIR"):
            Path(folder).mkdir(parents=True, exist_ok=True)
            page.screenshot(path=Path(folder) / "quantagent-napcat-list.png")
        page.get_by_role("link", name="进入 模拟小组 A").click()
        left = page.get_by_role("region", name="成员对话")
        right = page.get_by_role("complementary", name="小组管理")
        expect(left.get_by_text("还没有研究记录。", exact=False)).to_be_visible()
        expect(right.get_by_role("button", name="编辑小组")).to_be_visible()
        if folder := os.getenv("QA_SCREEN_DIR"):
            page.screenshot(path=Path(folder) / "quantagent-napcat-group-room.png")
        assert left.bounding_box()["x"] < right.bounding_box()["x"] and left.bounding_box()["width"] > right.bounding_box()["width"]
        expect(page.get_by_role("button", name="发起研究")).to_have_count(0)
        expect(page.get_by_text("绑定或解绑需先停止", exact=False)).to_have_count(0)
        right.get_by_role("link", name="运行设置与历史").click()
        expect(page.get_by_role("link", name="查看 实盘观察员")).to_have_count(0)
        page.get_by_role("link", name="查看 EMA 研究员").click()
        runtime = f"{url}/groups/group-1/runtime/paper-1"
        expect(page).to_have_url(runtime)
        expect(page.get_by_text("EMA 趋势跟踪")).to_be_visible()
        assert not any(path.endswith(("/events", "/runtime-logs", "/openclaw-transcripts")) for path in calls)
        page.get_by_role("link", name="QuantAgent 事件").click()
        expect(page.get_by_text("strategy_market_triggered", exact=False)).to_be_visible()
        page.get_by_role("link", name="Sandbox 日志").click()
        expect(page.get_by_text("sandbox ready")).to_be_visible()
        page.get_by_role("link", name="OpenClaw 会话").click()
        expect(page.get_by_text("策略信号：HOLD")).to_be_visible()
        call_count = len(calls)
        with page.expect_request(lambda request: request.url.endswith("/paper-1/openclaw-transcripts"), timeout=5000):
            pass
        assert not any(path.endswith(("/events", "/runtime-logs")) for path in calls[call_count:])
        page.get_by_role("button", name="切换主题").click()
        expect(page.locator("html")).to_have_class("dark")
        page.reload()
        expect(page.locator("html")).to_have_class("dark")
        expect(page.get_by_text("策略信号：HOLD")).to_be_visible()
        if folder := os.getenv("QA_SCREEN_DIR"):
            Path(folder).mkdir(parents=True, exist_ok=True)
            page.screenshot(path=Path(folder) / "quantagent-napcat-desktop.png")
        page.goto(f"{url}/bots/paper-1?log=openclaw")
        expect(page).to_have_url(f"{runtime}?log=openclaw")
        expect(page.get_by_text("策略信号：HOLD")).to_be_visible()
        page.goto(f"{url}/bots/live-2?log=openclaw")
        expect(page).to_have_url(f"{url}/groups")
        page.goto(f"{url}/groups/group-1/runtime/live-2/strategies/strategy-1")
        expect(page).to_have_url(f"{url}/groups/group-1")
        assert STRATEGY_PATH not in calls
        right.get_by_role("link", name="运行设置与历史").click()
        page.get_by_role("link", name="查看 EMA 研究员").click()
        expect(page.get_by_role("link", name="策略与回测")).to_be_visible()
        initial_sessions = session_calls
        page.get_by_role("link", name="策略与回测").click()
        expect(page.get_by_role("heading", name=STRATEGY["name"])).to_be_visible()
        expect(page.get_by_text("暂无回测记录。")).to_be_visible()
        assert session_calls == initial_sessions, "Backtest navigation rechecked the session"
        submit = page.get_by_role("button", name="运行回测")
        assert_concentric_action(submit)
        expect(submit).to_be_disabled()
        page.get_by_role("button", name="策略版本", exact=False).click()
        page.get_by_role("option", name="版本 2 · 非当前版本").click()
        expect(page.get_by_role("alert")).to_contain_text("不能回测")
        page.get_by_role("button", name="行情数据源", exact=False).click()
        expect(page.get_by_role("option", name="已禁用场景", exact=False)).to_have_count(0)
        page.get_by_role("option", name="模拟 · 趋势场景").click()
        expect(submit).to_be_disabled()
        page.get_by_role("button", name="策略版本", exact=False).click()
        page.get_by_role("option", name="版本 1 · 当前启用").click()
        submit.click()
        expect(page.get_by_role("alert")).to_contain_text("策略沙盒暂不可用")
        assert not any(path.endswith("/chart") for path in calls)
        submit.click()
        expect(page.get_by_text("版本 1 · 当前启用 · 通过", exact=True)).to_be_visible()
        expect(page.get_by_text("2.45%", exact=True)).to_be_visible()
        expect(page.get_by_text("1.34%", exact=True)).to_be_visible()
        assert backtest_requests == [{"version_id": "v1", "data_source_id": "mock-1", "force_refresh": True}] * 2
        assert not any(path.endswith("/chart") for path in calls)
        page.get_by_role("button", name="成交明细").click()
        details = page.get_by_role("dialog", name="回测成交明细")
        expect(details.get_by_role("cell", name="2.45%", exact=True)).to_be_visible()
        details.get_by_role("button", name="关闭").click()
        expect(details).to_have_count(0)
        page.get_by_role("link", name="返回运行详情", exact=False).click()
        expect(page).to_have_url(runtime)
        expect(page.get_by_role("heading", name=PAPER["name"])).to_be_visible()
        page.get_by_role("link", name="返回小组", exact=False).click()
        expect(page).to_have_url(f"{url}/groups/group-1")
        page.goto(f"{url}/bots/paper-1/strategies/strategy-1")
        expect(page).to_have_url(f"{runtime}/strategies/strategy-1")
        expect(page.get_by_text("版本 1 · 当前启用 · 通过", exact=True)).to_be_visible()

        page.goto(f"{url}/groups")
        expect(page.get_by_role("heading", name="交易小组", exact=True, level=2)).to_be_visible()
        page.get_by_role("button", name="创建小组").click()
        dialog = page.get_by_role("dialog", name="创建小组")
        expect(dialog).to_be_visible()
        dialog.get_by_label("小组名称").fill("新模拟小组")
        expect(dialog.get_by_role("button", name="保存小组")).to_be_disabled()
        assert not saved_groups
        for label in ("研究员", "独立复核员", "终审员"):
            role = dialog.get_by_role("group", name=label, exact=True)
            expect(role.get_by_role("button", name="场景与模型", exact=False)).to_be_disabled()
            role.get_by_role("button", name="模型组", exact=False).click()
            page.get_by_role("option", name="用户模型组").click()
            role.get_by_role("button", name="场景与模型", exact=False).click()
            page.get_by_role("option", name="research · example/research").click()
        if folder := os.getenv("QA_SCREEN_DIR"):
            expect(page.get_by_role("listbox")).to_have_count(0)
            page.screenshot(path=Path(folder) / "quantagent-napcat-group-form.png")
        dialog.get_by_role("button", name="保存小组").click()
        expect(page).to_have_url(f"{url}/groups/group-1")
        expect(dialog).to_have_count(0)
        assert saved_groups == [{"name": "新模拟小组", "roles": ROLE_OPTIONS,
                                 "manifest": {"research_method": "", "evidence_order": "", "validation_steps": ""}}]
        page.get_by_role("button", name="编辑小组").click()
        edit = page.get_by_role("dialog", name="编辑小组")
        expect(edit.get_by_label("小组名称")).to_have_value(GROUP["name"])
        edit.get_by_role("button", name="小组 Agent 架构", exact=False).click()
        expect(page.get_by_role("option")).to_have_count(2)
        page.get_by_role("option", name="DeepSeek Harness (DSH) · 待接通").click()
        edit.get_by_role("button", name="保存小组").click()
        expect(edit).to_have_count(0)
        expect(right.get_by_text("DeepSeek Harness (DSH)", exact=True)).to_be_visible()
        expect(right.get_by_text("运行时未就绪", exact=True)).to_be_visible()
        assert edited_groups[-1]["architecture_id"] == "dsh"
        assert not research_requests
        page.reload()
        expect(right.get_by_text("DeepSeek Harness (DSH)", exact=True)).to_be_visible()
        right.get_by_role("link", name="运行设置与历史").click()
        expect(page).to_have_url(f"{url}/groups/group-1/settings")
        page.get_by_text("诊断 · 旧版研究", exact=True).click()
        page.get_by_role("button", name="发起研究").click()
        dialog = page.get_by_role("dialog", name="发起研究")
        expect(dialog.get_by_role("button", name="开始研究")).to_be_disabled()
        expect(dialog.get_by_role("link", name="管理行情源")).to_have_attribute("href", "/data-sources")
        objective = dialog.get_by_label("研究目标（选填）")
        expect(objective).to_have_value("")
        expect(objective).to_have_attribute("placeholder", "例如：判断是否有短线入场机会，重点看趋势、成交量和失效条件。")
        objective.fill("检查趋势")
        dialog.get_by_role("button", name="行情源", exact=False).click()
        page.get_by_role("option", name="公开行情").click()
        expect(dialog.get_by_text("公开行情目录暂不可用")).to_be_visible()
        expect(dialog.get_by_role("button", name="开始研究")).to_be_disabled()
        dialog.get_by_role("button", name="重试").click()
        dialog.get_by_label("搜索交易对").fill("SOL")
        expect(dialog.get_by_role("button", name="交易对*", exact=True)).to_be_enabled()
        dialog.get_by_role("button", name="交易对*", exact=True).click()
        page.get_by_role("option", name="SOL/USDT").click()
        dialog.get_by_role("button", name="周期", exact=False).click()
        page.get_by_role("option", name="12 小时").click()
        expect(dialog.get_by_role("button", name="开始研究")).to_be_enabled()
        dialog.get_by_role("button", name="行情源", exact=False).click()
        page.get_by_role("option", name="趋势场景").click()
        expect(dialog.get_by_text("SOL/USDT", exact=True)).to_have_count(0)
        expect(dialog.get_by_text("12 小时", exact=True)).to_have_count(0)
        expect(dialog.get_by_role("button", name="周期", exact=False)).to_be_enabled()
        dialog.get_by_role("button", name="周期", exact=False).click()
        page.get_by_role("option", name="5 分钟").click()
        dialog.get_by_role("button", name="开始研究").click()
        expect(page).to_have_url(f"{url}/groups/group-1/research/research-1")
        expect(page.get_by_text("已排队", exact=True)).to_be_visible()
        evidence = page.get_by_role("region", name="研究证据")
        expect(evidence.get_by_text("本轮暂无证据清单。")).to_be_visible()
        page.get_by_role("button", name="查看执行记录").click()
        execution = page.get_by_role("dialog", name="研究执行记录")
        expect(execution.get_by_text("本轮未启动 Bot 环境", exact=False)).to_be_visible()
        expect(execution.get_by_text("正在等待模型返回。", exact=True)).to_be_visible(timeout=5500)
        expect(execution.get_by_text("判断：趋势转弱", exact=True)).to_be_visible(timeout=6500)
        execution.get_by_role("button", name="关闭").click()
        expect(page.get_by_text("卖出 ETH_USDT", exact=True)).to_be_visible()
        expect(evidence.get_by_text("fixture-manifest-sha256")).to_be_visible()
        entry = evidence.get_by_role("list", name="证据时间线").get_by_role("listitem")
        for text in ("macro:cpi:1", "BLS", "数据时间", "观察时间", "数据窗口", "截点之后", "已归档美国 CPI 公布值"):
            expect(entry.get_by_text(text, exact=True)).to_be_visible()
        expect(entry.get_by_text("2026-11-01", exact=True)).to_be_visible()
        expect(page.get_by_text("本轮只记录提案，不会下单。", exact=True)).to_be_visible()
        assert research_requests == [{"symbol": "ETH/USDT", "timeframe": "5m", "data_source_id": "mock-1", "objective": "检查趋势"}]
        page.get_by_role("link", name="返回小组", exact=False).click()
        expect(left.get_by_text("还没有研究记录。", exact=False)).to_be_visible()
        conversation_rows.extend([
            {"id": "1", "role": "researcher", "at": "2026-12-05T00:00:00Z", "kind": "message", "data": {"text": "已检查行情。"}},
            {"id": "2", "role": "reviewer", "at": "2026-12-05T00:00:01Z", "kind": "tool_call", "data": {"name": "read"}},
            {"id": "3", "role": "reviewer", "at": "2026-12-05T00:00:02Z", "kind": "tool_result", "data": {"text": "工具证据", "failed": False}},
        ])
        expect(left.get_by_text("已检查行情。", exact=True)).to_be_visible(timeout=8000)
        expect(left.get_by_role("tabpanel")).to_have_count(1)
        expect(left.get_by_text("调用工具 · read", exact=True)).not_to_be_visible()
        tabs = left.get_by_role("tablist", name="角色会话")
        researcher = tabs.get_by_role("tab", name="研究员", exact=True)
        reviewer = tabs.get_by_role("tab", name="独立复核员", exact=True)
        selected_bg = researcher.evaluate("tab => getComputedStyle(tab).backgroundColor")
        assert selected_bg != reviewer.evaluate("tab => getComputedStyle(tab).backgroundColor")
        researcher.focus()
        researcher.press("ArrowRight")
        expect(reviewer).to_be_focused()
        expect(reviewer).to_have_attribute("aria-selected", "true")
        assert reviewer.evaluate("tab => getComputedStyle(tab).backgroundColor") == selected_bg
        assert researcher.evaluate("tab => getComputedStyle(tab).backgroundColor") != selected_bg
        expect(tabs.locator('[data-slot="cursor"]')).to_have_count(0)
        expect(left.get_by_text("已检查行情。", exact=True)).not_to_be_visible()
        expect(left.get_by_text("调用工具 · read", exact=True)).to_be_visible()
        expect(left.get_by_text("工具证据", exact=True)).not_to_be_visible()
        left.get_by_text("工具结果", exact=False).click()
        expect(left.get_by_text("工具证据", exact=True)).to_be_visible()
        right.get_by_role("link", name="运行设置与历史").click()
        page.get_by_text("诊断 · 旧版研究", exact=True).click()
        expect(page.get_by_text("已记录提案", exact=True)).to_be_visible()
        page.get_by_role("link", name="BTC_USDT", exact=False).click()
        expect(page.get_by_text("结构化研究理由", exact=False)).to_be_visible()
        expect(page.get_by_text("验证过滤条件", exact=True)).to_be_visible()
        page.get_by_role("button", name="安排独立复核员跟进").click()
        expect(page.get_by_text("已安排该角色跟进", exact=True)).to_be_visible()

        selected_group["bot_ids"] = []
        worker_available = True
        page.goto(f"{url}/groups")
        expect(group_list.get_by_text("DeepSeek Harness (DSH)", exact=True)).to_be_visible()
        expect(group_list.get_by_text("3 名", exact=True)).to_be_visible()
        expect(group_list.get_by_text("个运行配置")).to_have_count(0)
        page.goto(f"{url}/groups/group-1/settings")
        page.get_by_role("button", name="配置研究").click()
        meeting = page.get_by_role("dialog", name="配置研究")
        meeting.get_by_role("button", name="行情源", exact=False).click()
        page.get_by_role("option", name="趋势场景").click()
        expect(meeting.get_by_role("button", name="保存设置")).to_be_enabled()
        meeting.get_by_role("button", name="保存设置").click()
        expect(page.get_by_text("ETH/USDT · 1 小时 · 满足条件时唤醒研究员")).to_be_visible()
        assert meeting_requests == [{"symbol": "ETH/USDT", "timeframe": "1h", "data_source_id": "mock-1", "objective": "", "mode": "event", "enabled": True}]
        assert len(research_requests) == 1
        meeting_summary = {"status": "COMPLETED", "reason": "", "as_of": "2026-12-05T00:00:00Z",
                           "result": {"verdict": "DEFER", "reason": "INSUFFICIENT_EVIDENCE"}}
        page.get_by_role("link", name="返回小组", exact=True).click()
        summary = left.get_by_role("region", name="会议摘要")
        expect(summary.get_by_text("历史会议 · 已完成", exact=True)).to_be_visible()
        expect(summary.get_by_text("暂不提交", exact=True)).to_be_visible()
        expect(summary.get_by_text("08:00:00", exact=False)).to_be_visible()
        page.evaluate("window.qaSameDocument = true")
        nav.get_by_role("link", name="系统管理").click()
        page.get_by_role("button", name="显示时区", exact=False).click()
        page.get_by_role("option", name="纽约 · America/New_York").click()
        page.get_by_role("button", name="保存时区").click()
        expect(page.get_by_text("显示时区已更新。", exact=True)).to_be_visible()
        page.go_back()
        expect(summary.get_by_text("19:00:00", exact=False)).to_be_visible()
        assert page.evaluate("window.qaSameDocument === true")
        nav.get_by_role("link", name="系统管理").click()
        page.get_by_role("button", name="显示时区", exact=False).click()
        page.get_by_role("option", name="北京时间 · Asia/Shanghai").click()
        page.get_by_role("button", name="保存时区").click()
        expect(page.get_by_text("显示时区已更新。", exact=True)).to_be_visible()
        page.go_back()
        expect(summary.get_by_text("08:00:00", exact=False)).to_be_visible()
        right.get_by_role("link", name="运行设置与历史").click()
        expect(page.get_by_role("link", name="ETH_USDT · 2026年12月6日 21:00:00")).to_be_visible()
        page.go_back()
        expect(left.get_by_text("不足两份有效独立意见，本轮未进入终审。", exact=True)).to_be_visible()
        for role in ("研究员", "独立复核员", "终审员"):
            left.get_by_role("tab", name=role, exact=True).click()
            expect(left.get_by_role("textbox", name=f"发给{role}")).to_be_enabled()
        structured = [
            {"id": "400", "role": "researcher", "at": "2026-12-05T00:00:03Z", "kind": "message",
             "data": {"text": "本轮观察如下。\n\n```json\n" + json.dumps({"hypothesis": "研究判断样例", "invalidation": "跌破后失效",
                "methods_used": "量价观察", "evidence": ["market"], "proposal": None}, ensure_ascii=False) + "\n```"}},
            {"id": "399", "role": "researcher", "at": "2026-12-05T00:00:02Z", "kind": "model_request",
             "data": {"index": 2, "requested_max_tokens": 32768, "input_tokens": 80, "output_tokens": 42,
                      "reasoning_tokens": 32, "stop_reason": "stop", "outcome": "forwarded", "elapsed_ms": 1294}},
            {"id": "404", "role": "researcher", "at": "2026-12-05T00:00:03Z", "kind": "status",
             "data": {"status": "retrying", "reason": "DSH_INVALID_REPLY", "attempt": 2, "max_attempts": 3}},
            {"id": "401", "role": "reviewer", "at": "2026-12-05T00:00:04Z", "kind": "message",
             "data": {"text": json.dumps({"reason": "复评理由样例", "action": "HOLD", "disposition": "MAINTAIN",
                "evidence": ["market"]}, ensure_ascii=False)}},
            {"id": "403", "role": "judge", "at": "2026-12-05T00:00:04Z", "kind": "tool_result",
             "data": {"text": '<path>/workspace/evidence.json</path>\n<content>raw candle contents</content>', "failed": False}},
        ]
        conversation_rows.extend(structured)
        meeting_summary["stages"] = {"judge": {"status": "FAILED", "reason": "DSH_MODEL_RATE_LIMITED"}}
        meeting_summary["result"]["reason"] = "DSH_JUDGMENT_INCOMPLETE"
        left.get_by_role("tab", name="研究员", exact=True).click()
        expect(left.get_by_text("历史会议 · 未完成", exact=True)).to_be_visible(timeout=8000)
        overview_errors = left.get_by_role("list", name="运行错误", exact=True).first
        expect(overview_errors.get_by_text("终审员失败：", exact=True)).to_be_visible()
        expect(overview_errors.get_by_text("DSH_MODEL_RATE_LIMITED", exact=True)).to_be_visible()
        expect(left.get_by_text("主要判断", exact=True)).to_be_visible()
        expect(left.get_by_text("研究判断样例", exact=True)).to_be_visible()
        expect(left.get_by_text("本轮观察如下。", exact=True)).to_be_visible()
        left.get_by_text("模型请求 #2 · 正常结束 · 1.29 秒", exact=True).click()
        expect(left.get_by_text("推理用量：32 tokens", exact=True)).to_be_visible()
        expect(left.get_by_text("实际输出：42 tokens", exact=True)).to_be_visible()

        expect(left.get_by_text('"hypothesis"', exact=False)).to_have_count(0)
        # A newer review becomes the summary, but it must not replace the researcher's actual timeline.
        previous_summary = meeting_summary
        meeting_summary = {"status": "ANALYZING", "reason": "", "kind": "review", "as_of": "2026-12-05T00:01:00Z", "result": {}}
        expect(summary.get_by_text("正式评审 · 运行中", exact=True)).to_be_visible(timeout=8000)
        expect(left.get_by_text("研究判断样例", exact=True)).to_be_visible()
        meeting_summary = previous_summary
        expect(left.get_by_text("第 2/3 次尝试", exact=False)).to_be_visible()
        expect(left.get_by_role("region", name="研究员对话").get_by_text("行情 K 线", exact=True)).to_be_visible()
        expect(left.get_by_text("原始 JSON", exact=True)).to_have_count(0)
        expect(summary.get_by_text("时间", exact=True)).to_be_visible()
        expect(right.get_by_text("自动研究", exact=True)).to_be_visible()
        expect(right.get_by_text("ETH/USDT · 1h", exact=True)).to_be_visible()
        left.get_by_role("tab", name="独立复核员", exact=True).click()
        expect(left.get_by_text("复评 · 维持原判", exact=True)).to_be_visible()
        expect(left.get_by_text("观望", exact=True)).to_be_visible()
        left.get_by_role("tab", name="终审员", exact=True).click()
        judge_panel = left.get_by_role("region", name="终审员对话")
        expect(judge_panel.get_by_text("已读取本轮证据", exact=True)).to_be_visible()
        expect(judge_panel.get_by_text("raw candle contents", exact=False)).to_have_count(0)
        expect(left.get_by_text("DSH_MODEL_RATE_LIMITED", exact=True)).to_have_count(1)
        meeting_summary["stages"] = {"reviewer": {"status": "FAILED", "reason": "DSH_TURN_FAILED",
            "initial_complete": True, "diagnostic": {"end_kind": "error", "error_code": "STREAM_CLOSED", "turn": 2}}}
        expect(overview_errors.get_by_text("独立复核员 · 复评失败：", exact=True)).to_be_visible(timeout=8000)
        expect(overview_errors.get_by_text("运行时报告错误 · 响应流提前关闭", exact=False)).to_be_visible()
        expect(overview_errors.get_by_text("DSH_TURN_FAILED", exact=True)).to_have_count(1)
        meeting_summary["stages"] = {"reviewer": {"status": "FAILED", "reason": "DSH_PROMPT_TOO_LONG", "initial_complete": True,
            "diagnostic": {"end_kind": "preflight", "stage": "reassessment", "prompt_chars": 15132, "limit_chars": 12000}}}
        expect(overview_errors.get_by_text("揭盲复评 · QA 发送前拦截 · 15,132 / 12,000 字符", exact=False)).to_be_visible(timeout=8000)
        del conversation_rows[-len(structured):]
        del meeting_summary["stages"]
        meeting_summary["result"]["reason"] = "终审决定维持观望。"
        expect(summary.get_by_text("历史会议 · 已完成", exact=True)).to_be_visible(timeout=8000)
        expect(summary.get_by_text("暂不提交", exact=True)).to_be_visible()
        expect(left.get_by_text("终审决定维持观望。", exact=True)).to_be_visible()
        judge_reply = {"id": "402", "role": "judge", "at": "2026-12-05T00:00:05Z", "kind": "message",
                      "data": {"text": json.dumps({"verdict": "DEFER", "reason": "主动暂缓理由", "evidence": ["market"]}, ensure_ascii=False)}}
        conversation_rows.append(judge_reply)
        expect(left.get_by_text("终审 · 暂缓", exact=True)).to_be_visible(timeout=8000)
        expect(left.get_by_text("主动暂缓理由", exact=True)).to_be_visible()
        conversation_rows.remove(judge_reply)
        chat_states["researcher"] = "ready"
        left.get_by_role("tab", name="研究员", exact=True).click()
        expect(left.get_by_text("在线", exact=True)).to_be_visible(timeout=8000)
        prompt = left.get_by_role("textbox", name="发给研究员")
        expect(prompt).to_be_enabled()
        prompt.fill("/")
        menu = left.get_by_role("group", name="对话命令")
        assert_concentric_action(menu.get_by_role("button").first, panel=".nw-compact-frame", corner="top-left", radius=12, padding=8)
        expect(menu.get_by_role("button")).to_have_count(5)
        expect(menu.get_by_text("/compare", exact=True)).to_have_count(0)
        prompt.press("Escape")
        expect(menu).not_to_be_visible()
        prompt.fill("/s")
        prompt.press("Enter")
        expect(left.get_by_text("最近动作 · 调用工具 qa_market", exact=True)).to_be_visible()
        expect(prompt).to_have_value("")
        prompt.fill("/")
        prompt.press("ArrowDown")
        prompt.press("Enter")
        expect(left.get_by_role("alert").get_by_text("完成后可调整对话上下文。", exact=False)).to_be_visible()
        prompt.fill("/context")
        menu.get_by_role("button", name="/context", exact=False).click()
        left.get_by_text("查看将带入的对话", exact=True).click()
        expect(left.get_by_text("之前核对了数据来源。", exact=False)).to_be_visible()
        assert [item["command"] for item in command_requests] == ["status", "reset", "context"]
        assert all("work_id" in item for item in command_requests)
        assert chat_requests == []
        prompt.fill("你依据哪根 K 线？")
        left.get_by_role("tab", name="独立复核员").click()
        expect(left.get_by_role("textbox", name="发给独立复核员")).to_be_enabled()
        expect(left.get_by_role("textbox", name="发给研究员")).not_to_be_visible()
        left.get_by_role("tab", name="研究员", exact=True).click()
        expect(prompt).to_have_value("你依据哪根 K 线？")
        prompt.press("End")
        prompt.press("Shift+Enter")
        prompt.press_sequentially("Please explain.")
        assert chat_requests == []
        prompt.press("Enter")
        transcript = left.get_by_role("region", name="研究员对话")
        expect(transcript.get_by_text("你依据哪根 K 线？ Please explain.", exact=True)).to_be_visible()
        expect(transcript.get_by_text("观察前一根收盘 K 线。", exact=True)).to_be_visible()
        assert chat_requests == [{"text": "你依据哪根 K 线？\nPlease explain."}]
        if folder := os.getenv("QA_SCREEN_DIR"):
            page.screenshot(path=Path(folder) / "quantagent-sandbox-conversation.png", animations="disabled")
        long_history = [{"id": str(i), "role": "researcher", "at": "2026-12-05T00:00:05Z", "kind": "message",
                         "data": {"text": f"会话历史 {i}"}} for i in range(6, 121)]
        conversation_rows.extend(long_history)
        log = transcript.locator('[aria-label="研究员消息记录"]')
        expect(log.get_by_text("会话历史 120", exact=True)).to_be_in_viewport()
        expect(left.get_by_role("button", name="发送", exact=True)).to_be_in_viewport()
        log.evaluate("""async element => {
            element.scrollTop = 100;
            await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        }""")
        left.get_by_role("tab", name="独立复核员").click()
        left.get_by_role("tab", name="研究员", exact=True).click()
        expect(log.get_by_text("会话历史 6", exact=True)).to_have_count(0)
        log.get_by_role("button", name="加载更早消息").click()
        expect(log.get_by_text("会话历史 6", exact=True)).to_be_attached()
        assert log.evaluate("element => element.scrollTop") >= 100
        del conversation_rows[-len(long_history):]
        right.get_by_role("link", name="运行设置与历史").click()
        page.get_by_role("button", name="暂停自动研究").click()
        expect(page.get_by_text("自动研究已暂停；仍可手动提交议题。")).to_be_visible()
        assert meeting_requests[-1] is None

        sessions_before_sources = session_calls
        page.get_by_role("link", name="行情源", exact=True).click()
        expect(page.get_by_role("heading", name="行情源", exact=True, level=2)).to_be_visible()
        add_source = page.get_by_role("button", name="添加行情源")
        assert_concentric_action(add_source, corner="top-right")
        source_title = page.get_by_text("行情源列表", exact=True).locator("..")
        assert_concentric_action(source_title, corner="top-left")
        add_source.click()
        editor = page.get_by_role("dialog", name="添加行情源")
        editor.get_by_label("名称", exact=True).fill("BTC 行情场景")
        editor.get_by_role("button", name="类型", exact=False).click()
        page.get_by_role("option", name="Mock", exact=True).click()
        editor.get_by_label("交易对（选填）").fill("BTC/USDT")
        editor.get_by_role("button", name="保存").click()
        expect(page.get_by_text("BTC 行情场景", exact=True)).to_be_visible()
        assert source_requests[0]["config"] == {"symbol": "BTC_USDT"}
        page.get_by_role("button", name="编辑 BTC 行情场景").click()
        editor = page.get_by_role("dialog", name="编辑行情源")
        editor.get_by_role("switch", name="启用").press("Space")
        editor.get_by_role("button", name="保存").click()
        expect(page.get_by_role("dialog", name="编辑行情源")).to_have_count(0)
        assert source_requests[-1]["enabled"] is False
        assert session_calls == sessions_before_sources

        page.goto(f"{url}/groups/group-1")
        expect(left.get_by_role("button", name="角色对话")).to_have_count(0)
        expect(left.get_by_role("button", name="研究与评审")).to_have_count(0)
        left.get_by_role("tab", name="终审员", exact=True).click()
        direct = left.get_by_role("textbox", name="发给终审员")
        direct.fill("请解释最后判断")
        direct.press("Enter")
        expect(page).to_have_url(f"{url}/groups/group-1?role=judge")
        expect(left.get_by_text("请解释最后判断", exact=True)).to_be_visible()
        page.get_by_role("link", name="共享工作区", exact=True).click()
        expect(page.get_by_text("跨角色共享笔记", exact=True)).to_be_visible()
        shell = page.locator(".qa-console > .nw-shell")
        shell_height = shell.bounding_box()["height"]
        active_items[:] = [{"run_id": "test-run", "revision": 1, "kind": "conversation", "group_id": "group-1",
                           "group_name": "观察小组", "target_id": "direct-1", "role": "judge", "phase": "generating"}]
        capsule = page.get_by_role("complementary", name="Agent 活动")
        expect(capsule.get_by_text("生成中", exact=True)).to_be_visible(timeout=8000)
        expect_activity_at_bottom_right(page, capsule)
        assert shell.bounding_box()["height"] == shell_height
        expect(page.locator("header").get_by_text("0.0.2-beta.1", exact=True)).to_be_visible()
        nav.get_by_role("link", name="系统管理").click()
        expect(capsule.get_by_text("生成中", exact=True)).to_be_visible()
        expect(page.get_by_text("QuantAgent 0.0.2-beta.1")).to_be_visible()
        active_items[0].update(revision=2, phase="tool_running", tool="qa_workspace")
        expect(capsule.get_by_text("调用工具", exact=True)).to_be_visible(timeout=8000)
        capsule.get_by_role("link", name="观察小组", exact=False).click()
        expect(page).to_have_url(f"{url}/groups/group-1?work=direct-1&role=judge")
        judge_tab = left.get_by_role("tab", name="终审员", exact=True)
        judge_status = left.get_by_role("region", name="终审员对话").get_by_role("status")
        role_spinner = judge_tab.locator('[title="调用工具"] [aria-hidden="true"]')
        expect(role_spinner).to_be_visible()
        # The desktop context requests reduced motion. The role spinner still indicates live work.
        expect(role_spinner.locator('[class*="animate-spinner"]').first).not_to_have_css("animation-name", "none")
        expect(judge_status.get_by_text("调用工具", exact=True)).to_be_visible()
        expect(left.get_by_role("tab", name="独立复核员", exact=True).locator('[title="调用工具"]')).to_have_count(0)
        page.goto(f"{url}/groups/group-1?work=meeting-1&role=judge")
        expect(capsule.get_by_text("调用工具", exact=True)).to_be_visible(timeout=8000)
        expect(judge_tab.locator('[title="调用工具"]')).to_have_count(0)
        capsule.get_by_role("link", name="观察小组", exact=False).click()
        expect(judge_tab.locator('[title="调用工具"]')).to_be_visible()
        expect_activity_at_bottom_right(page, capsule)
        send_button = left.get_by_role("button", name="发送", exact=True)
        expect(send_button).to_be_in_viewport()
        send_box = send_button.bounding_box()
        assert send_box["x"] + send_box["width"] <= capsule.bounding_box()["x"]
        active_items[0].update(revision=3, phase="failed", error="DSH_PROMPT_TOO_LONG",
                               prompt_budget={"stage": "judge", "prompt_chars": 15132, "limit_chars": 12000})
        expect(capsule.get_by_text("终审 · QA 发送前拦截 · 15,132 / 12,000 字符", exact=True)).to_be_visible(timeout=8000)
        expect(judge_tab.locator('[title="调用工具"]')).to_have_count(0)
        expect(judge_status.get_by_text("调用工具", exact=True)).to_have_count(0)
        active_items.clear()
        expect(capsule).to_have_count(0, timeout=8000)

        mobile = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        mobile.route("**/*", fixture)
        mobile.on("pageerror", lambda error: errors.append(str(error)))
        mobile.goto(f"{url}/bots")
        expect(mobile).to_have_url(f"{url}/groups")
        expect(mobile.get_by_role("heading", name="交易小组", exact=True, level=2)).to_be_visible()
        mobile.evaluate("window.qaSameDocument = true")
        initial_sessions = session_calls
        mobile.get_by_role("button", name="展开导航").click()
        mobile.get_by_role("navigation", name="QuantAgent导航").get_by_role("link", name="工作台概览").click()
        expect(mobile.get_by_role("button", name="展开导航")).to_be_visible()
        expect(mobile.get_by_role("heading", name="交易工作台")).to_be_visible()
        assert mobile.evaluate("document.documentElement.scrollWidth === window.innerWidth")
        assert mobile.evaluate("window.qaSameDocument === true")
        assert session_calls == initial_sessions
        active_items.append({"run_id": "mobile-run", "revision": 1, "kind": "conversation", "group_id": "group-1",
                             "group_name": "观察小组", "target_id": "direct-1", "role": "judge", "phase": "generating"})
        mobile.goto(f"{url}/groups/group-1")
        mobile_left = mobile.get_by_role("region", name="成员对话")
        mobile_right = mobile.get_by_role("complementary", name="小组管理")
        expect(mobile_left.get_by_text("已检查行情。", exact=True)).to_be_visible()
        expect(mobile_left.get_by_role("tab", name="终审员", exact=True).locator('[title="生成中"] [aria-hidden="true"]')).to_be_visible()
        mobile_send = mobile_left.get_by_role("button", name="发送", exact=True)
        expect(mobile_send).to_be_in_viewport()
        mobile_capsule = mobile.get_by_role("complementary", name="Agent 活动")
        expect_activity_at_bottom_right(mobile, mobile_capsule, bottom=72)
        mobile_shell = mobile.locator(".qa-console > .nw-shell")
        shell_height = mobile_shell.bounding_box()["height"]
        send_box = mobile_send.bounding_box()
        capsule_box = mobile_capsule.bounding_box()
        assert capsule_box["y"] + capsule_box["height"] <= send_box["y"]
        active_items.clear()
        expect(mobile_capsule).to_have_count(0, timeout=8000)
        assert mobile_shell.bounding_box()["height"] == shell_height
        current = mobile_send.bounding_box()
        assert abs(current["y"] - send_box["y"]) < 1, (send_box, current)
        expect(mobile.locator("header").get_by_text("0.0.2-beta.1", exact=True)).to_be_in_viewport()
        active_items.clear()
        if folder := os.getenv("QA_SCREEN_DIR"):
            mobile.screenshot(path=Path(folder) / "quantagent-sandbox-conversation-mobile.png", animations="disabled")
        expect(mobile_right.get_by_role("button", name="编辑小组")).to_be_visible()
        assert mobile_left.bounding_box()["y"] < mobile_right.bounding_box()["y"]
        mobile.goto(f"{url}/groups/group-1/runs/run-1")
        expect(mobile.get_by_text("已证实事实", exact=False)).to_be_visible()
        assert mobile.evaluate("document.documentElement.scrollWidth === window.innerWidth")
        empty_groups = True
        page.goto(f"{url}/groups")
        expect(page.get_by_text("还没有交易小组。", exact=True)).to_be_visible()
        empty_groups = False
        beta = browser.new_page(viewport={"width": 1380, "height": 900}, reduced_motion="reduce")
        beta.route("**/*", fixture)
        beta.on("pageerror", lambda error: errors.append(str(error)))
        beta.goto(f"{url}/groups/group-1")
        right = beta.get_by_role("complementary", name="小组管理")
        expect(right.get_by_text("观察模式", exact=True)).to_be_visible()
        right.get_by_role("link", name="模拟研究账户").click()
        expect(beta.get_by_role("heading", name="模拟研究账户")).to_be_visible()
        expect(beta.get_by_text("数据时间", exact=False).first).to_be_visible()
        beta.get_by_role("link", name="交易信号", exact=True).click()
        beta.get_by_role("link", name="ETH/USDT · 开多").click()
        expect(beta.get_by_text("风控处理", exact=True)).to_be_visible()
        expect(beta.get_by_text("已反馈", exact=False)).to_be_visible()
        beta.goto(f"{url}/groups/group-1/settings")
        beta.get_by_role("button", name=re.compile("执行模式")).click()
        beta.get_by_role("option", name="模拟执行").click()
        save_execution = beta.get_by_role("button", name="保存执行设置")
        assert_concentric_action(save_execution)
        save_execution.click()
        expect(beta.get_by_text("已保存。", exact=True)).to_be_visible()
        assert execution_writes == [{"mode": "paper", "account_id": "paper-1"}]
        beta.get_by_role("button", name="登记为待回测版本").click()
        beta.get_by_role("dialog", name="登记策略版本").get_by_role("button", name="确认登记").click()
        expect(beta).to_have_url(f"{url}/groups/group-1/settings/strategies/promoted-1")
        expect(beta.get_by_role("heading", name="窗口策略")).to_be_visible()
        beta.get_by_role("button", name="启用此版本").click()
        beta.get_by_role("dialog", name="启用策略版本").get_by_role("button", name="确认启用").click()
        expect(beta.get_by_text("版本 1 · 当前启用 · 通过")).to_be_visible()
        assert strategy_writes == [{"account_id": "paper-1"}, {"backtest_id": "test-1"}]
        beta.get_by_role("link", name="因子中心", exact=True).click()
        beta.get_by_role("link", name="EMA 距离").click()
        expect(beta.get_by_text("fixture-factor-hash")).to_be_visible()
        beta.get_by_role("button", name="查看结果").click()
        output = beta.get_by_role("dialog", name="因子计算结果")
        expect(output.get_by_text("deviation = 2")).to_be_visible()
        output.get_by_role("button", name="关闭").click()
        beta.get_by_role("link", name="宏观日历", exact=True).click()
        query_calendar = beta.get_by_role("button", name="查询日历")
        assert_concentric_action(query_calendar)
        calendar_title = beta.get_by_text("美国经济事件", exact=True).locator("..")
        assert_concentric_action(calendar_title, corner="top-left")
        for edge in ("left", "right"):
            expect(calendar_title).to_have_css(f"padding-{edge}", "10px")
        query_calendar.click()
        expect(beta.get_by_text("fixture-revision-b")).to_be_visible()
        expect(beta.get_by_text("缺失原因", exact=False)).to_be_visible()
        beta.get_by_text("查看历史版本").click()
        expect(beta.get_by_text("fixture-revision-a")).to_be_visible()
        beta.get_by_role("link", name="数据源设置").click()
        expect(beta.get_by_text("BLS CPI", exact=True)).to_be_visible()
        beta.set_viewport_size({"width": 390, "height": 844})
        beta.goto(f"{url}/groups/group-1/research/research-1")
        expect(beta.get_by_role("region", name="研究证据").get_by_text("截点之后")).to_be_visible()
        assert beta.evaluate("document.documentElement.scrollWidth === window.innerWidth")
        beta.close()
        exercise_conversation_arrivals(browser, url, fixture, errors, conversation_rows)
        exercise_responsive_navigation(browser, url, fixture, errors)
        exercise_signals_feedback(browser, url, fixture, errors)
        exercise_page_cache(browser, url, fixture, errors)
        exercise_model_settings(browser, url, fixture, errors)
        exercise_system_logs(browser, url, fixture, errors)
        exercise_login(browser, url, errors)
        assert not errors, errors
        assert not unexpected, unexpected
        browser.close()


def exercise_responsive_navigation(browser, url, fixture, errors):
    page = browser.new_page(viewport={"width": 320, "height": 640}, is_mobile=True, has_touch=True)
    page.route("**/*", fixture)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(f"{url}/groups/group-1")
    opener = page.get_by_role("button", name="展开导航")
    opener.press("Enter")
    dialog = page.get_by_role("dialog", name="工作台导航")
    close = dialog.get_by_role("button", name="关闭导航")
    expect(close).to_be_focused()
    if folder := os.getenv("QA_SCREEN_DIR"):
        page.screenshot(path=Path(folder) / "quantagent-mobile-navigation.png", animations="disabled")
    expect(dialog.get_by_role("link", name="交易小组")).to_have_attribute("aria-current", "page")
    for _ in range(15):
        page.keyboard.press("Tab")
        assert dialog.evaluate("dialog => dialog.contains(document.activeElement)")
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    expect(opener).to_be_focused()
    opener.click()
    close.click()
    expect(opener).to_be_focused()
    opener.click()
    dialog.get_by_role("link", name="交易小组").click()
    expect(page).to_have_url(f"{url}/groups")
    expect(dialog).to_have_count(0)
    expect(opener).to_be_focused()

    page.goto(f"{url}/groups/group-1")
    shortcut = page.get_by_role("button", name="小组管理", exact=True)
    expect(shortcut).to_be_in_viewport()
    shortcut.click()
    aside = page.get_by_role("complementary", name="小组管理")
    expect(aside).to_be_focused()
    expect(aside.get_by_role("button", name="编辑小组")).to_be_in_viewport()
    if folder := os.getenv("QA_SCREEN_DIR"):
        page.screenshot(path=Path(folder) / "quantagent-mobile-group-management.png", animations="disabled")
    assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")

    opener.click()
    expect(dialog).to_be_visible()
    page.set_viewport_size({"width": 1366, "height": 768})
    expect(dialog).to_have_count(0)
    expect(page.get_by_role("navigation", name="QuantAgent导航")).to_be_visible()
    expect(shortcut).to_be_hidden()
    page.set_viewport_size({"width": 390, "height": 844})
    expect(opener).to_be_visible()
    expect(dialog).to_have_count(0)
    page.close()


def exercise_signals_feedback(browser, url, fixture, errors):
    page = browser.new_page(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
    page.route("**/*", fixture)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(f"{url}/signals")
    expect(page.get_by_role("link", name="ETH/USDT · 开多")).to_be_visible()
    spinner = page.get_by_role("status").filter(has_text="正在读取数据…")
    old_notice = page.get_by_text("正在向 QuantAgent 读取数据", exact=False)
    expect(spinner).to_have_count(0)
    expect(old_notice).to_have_count(0)

    pending = []
    page.route(re.compile(r"/api/signals\?status="), lambda route: pending.append(route))
    page.get_by_role("button", name=re.compile("信号状态")).click()
    page.get_by_role("option", name="已过期", exact=True).click()
    filtered = page.get_by_role("heading", name="没有符合筛选条件的信号")
    expect(spinner).to_be_visible()
    expect(old_notice).to_have_count(0)
    expect(filtered).to_have_count(0)
    pending.pop().fulfill(json={"items": []})
    expect(spinner).to_have_count(0)
    expect(filtered).to_be_visible()
    expect(page.get_by_text("切换到「全部状态」查看其他信号。", exact=True)).to_be_visible()

    filtered_url = f"{url}/signals?group_id=group-1&status=BLOCKED"
    page.unroute(re.compile(r"/api/signals\?status="))
    page.goto(filtered_url)
    page.get_by_role("link", name="ETH/USDT · 开多").click()
    expect(page).to_have_url(f"{url}/signals/signal-1?group_id=group-1&status=BLOCKED")
    expect(page.get_by_text("拦截原因 · 小组未启用执行，信号只记录，不下单。", exact=True)).to_be_visible()
    expect(page.get_by_text("EXECUTION_DISABLED", exact=True)).to_be_visible()
    if folder := os.getenv("QA_SCREEN_DIR"):
        page.set_viewport_size({"width": 390, "height": 844})
        page.screenshot(path=Path(folder) / "quantagent-mobile-signal-details.png", animations="disabled")
        page.set_viewport_size({"width": 1280, "height": 900})
    page.reload()
    page.get_by_role("link", name="返回信号", exact=False).click()
    expect(page).to_have_url(filtered_url)
    expect(page.get_by_role("link", name="返回小组")).to_be_visible()
    expect(page.get_by_role("button", name="已拦截 信号状态")).to_be_visible()

    calls = []

    def empty_signals(route):
        calls.append(route.request.url)
        if len(calls) == 1:
            return route.fulfill(status=503, json={"detail": "暂时无法读取信号"})
        return route.fulfill(json={"items": []})

    page.route(f"{url}/api/signals", empty_signals)
    page.goto(f"{url}/signals")
    empty = page.get_by_role("heading", name="还没有交易信号")
    error = page.get_by_role("alert").filter(has_text="暂时无法读取信号")
    expect(error).to_be_visible()
    expect(empty).to_have_count(0)
    error.get_by_role("button", name="重试").click()
    expect(error).to_have_count(0)
    expect(empty).to_be_visible()
    expect(page.get_by_text("小组提交的信号会显示在这里。", exact=True)).to_be_visible()
    expect(empty.locator("..").locator("svg[aria-hidden=true]")).to_be_visible()
    if folder := os.getenv("QA_SCREEN_DIR"):
        page.screenshot(path=Path(folder) / "quantagent-signals-empty-desktop.png", animations="disabled")
    page.set_viewport_size({"width": 390, "height": 844})
    expect(page.locator(".nw-sidebar-overlay")).to_have_count(0)
    expect(empty).to_be_in_viewport()
    assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
    if folder:
        page.screenshot(path=Path(folder) / "quantagent-signals-empty-mobile.png", animations="disabled")
    page.close()


def exercise_page_cache(browser, url, fixture, errors):
    page = browser.new_page(viewport={"width": 1280, "height": 900}, reduced_motion="no-preference")
    page.route("**/*", fixture)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.clock.install()
    requests = []
    pending = []

    def signals(route):
        requests.append(route.request.url)
        if len(requests) == 1:
            return route.fulfill(json={"items": [BETA_SIGNAL]})
        pending.append(route)

    page.route(f"{url}/api/signals", signals)
    page.goto(f"{url}/signals")
    row = page.get_by_role("link", name="ETH/USDT · 开多")
    expect(row).to_be_visible()
    page.evaluate("""() => {
        window.qaPageEntries = [];
        window.qaCacheHeader = document.querySelector('.nw-header');
        new MutationObserver(records => {
            for (const record of records) for (const node of record.addedNodes) {
                if (node.matches?.('main.origin-top')) {
                    window.qaPageEntries.push([node.style.transform, node.style.opacity]);
                }
            }
        }).observe(document.querySelector('.nw-header').parentNode, { childList: true });
    }""")

    row.click()
    expect(page.get_by_text("风控处理", exact=True)).to_be_visible()
    page.get_by_role("link", name="返回信号", exact=False).click()
    expect(row).to_be_visible()
    assert len(requests) == 1, requests
    assert page.evaluate("window.qaPageEntries") == [["scale(0.98)", "0"]] * 2
    assert page.evaluate("window.qaCacheHeader === document.querySelector('.nw-header')")

    row.click()
    expect(page.get_by_text("风控处理", exact=True)).to_be_visible()
    page.clock.fast_forward(15_100)
    with page.expect_request(f"{url}/api/signals"):
        page.get_by_role("link", name="返回信号", exact=False).click()
    expect(row).to_be_visible()
    page.clock.fast_forward(500)
    expect(page.get_by_role("status").filter(has_text="正在读取数据…")).to_have_count(0)
    assert len(requests) == 2 and len(pending) == 1
    pending.pop().fulfill(json={"items": [{**BETA_SIGNAL, "symbol": "BTC_USDT"}]})
    updated = page.get_by_role("link", name="BTC/USDT · 开多")
    expect(updated).to_be_visible()
    assert len(page.evaluate("window.qaPageEntries")) == 4

    # An explicit save invalidates even a freshly refreshed entry. A failed read must not show stale data from before the save.
    page.route(f"{url}/api/sys/config/display", lambda route: route.fulfill(json={"status": "success", "data": {
        "display_timezone": "UTC" if route.request.method == "PUT" else "Asia/Shanghai",
        "timezone_options": ["Asia/Shanghai", "UTC"],
    }}))
    page.get_by_role("link", name="系统管理", exact=True).click()
    # Let the simulated clock finish the page entry before opening the portaled select.
    expect(page.get_by_role("button", name=re.compile("显示时区"))).to_be_visible()
    page.clock.run_for(450)
    page.get_by_role("button", name=re.compile("显示时区")).press("Enter")
    page.get_by_role("option", name="UTC", exact=True).click()
    page.get_by_role("button", name="保存时区").click()
    expect(page.get_by_text("显示时区已更新。")).to_be_visible()
    page.get_by_role("link", name="交易信号", exact=True).click()
    expect(page.get_by_role("status").filter(has_text="正在读取数据…")).to_be_visible()
    expect(updated).to_have_count(0)
    assert len(requests) == 3 and len(pending) == 1
    pending.pop().fulfill(status=503, json={"detail": "暂时无法读取信号"})
    expect(page.get_by_role("alert").filter(has_text="暂时无法读取信号")).to_be_visible()
    page.close()


def assert_reasoning_view(thought, expanded):
    geometry = thought.evaluate("""section => {
        const preview = section.querySelector('button').nextElementSibling;
        const text = preview.firstElementChild;
        const bounds = preview.getBoundingClientRect();
        const node = document.createTreeWalker(text, NodeFilter.SHOW_TEXT).nextNode();
        const range = document.createRange();
        range.selectNodeContents(node);
        const lines = [...range.getClientRects()].filter(rect => rect.width > 0);
        const center = rect => (rect.top + rect.bottom) / 2 - bounds.top;
        return {
            first: center(lines[0]), last: center(lines.at(-1)), height: bounds.height,
            fullHeight: text.offsetHeight, lineHeight: parseFloat(getComputedStyle(preview).lineHeight),
        };
    }""")
    assert 0 <= geometry["last"] <= geometry["height"], geometry
    if expanded:
        assert geometry["first"] >= 0 and abs(geometry["height"] - geometry["fullHeight"]) < 1, geometry
    else:
        assert geometry["first"] < 0 and abs(geometry["height"] - geometry["lineHeight"] * 6) < 1, geometry


def exercise_conversation_arrivals(browser, url, fixture, errors, conversation_rows):
    def message(index, role="researcher"):
        return {"id": str(index), "role": role, "at": "2026-12-05T00:00:05Z", "kind": "message",
                "data": {"text": f"淡入测试 {index}"}}

    for preference, index in [("no-preference", 83), ("reduce", 86)]:
        conversation_rows[:] = [message(index) for index in range(1, 82)] + [message(82, "reviewer")]
        page = browser.new_page(reduced_motion=preference)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/*", fixture)
        page.add_init_script("""(() => {
            window.arrivals = {};
            window.replyStreams = {};
            window.EventSource = class {
                constructor(url) { window.replyStreams[url] = this; this.url = url; }
                close() { delete window.replyStreams[this.url]; }
            };
            window.publishReply = payload => window.replyStreams['/api/agent-groups/group-1/timeline/researcher/live']
                .onmessage({data: JSON.stringify(payload)});
            const item = 'div[aria-label$="消息记录"] > div > ol > li.nw-message, .nw-message details > summary, ul[aria-label="工具执行"] > li, ul[aria-label="工具执行"] > li > div:last-child';
            new MutationObserver(records => {
                for (const record of records) {
                    const nodes = record.type === 'attributes' ? [record.target] : [...record.addedNodes];
                    for (const node of nodes) if (node instanceof HTMLElement) {
                        for (const row of [node, ...node.querySelectorAll(item)]) {
                            if (!row.matches(item)) continue;
                            const text = row.matches('ul[aria-label="工具执行"] > li') ? row.firstElementChild.textContent : row.textContent;
                            const label = text.match(/淡入测试 [0-9]+|^调用工具 · (?:fade-check|qa_macro)|^模型请求 #7|^工具执行失败|^工具结果/)?.[0];
                            if (label === '模型请求 #7' && !row.matches('summary')) continue;
                            if (label?.startsWith('调用工具') && !row.matches('li')) continue;
                            if (label === '工具结果' && !row.matches('ul[aria-label="工具执行"] > li > div:last-child')) continue;
                            if (!label) continue;
                            (window.arrivals[label] ??= []).push(Number(getComputedStyle(row).opacity));
                        }
                    }
                }
            }).observe(document, {subtree: true, childList: true, attributes: true, attributeFilter: ['style']});
        })();""")
        page.goto(f"{url}/groups/group-1")
        log = page.get_by_label("研究员消息记录")
        expect(log.get_by_text("淡入测试 81", exact=True)).to_be_visible()
        assert log.evaluate("""log => {
            const text = log.querySelector('.nw-message-content p');
            const selection = getComputedStyle(text, '::selection');
            const probe = document.createElement('span');
            probe.style.backgroundColor = 'var(--plum-6)';
            probe.style.color = 'var(--plum-12)';
            log.append(probe);
            const expected = getComputedStyle(probe);
            const matches = selection.backgroundColor === expected.backgroundColor && selection.color === expected.color;
            probe.remove();
            return matches && getComputedStyle(log, '::-webkit-scrollbar').width === '6px' &&
                getComputedStyle(log, '::-webkit-scrollbar-thumb').borderRadius === '3px';
        }""")
        log.get_by_role("button", name="加载更早消息").click()
        expect(log.get_by_text("淡入测试 1", exact=True)).to_be_attached()
        conversation_rows.append(message(index))
        if preference == "reduce":
            conversation_rows.append({**message(93), "kind": "tool_call", "data": {"name": "fade-check"}})
        if preference == "no-preference":
            conversation_rows.extend([
                {**message(84), "kind": "model_request", "data": {"index": 7, "outcome": "forwarded",
                    "stop_reason": "tool_call", "elapsed_ms": 1250}},
                {**message(85), "kind": "tool_call", "data": {"name": "qa_macro", "call_id": "macro-1"}},
                {**message(86), "kind": "tool_result", "data": {"text": "同批工具结果", "call_id": "macro-1"}},
                {**message(87), "kind": "tool_call", "data": {"name": "fade-check", "call_id": "read-1"}},
                {**message(88), "kind": "tool_call", "data": {"name": "qa_market", "call_id": "market-1"}},
            ])
            card = log.locator("ol > li").filter(has_text="模型请求 #7")
            expect(card.get_by_text("调用工具 · fade-check", exact=True)).to_be_visible()
            expect(card.get_by_text("暂未返回结果", exact=True)).to_have_count(2)
            for label in ("淡入测试 83", "模型请求 #7", "调用工具 · fade-check", "调用工具 · qa_macro", "工具结果"):
                page.wait_for_function("label => window.arrivals[label]?.includes(1)", arg=label)
                assert page.evaluate("label => window.arrivals[label][0] < 0.2", label)
            conversation_rows.extend([
                {**message(89), "kind": "tool_result", "data": {"text": "行情工具的错误详情", "failed": True,
                    "call_id": "market-1"}},
                {**message(90), "kind": "tool_result", "data": {"text": "<path>/workspace/evidence.json</path>",
                    "failed": False, "call_id": "read-1"}},
            ])
            tools = card.get_by_role("list", name="工具执行").get_by_role("listitem")
            expect(tools.filter(has_text="fade-check").get_by_text("已读取本轮证据", exact=True)).to_be_visible()
            assert page.evaluate("window.arrivals['工具执行失败'].some(value => value < 0.2)")
            tools.filter(has_text="qa_market").get_by_text("工具执行失败", exact=True).click()
            expect(card.get_by_text("行情工具的错误详情", exact=True)).to_be_visible()
            log.evaluate("el => { el.scrollTop = el.scrollHeight; }")
            page.wait_for_function("""() => {
                const log = document.querySelector('[aria-label="研究员消息记录"]');
                return log.scrollHeight - log.clientHeight - log.scrollTop < 2;
            }""")
            draft = {"id": "reply-1", "work_id": "test-meeting", "at": "2026-12-05T00:00:05Z", "text": "", "thinking": True,
                     "reasoning": "先检查"}
            page.evaluate("draft => window.publishReply(draft)", draft)
            page.wait_for_function("""() => {
                const lines = document.querySelector('[aria-label="思考过程"] [data-qa-line-reveal]');
                return lines?.clientHeight && !getComputedStyle(lines.firstElementChild).maskImage.includes('gradient');
            }""")
            draft["reasoning"] += "波动"
            page.evaluate("draft => window.publishReply(draft)", draft)
            page.wait_for_function("""() => {
                const lines = document.querySelector('[aria-label="思考过程"] [data-qa-line-reveal]');
                return lines?.textContent === '先检查波动' && lines.clientHeight === lines.firstElementChild.offsetHeight &&
                    getComputedStyle(lines.firstElementChild).maskImage.includes('gradient');
            }""")
            draft["reasoning"] += "\n" + "核对成交量与价格走势。" * 120 + "\n思考末行"
            page.evaluate("""draft => {
                const log = document.querySelector('[aria-label="研究员消息记录"]');
                window.replyFrames = [];
                window.recordReplyFrames = true;
                const sample = () => {
                    const lines = log.querySelector('[aria-label="实时回复"] [data-qa-line-reveal]');
                    if (lines) window.replyFrames.push({height: lines.clientHeight, full: lines.firstElementChild.offsetHeight,
                        mask: lines.firstElementChild.style.maskImage, top: log.scrollTop});
                    if (window.recordReplyFrames) requestAnimationFrame(sample);
                };
                requestAnimationFrame(sample);
                window.publishReply(draft);
            }""", draft)
            preview = log.get_by_label("实时回复")
            expect(preview.get_by_text("思考中", exact=True)).to_be_visible()
            thought = preview.get_by_label("思考过程")
            expect(thought).to_contain_text("先检查波动")
            page.wait_for_function("""() => {
                const frames = window.replyFrames;
                const partial = frames.filter(frame => frame.height > 0 && frame.height < frame.full && frame.mask);
                return new Set(partial.map(frame => frame.height)).size >= 3 &&
                    new Set(partial.map(frame => frame.top)).size >= 6;
            }""")
            page.evaluate("window.recordReplyFrames = false")
            toggle = thought.get_by_role("button", name="思考过程")
            expect(toggle).to_have_attribute("aria-expanded", "false")
            page.wait_for_function("""() => {
                const lines = document.querySelector('[aria-label="思考过程"] [data-qa-line-reveal]');
                return lines.clientHeight === lines.firstElementChild.offsetHeight;
            }""")
            assert_reasoning_view(thought, expanded=False)
            toggle.click()
            expect(toggle).to_have_attribute("aria-expanded", "true")
            assert_reasoning_view(thought, expanded=True)
            toggle.click()
            assert_reasoning_view(thought, expanded=False)
            log.evaluate("el => { el.scrollTop = el.scrollHeight; }")
            # Scrolling away from the latest line cancels automatic following.
            log.hover()
            page.mouse.wheel(0, -450)
            page.wait_for_function("""() => {
                const log = document.querySelector('[aria-label="研究员消息记录"]');
                return log.scrollHeight - log.clientHeight - log.scrollTop > 180;
            }""")
            paused_top = log.evaluate("el => el.scrollTop")
            draft.update(text="我先核对 **行情**\n\n" + "\n".join(f"- 风险检查 {i}" for i in range(18)), thinking=False)
            page.evaluate("draft => window.publishReply(draft)", draft)
            body_lines = preview.locator('[data-qa-line-reveal]').last
            expect(preview.locator("strong").get_by_text("行情", exact=True)).to_be_attached()
            page.wait_for_function("""() => {
                const lines = [...document.querySelectorAll('[aria-label="实时回复"] [data-qa-line-reveal]')].at(-1);
                return lines.clientHeight > 20 && lines.clientHeight < lines.firstElementChild.offsetHeight &&
                    !!lines.firstElementChild.style.maskImage;
            }""")
            assert abs(log.evaluate("el => el.scrollTop") - paused_top) < 3
            log.evaluate("el => { el.scrollTop = el.scrollHeight; }")
            page.wait_for_function("""() => {
                const log = document.querySelector('[aria-label="研究员消息记录"]');
                const lines = [...log.querySelectorAll('[aria-label="实时回复"] [data-qa-line-reveal]')].at(-1);
                return lines.clientHeight === lines.firstElementChild.offsetHeight &&
                    log.scrollHeight - log.clientHeight - log.scrollTop < 2;
            }""")
            rendered_height = body_lines.evaluate("el => el.clientHeight")
            conversation_rows.extend([
                {**message(91), "kind": "model_request", "data": {"index": 8, "outcome": "forwarded",
                    "stop_reason": "stop", "elapsed_ms": 1250, "reasoning": draft["reasoning"]}},
                {**message(92), "data": {"text": draft["text"] +
                    "\n\n| 指标 | 值 |\n| --- | --- |\n| 波动 | `2%` |\n\n- 检查成交量"}},
            ])
            page.evaluate("window.publishReply(null)")
            expect(preview).to_have_count(0)
            final_lines = log.locator('ol > li').filter(has_text="风险检查 17").locator('[data-qa-line-reveal]')
            assert final_lines.evaluate("el => el.clientHeight") >= rendered_height - 12
            expect(log.get_by_role("cell", name="2%")).to_be_visible()
            expect(log.get_by_role("listitem").filter(has_text="检查成交量").last).to_be_visible()
            log.get_by_text("模型请求 #8", exact=False).click()
            history = log.get_by_label("思考过程")
            expect(history).to_contain_text(draft["reasoning"])
            history_toggle = history.get_by_role("button", name="思考过程")
            expect(history_toggle).to_have_attribute("aria-expanded", "false")
            assert_reasoning_view(history, expanded=False)
            history_toggle.press("Enter")
            assert_reasoning_view(history, expanded=True)
            history_toggle.press("Space")
            assert_reasoning_view(history, expanded=False)
            desktop_viewport = page.viewport_size
            page.set_viewport_size({"width": 390, "height": 844})
            assert_reasoning_view(history, expanded=False)
            page.set_viewport_size(desktop_viewport)
            conversation_rows.append(message(85, "reviewer"))
            page.get_by_role("tab", name="独立复核员", exact=True).click()
            expect(page.get_by_text("淡入测试 85", exact=True)).to_be_visible()
            assert page.evaluate("window.arrivals['淡入测试 85']?.every(value => value === 1)")
            page.wait_for_function("!Object.keys(window.replyStreams).some(url => url.endsWith('/researcher/live'))")
        else:
            expect(log.get_by_text("淡入测试 86", exact=True)).to_be_visible()
            assert page.evaluate("window.arrivals['淡入测试 86']?.every(value => value === 1)")
            expect(log.get_by_text("调用工具 · fade-check", exact=True)).to_be_visible()
            assert page.evaluate("window.arrivals['调用工具 · fade-check']?.every(value => value === 1)")
            page.evaluate("""() => window.publishReply({id: 'reduced', work_id: 'test-meeting', at: '2026-12-05T00:00:06Z',
                text: '**直接显示**', thinking: false, reasoning: '思考文本'})""")
            expect(log.get_by_label("实时回复").get_by_text("直接显示", exact=True)).to_be_visible()
            expect(log.get_by_label("实时回复").locator('[data-qa-line-reveal]')).to_have_count(0)
            expect(log.get_by_label("思考过程").get_by_role("button")).to_have_count(0)
        for label in ("淡入测试 81", "淡入测试 1"):
            assert page.evaluate("label => window.arrivals[label]?.every(value => value === 1)", label)
        page.close()


def exercise_model_settings(browser, url, fallback, errors):
    providers, groups = [], []
    scenes = [
        {"id": "scene-a", "name": "strategy_research", "description": "Role fixture", "is_builtin": True},
        {"id": "scene-b", "name": "risk_management", "description": None, "is_builtin": True},
    ]
    groups.append({"id": "builtin", "name": "Default Gemini Hybrid", "description": "[unverified_builtin] Legacy description",
                   "config_status": "unverified_builtin", "bindings": [], "fallbacks": [], "is_default": True})
    secret = "fixture-key-not-for-rendering"
    binding = {"scene_id": "scene-a", "provider_id": "model-provider", "model_name": "test/research"}

    def fixture(route):
        request = route.request
        path = urlsplit(request.url).path
        method = request.method
        if not path.startswith("/api/models/"):
            return fallback(route)
        data = request.post_data_json if request.post_data else None
        if path == "/api/models/providers" and method == "GET":
            result = providers
        elif path == "/api/models/providers" and method == "POST":
            assert data == {"name": "example", "base_url": "https://fixture.invalid/v1", "description": ""}
            result = {**data, "id": "model-provider", "has_api_key": False, "api_key_masked": "", "last_models": []}
            providers.append(result)
        elif path == "/api/models/providers/model-provider/key" and method == "PUT":
            assert data == {"api_key": secret}
            result = providers[0]
            result.update(has_api_key=True, api_key_masked="fixt...ring")
        elif path == "/api/models/providers/model-provider/test" and method == "POST":
            assert data is None and providers[0]["has_api_key"]
            providers[0]["last_models"] = ["test/research"]
            result = {"count": 1, "models": ["test/research"]}
        elif path == "/api/models/scenes" and method == "GET":
            result = scenes
        elif path == "/api/models/groups" and method == "GET":
            result = groups
        elif path == "/api/models/groups" and method == "POST":
            assert data == {"name": "新模型组", "description": "", "is_default": False, "bindings": [binding], "fallbacks": []}
            result = {**data, "id": "models-1", "config_status": "configured", "bindings": [
                {**binding, "scene_name": "strategy_research", "provider_name": "example"},
            ]}
            groups.append(result)
        elif path == "/api/models/groups/models-1" and method == "PUT":
            assert data['is_default'] is True and data['fallbacks'] == [{**binding, "priority": 2, "enabled": False}]
            result = groups[1]
            assert data['bindings'] == [binding] and data['description'] == '已有描述'
            result.update(name=data['name'])
        else:
            raise AssertionError(f"Unexpected route {method} {path}")
        return route.fulfill(json={"status": "success", "data": result})

    def choose(page, parent, label, value):
        parent.get_by_role("button", name=label, exact=False).click()
        page.get_by_role("option", name=value, exact=True).click()

    page = browser.new_page(viewport={"width": 1280, "height": 900}, color_scheme="dark")
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("**/*", fixture)
    page.goto(f"{url}/groups")
    page.get_by_role("link", name="配置供应商、Key 与模型组").click()
    expect(page.get_by_role("heading", name="AI 模型管理", level=2)).to_be_visible()
    add_provider = page.get_by_role("button", name="添加供应商")
    expect(add_provider).to_have_css("border-bottom-left-radius", "12px")
    add_provider.click()
    form = page.get_by_role("dialog", name="添加供应商")
    form.get_by_label("供应商名称").fill("example")
    form.get_by_label("API 地址").fill("https://fixture.invalid/v1")
    form.get_by_role("button", name="保存").click()
    expect(page.get_by_role("button", name="测试连接并拉取模型")).to_be_disabled()
    expect(page.get_by_role("button", name="编辑供应商")).to_have_css("border-bottom-left-radius", "12px")
    page.get_by_role("button", name="设置 Key").click()
    form = page.get_by_role("dialog", name="设置 Key：example")
    expect(form.get_by_label("新 API Key")).to_have_attribute("type", "password")
    form.get_by_label("新 API Key").fill(secret)
    form.get_by_role("button", name="保存").click()
    expect(page.get_by_text("Key：fixt...ring", exact=True)).to_be_visible()
    expect(page.get_by_text(secret)).to_have_count(0)
    page.get_by_role("button", name="测试连接并拉取模型").click()
    expect(page.get_by_text("已拉取 1 个模型", exact=True)).to_be_visible()
    page.get_by_role("tab", name="模型组").click()
    expect(page.get_by_text("内置配置，尚未验证", exact=True)).to_be_visible()
    expect(page.get_by_text("Legacy description", exact=False)).to_have_count(0)
    expect(page.get_by_text("添加供应商、保存 Key", exact=False)).to_have_count(0)
    page.get_by_role("button", name="创建模型组").click()
    form = page.get_by_role("dialog", name="创建模型组")
    form.get_by_label("模型组名称").fill("新模型组")
    expect(form.get_by_role("group", name="场景绑定", exact=True)).to_have_count(1)
    expect(form.get_by_role("textbox", name="描述")).to_have_count(0)
    row = form.get_by_role("group", name="场景绑定", exact=True)
    choose(page, row, "场景", "策略研究")
    choose(page, row, "供应商", "example")
    choose(page, row, "模型", "test/research")
    if folder := os.getenv("QA_SCREEN_DIR"):
        form.screenshot(path=Path(folder) / "quantagent-model-group-compact.png")
    form.get_by_role("button", name="添加场景").click()
    second = form.get_by_role("group", name="场景绑定 2", exact=True)
    second.get_by_role("button", name="场景", exact=False).click()
    expect(page.get_by_role("option", name="策略研究", exact=True)).to_have_count(0)
    page.get_by_role("option", name="风险管理", exact=True).click()
    form.get_by_role("button", name="保存").click()
    expect(form.get_by_role("alert")).to_contain_text("请补全场景")
    second.get_by_role("button", name="移除此绑定").click()
    expect(form.get_by_role("group", name="场景绑定", exact=True)).to_have_count(1)
    form.get_by_role("button", name="保存").click()
    expect(page.get_by_text("已绑定 1 个场景", exact=True)).to_be_visible()
    expect(page.get_by_text("strategy_research · example/test/research", exact=True)).to_have_count(0)
    # Simulate a legacy edit between visits. Hidden fields must survive saving.
    groups[1].update(is_default=True, description="已有描述", fallbacks=[{**binding, "priority": 2, "enabled": False}])
    page.reload()
    page.get_by_role("tab", name="模型组").click()
    edit_group = page.get_by_role("button", name="编辑模型组").last
    assert_concentric_action(edit_group)
    edit_group.click()
    form = page.get_by_role("dialog", name="编辑模型组")
    form.get_by_label("模型组名称").fill("已编辑模型组")
    expect(form.get_by_role("textbox", name="描述")).to_have_count(0)
    form.get_by_role("button", name="描述（选填）").click()
    expect(form.get_by_role("textbox", name="描述")).to_have_value("已有描述")
    form.get_by_role("button", name="收起描述").click()
    form.get_by_role("button", name="保存").click()
    expect(page.get_by_text("已编辑模型组", exact=True)).to_be_visible()
    page.get_by_role("link", name="返回交易小组").click()
    page.get_by_role("button", name="创建小组").click()
    form = page.get_by_role("dialog", name="创建小组")
    form.get_by_label("小组名称").fill("使用新模型组的小组")
    for label in ("研究员", "独立复核员", "终审员"):
        role = form.get_by_role("group", name=label, exact=True)
        choose(page, role, "模型组", "已编辑模型组")
        choose(page, role, "场景与模型", "strategy_research · example/test/research")
    expect(form.get_by_role("button", name="保存小组")).to_be_enabled()
    page.close()

    mobile = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    mobile.on("pageerror", lambda error: errors.append(str(error)))
    mobile.route("**/*", fixture)
    mobile.goto(f"{url}/models")
    expect(mobile.get_by_role("heading", name="AI 模型管理", level=2)).to_be_visible()
    assert mobile.evaluate("document.documentElement.scrollWidth === window.innerWidth")
    mobile.get_by_role("tab", name="模型组").click()
    mobile.get_by_role("button", name="创建模型组").click()
    mobile_form = mobile.get_by_role("dialog", name="创建模型组")
    expect(mobile_form.get_by_role("group", name="场景绑定", exact=True)).to_be_visible()
    assert mobile_form.evaluate("el => el.scrollWidth <= el.clientWidth")
    mobile.close()


def exercise_system_logs(browser, url, fixture, errors):
    initial_cursor, second_cursor = "a" * 32, "b" * 32
    initial = {"time": "2026-12-01T03:47:00+00:00", "level": "INFO", "module": "engine", "msg": "stream ready"}
    later = {**initial, "level": "SUCCESS", "msg": "GET /api/sys/runtime -> 200"}
    polls = []
    publish = False
    fail_next_poll = False

    def logs_fixture(route):
        nonlocal fail_next_poll
        request = urlsplit(route.request.url)
        if request.path != "/api/sys/logs/live":
            return fixture(route)
        after = parse_qs(request.query).get("after", [None])[0]
        polls.append(after)
        if fail_next_poll:
            fail_next_poll = False
            return route.fulfill(status=503, json={})
        if after is None:
            batch = {"entries": [initial], "cursor": initial_cursor, "reset": True}
        elif after == initial_cursor and publish:
            batch = {"entries": [later], "cursor": second_cursor, "reset": False}
        else:
            batch = {"entries": [], "cursor": after, "reset": False}
        return route.fulfill(json={"status": "success", "data": batch})

    page = browser.new_page(viewport={"width": 1280, "height": 900}, reduced_motion="no-preference")
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("**/*", logs_fixture)
    page.goto(url)
    expect(page.get_by_role("heading", name="交易工作台")).to_be_visible()
    page.evaluate("""() => {
        window.logPageFrames = [];
        window.initialNav = document.querySelector('nav[aria-label="QuantAgent导航"]');
        function sample() {
            const main = document.querySelector('main.origin-top');
            if (location.pathname === '/logs' && main) {
                window.logPageFrames.push(Number(getComputedStyle(main).opacity));
            }
            if (window.logPageFrames.at(-1) !== 1) requestAnimationFrame(sample);
        }
        requestAnimationFrame(sample);
    }""")
    page.get_by_role("link", name="系统日志").click()
    expect(page).to_have_url(f"{url}/logs")
    expect(page.get_by_text("实时日志已连接")).to_be_visible()
    expect(page.locator(".xterm-rows")).to_contain_text("stream ready")
    expect(page.locator(".xterm-rows")).to_have_css("font-family", re.compile(r'^"?Maple Mono'))
    expect(page.locator(".xterm-rows")).to_contain_text("11:47:00")
    page.wait_for_function("window.logPageFrames.some(value => value > 0 && value < 1)")
    assert page.evaluate("""window.initialNav === document.querySelector('nav[aria-label="QuantAgent导航"]')""")
    page.evaluate("window.logsMain = document.querySelector('main.nw-content')")
    page.get_by_role("button", name="清空视图").click()
    expect(page.locator(".xterm-rows")).not_to_contain_text("stream ready")
    publish = True
    fail_next_poll = True
    expect(page.get_by_text("正在自动重试", exact=False)).to_be_visible()
    expect(page.locator(".xterm-rows")).to_contain_text("GET /api/sys/runtime -> 200", timeout=8000)
    expect(page.locator(".xterm-rows")).not_to_contain_text("stream ready")
    expect(page.get_by_text("实时日志已连接")).to_be_visible()
    assert polls.count(initial_cursor) == 2
    page.get_by_role("button", name="重新连接").click()
    expect(page.locator(".xterm-rows")).to_contain_text("stream ready")
    assert polls.count(None) == 2

    page.get_by_role("tab", name="历史日志").click()
    poll_count = len(polls)
    expect(page.locator(".xterm-rows")).to_contain_text("engine ready")
    expect(page.get_by_text("第 1 / 2 页")).to_be_visible()
    page.get_by_role("button", name="下一页").click()
    expect(page.get_by_text("第 2 / 2 页")).to_be_visible()
    page.get_by_role("button", name="来源", exact=False).click()
    page.get_by_role("option", name="history-only").click()
    expect(page.locator(".xterm-rows")).to_contain_text("retained warning")
    expect(page.locator(".xterm-rows")).to_contain_text("11:45:00")
    expect(page.get_by_text("第 1 / 1 页")).to_be_visible()
    with page.expect_download() as download:
        page.get_by_role("button", name="下载日志").click()
    assert download.value.suggested_filename == "quantagent-engine.log"
    assert page.evaluate("window.logsMain === document.querySelector('main.nw-content')")
    page.wait_for_timeout(1600)  # Allow one poll interval to detect a leaked subscription.
    assert len(polls) == poll_count
    page.get_by_role("link", name="工作台概览").click()
    expect(page.get_by_role("heading", name="交易工作台")).to_be_visible()
    page.close()

    mobile = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, reduced_motion="reduce")
    mobile.on("pageerror", lambda error: errors.append(str(error)))
    mobile.route("**/*", logs_fixture)
    mobile.goto(f"{url}/logs")
    expect(mobile.locator(".xterm-rows")).to_contain_text("stream ready")
    assert mobile.evaluate("document.documentElement.scrollWidth === window.innerWidth")
    mobile.get_by_role("tab", name="历史日志").click()
    expect(mobile.locator(".xterm-rows")).to_contain_text("engine ready")
    assert mobile.evaluate("document.documentElement.scrollWidth === window.innerWidth")
    mobile.close()


def agent_runtime_fixture():
    return {
        "chat": {"calls": 20, "token_budget": 1_000_000, "seconds": 240, "final_seconds": 30},
        "research": {"calls": 60, "token_budget": 6_000_000, "seconds": 900, "final_seconds": 60},
        "fallback": {"model_window": None, "context_window": 65536, "output_tokens": 4096, "auto_compact": True,
                     "compact_at_percent": 80, "retain_percent": 16, "headroom_tokens": 8192, "summary_tokens": 2048,
                     "overflow_retries": 1, "compaction_retries": 1},
        "memory": {"recent_messages": 12, "prior_research": 3, "estimated_tokens": 3000}, "models": [],
    }


def assert_concentric_action(button, *, panel=".nw-display-card", corner="bottom-left", radius=12, padding=16):
    expect(button).to_be_visible()
    geometry = button.evaluate("""(button, { panel, corner }) => {
        const frame = button.closest(panel);
        const [vertical, horizontal] = corner.split('-');
        const property = `border-${corner}-radius`;
        const outer = frame.getBoundingClientRect();
        const inner = button.getBoundingClientRect();
        const x = Math.abs(inner[horizontal] - outer[horizontal]) * frame.offsetWidth / outer.width;
        const y = Math.abs(inner[vertical] - outer[vertical]) * frame.offsetHeight / outer.height;
        return { x, y, outer: parseFloat(getComputedStyle(frame).getPropertyValue(property)),
            inner: parseFloat(getComputedStyle(button).getPropertyValue(property)) };
    }""", {"panel": panel, "corner": corner})
    assert geometry["inner"] == radius and geometry["outer"] == radius + padding, geometry
    assert abs(geometry["x"] - padding) < 0.75 and abs(geometry["y"] - padding) < 0.75, geometry


def exercise_login(browser, url, errors):
    authenticated = False
    expire_on_groups = False
    fail_session = True
    session_count = 0
    runtime_config = agent_runtime_fixture()
    saved_runtime = []
    page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, reduced_motion="reduce")
    page.on("pageerror", lambda error: errors.append(str(error)))

    def fixture(route):
        nonlocal authenticated, session_count, fail_session
        request = route.request
        path = request.url[len(url):].partition("?")[0]
        if path == "/api/auth/session":
            session_count += 1
            if fail_session:
                fail_session = False
                return route.fulfill(status=503, json={})
            return route.fulfill(json={"enabled": True, "authenticated": authenticated})
        if path == "/api/macro/sources" and authenticated:
            return route.fulfill(json={"sources": {}, "modes": ["research", "as_of"]})
        if path == "/api/auth/login":
            data = request.post_data_json
            assert set(data) == {"token"}
            if data["token"] != "valid-fixture-token":
                return route.fulfill(status=401, json={"detail": "Token 不正确或已失效。"})
            authenticated = True
            return route.fulfill(json={"authenticated": True})
        if path == "/api/auth/reset-token":
            authenticated = False
            return route.fulfill(json={"token": "rotated-fixture-token"})
        if path == "/api/agent-groups" and expire_on_groups:
            authenticated = False
        if path.startswith("/api/") and not authenticated:
            return route.fulfill(status=401, json={"code": "LOGIN_REQUIRED"})
        if path == "/api/sys/activities":
            return route.fulfill(json={"status": "success", "data": {"items": []}})
        if path == "/api/sys/version":
            return route.fulfill(json={"status": "success", "data": {"version": "0.0.2-beta.1"}})
        if path == "/api/models/providers":
            return route.fulfill(json={"status": "success", "data": [{"id": "model-provider", "name": "Fixture Provider",
                                                                      "last_models": ["fixture/model"]}]})
        if path == "/api/sys/config/agent-runtime":
            if request.method == "PUT":
                saved_runtime.append(request.post_data_json)
                runtime_config.update(request.post_data_json)
            return route.fulfill(json={"status": "success", "data": runtime_config})
        if path == "/api/sys/config/display":
            return route.fulfill(json={"status": "success", "data": {
                "display_timezone": "Asia/Shanghai", "timezone_options": ["Asia/Shanghai", "UTC"],
            }})
        return route.continue_()

    page.route("**/*", fixture)
    page.goto(f"{url}/system")
    expect(page.get_by_role("alert")).to_have_text("无法连接登录服务。")
    expect(page.get_by_text("重置登录 Token")).to_have_count(0)
    page.get_by_role("button", name="重试").click()
    expect(page).to_have_url(f"{url}/login?next=%2Fsystem")
    heading = page.get_by_role("heading", name="QuantAgent")
    expect(heading).to_have_css("font-family", re.compile(r'^"?Switzer'))
    expect(page.locator("code").get_by_text("token", exact=True)).to_have_css("font-family", re.compile(r'^"?Maple Mono'))
    loaded_faces = page.evaluate("""async () => {
        const faces = await Promise.all([
            ...[400, 500, 600, 700].map(weight => document.fonts.load(`${weight} 16px Switzer`, 'QuantAgent123')),
            document.fonts.load('16px "Maple Mono"', 'token'),
            document.fonts.load('italic 600 16px "Maple Mono"', 'token'),
        ]);
        return faces.map(group => group.some(face => face.status === 'loaded'));
    }""")
    assert all(loaded_faces), loaded_faces
    page.get_by_role("switch", name="深色模式").press("Space")
    expect(page.locator("html")).to_have_class("dark")
    assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
    if folder := os.getenv("QA_SCREEN_DIR"):
        page.screenshot(path=Path(folder) / "quantagent-napcat-login.png", animations="disabled")
    token = page.get_by_label("登录 Token")
    token.fill("invalid-token")
    page.get_by_role("button", name="登录", exact=True).click()
    expect(page.get_by_role("alert")).to_have_text("Token 不正确或已失效。")
    token.fill("valid-fixture-token")
    page.get_by_role("button", name="登录", exact=True).click()
    expect(page).to_have_url(f"{url}/system")
    assert session_count == 2  # Initial check and explicit retry, not login redirect.
    page.get_by_role("button", name="重置登录 Token").click()
    dialog = page.get_by_role("dialog", name="重置登录 Token")
    expect(dialog).to_be_visible()
    confirm_reset = dialog.get_by_role("button", name="确认重置")
    assert_concentric_action(confirm_reset, panel='[role="dialog"]', corner="bottom-right")
    confirm_reset.click()
    expect(page.get_by_label("新 Token")).to_have_value("rotated-fixture-token")
    assert_concentric_action(page.get_by_role("button", name="复制 Token"))
    page.get_by_role("button", name="重新登录").click()
    expect(page.get_by_label("登录 Token")).to_be_visible()

    page.goto(f"{url}/login?next=%2Fsystem")
    page.get_by_label("登录 Token").fill("valid-fixture-token")
    page.get_by_role("button", name="登录", exact=True).click()
    expect(page).to_have_url(f"{url}/system")
    expect(page.get_by_role("button", name="显示时区", exact=False)).to_be_visible()
    save_button = page.get_by_role("button", name="保存运行配置")
    form = page.locator(".napcat-surface").filter(has=save_button).locator("form")
    for width in (390, 1280):
        page.set_viewport_size({"width": width, "height": 844})
        assert_concentric_action(save_button)
        assert_concentric_action(page.get_by_role("button", name="保存时区"))
        assert_concentric_action(page.get_by_role("button", name="重置登录 Token"))
    page.set_viewport_size({"width": 390, "height": 844})
    calls = form.get_by_role("group", name="研究与评审").get_by_label("常规调用次数")
    expect(calls).to_have_value("60")
    calls.fill("80")
    form.get_by_text("高级设置 · 模型窗口、压缩与记忆", exact=True).click()
    form.get_by_role("button", name="添加模型配置").click()
    model = form.get_by_role("group", name="模型配置 1")
    model.get_by_role("button", name="模型供应商", exact=False).press("ArrowDown")
    page.get_by_role("option", name="Fixture Provider").click()
    model.get_by_role("button", name="从已拉取的模型选择", exact=False).press("ArrowDown")
    page.get_by_role("option", name="fixture/model").click()
    model.get_by_label("模型实际窗口（token）").fill("128000")
    model.get_by_label("平台使用窗口（token）").fill("96000")
    switch = model.get_by_role("switch", name="自动压缩与溢出恢复")
    switch_card = model.locator('label').filter(has_text="自动压缩与溢出恢复")
    track = switch_card.locator('span[aria-hidden="true"]')
    expect(switch).to_be_checked()
    expect(switch_card).to_have_attribute("data-selected", "true")
    expect(track).to_have_css("width", "48px")
    expect(track).to_have_css("height", "28px")
    selected_bg = track.evaluate("track => getComputedStyle(track).backgroundColor")
    assert selected_bg == track.evaluate("""track => {
        const swatch = document.createElement('span');
        swatch.style.background = 'hsl(var(--heroui-primary))';
        track.append(swatch);
        const color = getComputedStyle(swatch).backgroundColor;
        swatch.remove();
        return color;
    }""")
    switch.press("Space")
    expect(switch).not_to_be_checked()
    expect(track).not_to_have_css("background-color", selected_bg)
    save_button.click()
    expect(form.get_by_role("status")).to_contain_text("仅对新运行生效")
    assert saved_runtime[-1]["research"]["calls"] == 80
    assert saved_runtime[-1]["fallback"]["auto_compact"] is True
    assert saved_runtime[-1]["models"] == [{**runtime_config["fallback"], "provider_id": "model-provider",
        "model": "fixture/model", "model_window": 128000, "context_window": 96000, "auto_compact": False}]
    assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
    expire_on_groups = True  # Deliver the first 401 on the page being visited, independent of background polling.
    page.get_by_role("button", name="展开导航").click()
    page.get_by_role("link", name="交易小组", exact=True).click()
    expect(page).to_have_url(f"{url}/login?next=%2Fgroups")
    expect(page.get_by_label("登录 Token")).to_be_visible()
    page.close()


def main():
    if not (ROOT / "dist/index.html").exists():
        raise SystemExit("Run npm run build before the browser smoke test.")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    with subprocess.Popen(
        ["node", "node_modules/vite/bin/vite.js", "preview", "--host", "127.0.0.1", "--port", str(port), "--strictPort"],
        cwd=ROOT, stdout=subprocess.DEVNULL,
    ) as server:
        try:
            for _ in range(50):
                try:
                    with urlopen(url, timeout=1):
                        break
                except OSError:
                    if server.poll() is not None:
                        raise RuntimeError("Vite preview exited early.")
                    time.sleep(0.1)
            else:
                raise RuntimeError("Vite preview did not become ready.")
            exercise(url)
        finally:
            server.terminate()
    print("Desktop and mobile workspace smoke checks passed (local API fixtures).")


if __name__ == "__main__":
    main()
