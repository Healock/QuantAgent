from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
from aiohttp.test_utils import TestClient, TestServer

from quantagent.services.agent_group_workspace import WorkTools
from quantagent.services.agent_tool_mcp import MACRO, MARKET, NEWS
from quantagent.services.dsh_sandbox import Destination, broker_app


async def test_role_mcp_contract_and_errors():
    key = "market:" + "a" * 64
    macro_key = "macro:" + "b" * 64
    row = SimpleNamespace(context={"kind": "review", "cited_market": {key: {"key": key, "items": ["evidence"]}},
                                   "cited_macro": {macro_key: {"key": macro_key, "events": ["frozen"]}}},
                          as_of=datetime(2026, 12, 8, tzinfo=timezone.utc))
    tools = WorkTools(row, "reviewer", None)
    tools.phase = "blind"
    target = Destination("deepseek-official", "fixture", "https://provider.example/v1/messages", "/v1/messages")
    async with httpx.AsyncClient() as http:
        async with TestClient(TestServer(broker_app(target, "fixture", http))) as unscoped:
            assert (await unscoped.post("/qa/mcp", json={})).status == 404
        async with TestClient(TestServer(broker_app(target, "fixture", http, tools=tools))) as client:
            async def rpc(method, params=None, **request):
                reply = await client.post("/qa/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method,
                                                           "params": params or {}, **request})
                body = await reply.json()
                assert body["jsonrpc"] == "2.0" and body["id"] == request.get("id", 1)
                return body

            assert (await rpc("tools/list"))["error"]["code"] == -32000
            init = await rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                             "clientInfo": {"name": "fixture", "version": "1"}}, id="init")
            assert init["result"]["protocolVersion"] == "2025-06-18" and init["result"]["capabilities"] == {"tools": {}}
            ack = await client.post("/qa/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
            assert ack.status == 204
            listed = (await rpc("tools/list"))["result"]["tools"]
            assert listed == []
            assert (await rpc("resources/read", {"uri": "/workspace/evidence.json"}))["error"]["code"] == -32601
            assert (await rpc("tools/call", {"name": "qa_backtest", "arguments": {}}))["error"]["code"] == -32602
            assert (await client.post("/qa/workspace", json={"tool": MARKET, "args": {"operation": "read", "key": key}})).status == 422

            async def market(**kwargs):
                return (await rpc("tools/call", {"name": MARKET, "arguments": kwargs}))["result"]

            async def macro(**kwargs):
                return (await rpc("tools/call", {"name": MACRO, "arguments": kwargs}))["result"]

            hidden = await macro(operation="read", key=macro_key)
            assert hidden["isError"] and "MACRO_TOOL_NOT_ALLOWED" in hidden["content"][0]["text"]
            denied = await market(operation="read", key=key)
            assert denied["isError"] and "MARKET_TOOL_NOT_ALLOWED" in denied["content"][0]["text"]
            tools.phase = "revealed"
            listed = (await rpc("tools/list"))["result"]["tools"]
            assert [tool["name"] for tool in listed] == [MARKET, MACRO, NEWS, "qa_account", "qa_factor", "qa_strategy_library", "qa_factor_compute"]
            assert all(tool["inputSchema"]["properties"]["operation"]["enum"] == ["read"] for tool in listed)
            assert "64 lowercase hexadecimal" in listed[0]["inputSchema"]["properties"]["key"]["description"]
            for args, code in [({"operation": "read", "key": "macro"}, "MACRO_EVIDENCE_KEY_INVALID"),
                               ({"operation": "read", "key": "macro:" + "c" * 64}, "MACRO_EVIDENCE_NOT_FOUND"),
                               ({"operation": "query", "mode": "research"}, "MACRO_TOOL_NOT_ALLOWED")]:
                result = await macro(**args)
                assert result["isError"] and code in result["content"][0]["text"]
            result = await macro(operation="read", key=macro_key)
            assert not result["isError"] and '"events":["frozen"]' in result["content"][0]["text"]
            for args, code in [({}, "MARKET_EVIDENCE_KEY_REQUIRED"), ({"key": "market"}, "MARKET_EVIDENCE_KEY_INVALID"),
                               ({"key": "market:" + "b" * 64}, "MARKET_EVIDENCE_NOT_FOUND"),
                               ({"key": key, "group_id": "another-group"}, "MARKET_INVALID_ARGUMENTS")]:
                result = await market(operation="read", **args)
                assert result["isError"] and code in result["content"][0]["text"]
            result = await market(operation="read", key=key)
            assert result["isError"] is False and '"items":["evidence"]' in result["content"][0]["text"]
            denied = await market(operation="open_interest", symbol="BTC/USDT")
            assert denied["isError"] and "MARKET_TOOL_NOT_ALLOWED" in denied["content"][0]["text"]
