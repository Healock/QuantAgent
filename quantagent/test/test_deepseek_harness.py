from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from aiohttp import web

from quantagent.services.deepseek_harness import DeepSeekHarness, HarnessError, Role, project_event, role_session_id

DSH_POLICY = json.dumps({"contextWindow": 65536, "auto": True, "thresholdRatio": 0.8, "retainRatio": 0.16,
                         "headroomTokens": 8192, "maxTokens": 2048, "maxOverflowRetries": 1, "compactionRetries": 1})


def test_only_public_events_for_owned_session():
    group_id = uuid4()
    session_id = role_session_id(group_id, Role.RESEARCHER)
    frame = {"method": "session.event", "params": {"sessionId": session_id, "event": {
        "type": "assistant/message", "seq": 4, "data": {
            "message": {"id": "msg", "content": [{"type": "text", "text": "visible"},
                                                  {"type": "reasoning", "text": "private"}]},
            "stream": ["internal"],
        },
    }}}
    assert project_event(frame, {role_session_id(uuid4(), Role.RESEARCHER)}) is None
    assert project_event(frame, {session_id}).data == {"seq": 4, "id": "msg", "text": "visible"}
    frame["params"]["event"]["type"] = "system/message"
    assert project_event(frame, {session_id}) is None


@pytest.mark.parametrize(("reason", "expected"), [
    ({"kind": "completed"}, {"reason": "completed"}),
    ({"kind": "max-tokens"}, {"reason": "max-tokens"}),
    ({"kind": "error", "error": {"code": "STREAM_CLOSED", "message": "private", "requestId": "private"}},
     {"reason": "error", "error_code": "STREAM_CLOSED"}),
    ({"kind": "error", "error": {"code": "untrusted-code", "message": "private"}},
     {"reason": "error", "error_code": "unknown"}),
    ({"kind": "aborted", "reason": {"kind": "hook", "reason": "private"}},
     {"reason": "aborted", "cancel_kind": "hook"}),
    ({"kind": ["private"]}, {"reason": "unknown"}),
    (None, {"reason": "unknown"}),
])
def test_turn_end_projects_only_allowlisted_diagnostics(reason, expected):
    session = role_session_id(uuid4(), Role.JUDGE)
    frame = {"method": "session.event", "params": {"sessionId": session, "event": {
        "type": "turn/end", "seq": 7, "data": {"turn": 2, "reason": reason, "details": "private"},
    }}}
    assert project_event(frame, {session}).data == {"seq": 7, "turn": 2, **expected}


async def test_rpc_rejects_host_approval_and_handles_disconnect(tmp_path):
    runtime = '''
import json, sys

def send(**values):
    print(json.dumps(dict(jsonrpc="2.0", **values)), flush=True)

for line in sys.stdin:
    request = json.loads(line)
    if request.get("method") == "initialize":
        send(id=request["id"], result=dict(serverInfo=dict(name="deepseek-harness-sdk-runtime")))
    elif request.get("method") == "session/prompt":
        send(id="approval-1", method="approval/request", params={})
        decision = json.loads(sys.stdin.readline())
        assert decision["result"]["outcome"] == "rejected"
        sid = request["params"]["sessionId"]
        send(method="session.event", params=dict(sessionId=sid, event=dict(type="user/message", data=dict(content=[dict(type="text", text="known-key")]))) )
        send(id=request["id"], result=dict(messageId="queued"))
    else:
        break
'''
    harness = await DeepSeekHarness.start((sys.executable, "-u", "-c", runtime), uuid4(), cwd=tmp_path,
                                           workspace=str(tmp_path), env=dict(os.environ), provider="fixture",
                                           model="fixture", excluded_values=("known-key",))
    try:
        assert await harness.prompt(Role.RESEARCHER, "hello") == "queued"
        assert (await harness.next_event()).data["text"] == "[redacted]"
        with pytest.raises(HarnessError, match="disconnected"):
            await harness.wait_idle(Role.RESEARCHER)
        with pytest.raises(HarnessError, match="disconnected"):
            await harness.next_event()
    finally:
        await harness.close()


@pytest.mark.parametrize(("status", "code"), [(429, "DSH_MODEL_RATE_LIMITED"), (403, "DSH_MODEL_AUTH_REJECTED"),
                                               (200, "DSH_MODEL_STREAM_INVALID"), (503, "DSH_MODEL_HTTP_ERROR"),
                                               (404, "DSH_MODEL_REQUEST_REJECTED")])
async def test_broker_failure_diagnostics_do_not_relay_upstream_body(status, code):
    import httpx
    from aiohttp.test_utils import TestClient, TestServer

    from quantagent.services.dsh_sandbox import Destination, broker_app

    target = Destination("qa-compatible", "fixture", "https://provider.example/chat/completions", "/chat/completions", "")
    failures = []
    upstream = httpx.MockTransport(lambda request: httpx.Response(status, json={"error": "private upstream details"}))
    async with httpx.AsyncClient(transport=upstream) as client:
        async with TestClient(TestServer(broker_app(target, "private key", client, failures.append))) as broker:
            response = await broker.post(target.path, json={"model": "fixture", "stream": True, "max_tokens": 100})
            assert response.status == (status if 400 <= status < 500 else 502)
            assert await response.json() == {"error": {"message": "Model request failed"}}
    assert failures == [code]


async def test_workspace_rejection_feedback_is_bounded_and_internal_failure_stays_generic():
    from types import SimpleNamespace

    import httpx
    from aiohttp.test_utils import TestClient, TestServer

    from quantagent.services.agent_group_tool_errors import ToolRejection
    from quantagent.services.agent_group_watch import WatchList
    from quantagent.services.dsh_sandbox import Destination, broker_app

    async def tool_call(name, args):
        if name == "qa_watch":
            return WatchList.validate_python(args["rules"])
        raise RuntimeError("internal diagnostic must not reach the sandbox")

    target = Destination("qa-compatible", "fixture", "https://provider.example/chat/completions", "/chat/completions", "")
    async with httpx.AsyncClient() as client:
        tools = SimpleNamespace(lock=asyncio.Lock(), call=tool_call)
        async with TestClient(TestServer(broker_app(target, "fixture", client, tools=tools))) as broker:
            response = await broker.post("/qa/workspace", json={"tool": "qa_watch", "args": {"rules": [
                {"kind": "volume_spike", "bars": -4242, "multiple": 2}]}})
            data = await response.json()
            assert response.status == 422 and data["code"] == "WORKSPACE_INVALID_ARGUMENTS"
            assert ToolRejection.matches(data["error"]) and "bars (greater_than_equal, ge=5)" in data["error"]
            assert "-4242" not in data["error"]
            response = await broker.post("/qa/workspace", json={"tool": "qa_backtest", "args": {"id": 1}})
            data = await response.json()
            assert response.status == 500 and not ToolRejection.matches(data["error"])
            assert "WORKSPACE_TOOL_FAILED" in data["error"] and "internal diagnostic" not in data["error"]


def messages_response(content, stop_reason):
    frames = [
        {"type": "message_start", "message": {"id": uuid4().hex, "model": "deepseek-v4-pro",
                                                "usage": {"input_tokens": 10, "output_tokens": 0}}},
        {"type": "content_block_start", "index": 0, "content_block": content},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": stop_reason}, "usage": {"output_tokens": 1}},
        {"type": "message_stop"},
    ]
    return web.Response(text="".join(f"event: {frame['type']}\ndata: {json.dumps(frame)}\n\n" for frame in frames),
                        content_type="text/event-stream")


@pytest.mark.parametrize("invalid", ["8192.5", "32769", "0", "-4096", " ", "9" * 6000])
def test_official_output_budget_rejects_invalid_config(monkeypatch, invalid):
    from quantagent.services.agent_group_contract import GroupError
    from quantagent.services.dsh_sandbox import output_budget

    monkeypatch.setenv("QUANTAGENT_DSH_DEEPSEEK_MAX_OUTPUT_TOKENS", invalid)
    with pytest.raises(GroupError, match="DSH_OUTPUT_BUDGET_INVALID"):
        output_budget("deepseek-official")
    assert output_budget("google") == output_budget("qa-compatible") == 4096


async def test_broker_budget_and_safe_stream_metrics(monkeypatch):
    import httpx
    from aiohttp.test_utils import TestClient, TestServer

    from quantagent.services.dsh_model_metrics import MAX_EVENT_BYTES
    from quantagent.services.dsh_sandbox import broker_app, destination

    monkeypatch.setenv("QUANTAGENT_DSH_DEEPSEEK_MAX_OUTPUT_TOKENS", "24576")
    target = destination("https://api.deepseek.com", "deepseek-flash")
    stream = (b'data: ' + b'x' * (MAX_EVENT_BYTES + 10) + b'\n\n'
              b'data: {"type":"message_start","message":{"usage":{"input_tokens":12,"cache_read_input_tokens":20}}}\r\n\r\n'
              b'data: {"type":"content_block_delta","delta":{"thinking":"private-contents"}}\n\n'
              b'data: {"type":"message_delta","delta":{"stop_reason":"max_tokens"},\n'
              b'data: "usage":{"output_tokens":24576,"output_tokens_details":{"thinking_tokens":24100}}}\r\n\r\n')
    body = {"model": "deepseek-flash", "stream": True, "max_tokens": 24576}
    payload = json.dumps(body).encode()
    reports = []
    saved = []

    async def persist(metrics, elapsed, outcome, _reasoning):
        saved.append((metrics.fields(), outcome))

    def upstream(request):
        assert json.loads(request.content) == body
        return httpx.Response(200, content=stream, headers={"Content-Type": "text/event-stream"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
        app = broker_app(target, "private-key", client, persist_metrics=persist, on_finished=lambda metric, elapsed, outcome:
                         reports.append((metric.fields(), outcome)))
        async with TestClient(TestServer(app)) as broker:
            for invalid in (24577, True, "24576"):
                assert (await broker.post(target.path, json={**body, "max_tokens": invalid})).status == 400
            response = await broker.post(target.path, data=payload)
            assert response.status == 200 and await response.read() == stream
    assert reports == [({"index": 1, "requested_max_tokens": 24576, "input_tokens": 32, "request_bytes": len(payload),
                         "output_tokens": 24576, "reasoning_tokens": 24100, "stop_reason": "max_tokens",
                         "request_kind": "regular", "regular_calls": 1, "regular_limit": 60,
                         "accounted_tokens_before": 0, "token_budget": 6_000_000}, "forwarded")]
    assert saved == reports


async def test_model_gateway_bounds_chunked_requests_and_persists_body_rejection(monkeypatch):
    from types import SimpleNamespace

    import httpx
    from aiohttp.test_utils import TestClient, TestServer

    from quantagent.services import dsh_sandbox

    target = dsh_sandbox.destination("https://api.deepseek.com", "deepseek-v4-pro")
    body = {"model": target.model, "stream": True, "max_tokens": 100,
            "messages": [{"role": "user", "content": "研究" * (60 * 1024)}]}
    payload = json.dumps(body, ensure_ascii=False).encode()
    diagnostics, saved, forwarded = [], [], []
    monkeypatch.setattr(dsh_sandbox, "MODEL_REQUEST_MAX_BYTES", len(payload))

    async def persist(metrics, elapsed, outcome, _reasoning):
        saved.append((metrics.fields(), outcome))

    def upstream(request):
        forwarded.append(json.loads(request.content))
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=b"data: {}\n\n")

    async def tool_call(*_):
        pytest.fail("An oversized workspace body must not call a tool")

    async def chunks(excess):
        for start in range(0, len(payload), 32 * 1024):
            yield payload[start:start + 32 * 1024]
        if excess:
            yield b"x"

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
        tools = SimpleNamespace(lock=asyncio.Lock(), call=tool_call)
        app = dsh_sandbox.broker_app(target, "fixture", client, diagnostics.append, persist_metrics=persist, tools=tools)
        async with TestClient(TestServer(app)) as broker:
            response = await broker.post(target.path, data=chunks(False))
            assert response.status == 200
            await response.read()
            response = await broker.post(target.path, data=chunks(True))
            assert response.status == 413
            assert (await response.json())["error"]["message"] == "Model request body exceeds the QA gateway limit"
            response = await broker.post("/qa/workspace", data=payload)
            assert response.status == 500  # Workspace retains its generic oversized-body response.

    assert forwarded == [body]
    assert diagnostics == [None, "DSH_MODEL_REQUEST_TOO_LARGE"]
    assert saved[0] == ({"index": 1, "requested_max_tokens": 100, "request_bytes": len(payload),
                         "request_kind": "regular", "regular_calls": 1, "regular_limit": 60,
                         "accounted_tokens_before": 0, "token_budget": 6_000_000}, "forwarded")
    rejected, outcome = saved[1]
    assert outcome == "DSH_MODEL_REQUEST_TOO_LARGE"
    assert rejected.pop("request_bytes_incomplete", None) in (None, True)
    assert rejected == {"index": 2, "request_bytes": len(payload) + 1, "request_limit_bytes": len(payload)}


@pytest.mark.parametrize(("protocol", "payload", "expected"), [
    ("qa-compatible", {"choices": [{"finish_reason": "private-unknown"}], "usage": {
        "prompt_tokens": 5, "completion_tokens": 6, "completion_tokens_details": {"reasoning_tokens": 3}}},
     {"input_tokens": 5, "output_tokens": 6, "reasoning_tokens": 3, "stop_reason": "other"}),
    ("google", {"candidates": [{"finishReason": "MAX_TOKENS"}], "usageMetadata": {
        "promptTokenCount": 5, "candidatesTokenCount": 3, "thoughtsTokenCount": 3}},
     {"input_tokens": 5, "output_tokens": 6, "reasoning_tokens": 3, "stop_reason": "max_tokens"}),
    ("deepseek-official", {"type": "message_start", "message": {"usage": {"output_tokens": 0}}}, {}),
    ("qa-compatible", {"usage": {"prompt_tokens": True, "completion_tokens": -1}}, {}),
])
def test_sse_metrics_with_fragmented_frames(protocol, payload, expected):
    from quantagent.services.dsh_model_metrics import ModelRequestMetrics, ModelSSEMetrics

    metrics = ModelRequestMetrics(1, 4096)
    parser = ModelSSEMetrics(protocol, metrics)
    for byte in b"data: " + json.dumps(payload).encode() + b"\r\n\r\n":
        parser.feed(bytes([byte]))
    parser.finish()
    assert metrics.fields() == {"index": 1, "requested_max_tokens": 4096, **expected}


@pytest.mark.integration
async def test_real_dsh_official_output_budget_and_truncated_tool_followup(tmp_path, monkeypatch):
    import httpx

    from quantagent.services.dsh_sandbox import broker_app, destination

    bin_path = os.getenv("QUANTAGENT_TEST_DSH_BIN_JS")
    if not bin_path:
        pytest.skip("Set QUANTAGENT_TEST_DSH_BIN_JS to the pinned npm DSH entrypoint.")
    patch = Path(__file__).resolve().parents[2] / "sandbox" / "dsh" / "quantagent.patch.yml"
    evidence = tmp_path / "evidence.json"
    evidence.write_text('{"market":"fixture"}', encoding="utf-8")
    monkeypatch.setenv("QUANTAGENT_DSH_DEEPSEEK_MAX_OUTPUT_TOKENS", "24576")
    target = destination("https://api.deepseek.com", "deepseek-flash")
    bodies, reports = [], []

    def upstream(request):
        body = json.loads(request.content)
        bodies.append(body)
        if len(bodies) == 1:
            response = messages_response({"type": "tool_use", "id": "read-1", "name": "read",
                                          "input": {"file_path": str(evidence)}}, "tool_use")
        else:
            response = messages_response({"type": "thinking", "thinking": "fixture", "signature": ""}, "max_tokens")
        return httpx.Response(200, content=response.body, headers={"Content-Type": "text/event-stream"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
        runner = web.AppRunner(broker_app(target, "fixture", client, on_finished=lambda m, e, o: reports.append(m.fields())))
        await runner.setup()
        try:
            await web.TCPSite(runner, "127.0.0.1", 0).start()
            port = runner.addresses[0][1]
            env = {k: v for k, v in os.environ.items() if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"}}
            env.update(DSH_HOME=str(tmp_path / "dsh-home"), QA_MODEL_ID=target.model,
                       QA_DSH_MAX_OUTPUT_TOKENS="24576", DEEPSEEK_BASE_URL=f"http://127.0.0.1:{port}",
                       DEEPSEEK_API_KEY="fixture", QA_DSH_POLICY=DSH_POLICY)
            harness = await DeepSeekHarness.start(("node", bin_path, "--profile", "sdk-minimal", "--patch", str(patch)),
                uuid4(), cwd=tmp_path, workspace=str(tmp_path), env=env, provider=target.protocol, model=target.model)
            try:
                await harness.prompt(Role.RESEARCHER, "Read evidence.json and reply.")
                await harness.wait_idle(Role.RESEARCHER, timeout=25)
                events = []
                while not harness._events.empty():
                    events.append(await harness.next_event())
                assert any(e.method == "tool/result" and not e.data["failed"] for e in events)
                assert any(e.method == "turn/end" and e.data["reason"] == "max-tokens" for e in events)
                assert [body["max_tokens"] for body in bodies] == [24576, 24576]
                assert [metric["stop_reason"] for metric in reports] == ["tool_call", "max_tokens"]
            finally:
                await harness.close()
        finally:
            await runner.cleanup()


@pytest.mark.integration
async def test_real_dsh_sdk_roles_tools_inflight_message_and_resume(tmp_path):
    bin_path = os.getenv("QUANTAGENT_TEST_DSH_BIN_JS")
    if not bin_path:
        pytest.skip("Set QUANTAGENT_TEST_DSH_BIN_JS to the pinned npm DSH entrypoint.")
    patch = Path(__file__).resolve().parents[2] / "sandbox" / "dsh" / "quantagent.patch.yml"
    workspace, home = tmp_path / "work", tmp_path / "dsh-home"
    workspace.mkdir()
    (workspace / "evidence.txt").write_text("fixture-observed-price-123", encoding="utf-8")
    entered, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def respond(request):
        payload = await request.json()
        history = json.dumps(payload.get("messages", []))
        tool_names = {tool["name"] for tool in payload.get("tools", [])}
        calls.append((history, tool_names))
        if "research-probe" in history and not entered.is_set():
            entered.set()
            await release.wait()
            return messages_response({"type": "tool_use", "id": "fixture-read", "name": "read",
                                      "input": {"file_path": str(workspace / "evidence.txt")}}, "tool_use")
        return messages_response({"type": "text", "text": "fixture-public-reply"}, "end_turn")

    app = web.Application()
    app.router.add_post("/{tail:.*}", respond)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]
    group_id = uuid4()
    env = {key: value for key, value in os.environ.items() if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"}}
    env.update(DSH_HOME=str(home), DEEPSEEK_BASE_URL=f"http://127.0.0.1:{port}", DEEPSEEK_API_KEY="test-only-no-real-key",
               DSH_SYSTEM_PROMPT="Use the authorized test evidence only.")

    async def connect():
        return await DeepSeekHarness.start(("node", bin_path, "--profile", "sdk-minimal", "--patch", str(patch)), group_id,
                                           cwd=workspace, workspace=str(workspace), env=env, excluded_values=(env["DEEPSEEK_API_KEY"],),
                                           provider="deepseek-official", model="deepseek-v4-pro")

    harness = None
    try:
        harness = await connect()
        first = await harness.prompt(Role.RESEARCHER, "research-probe")
        await asyncio.wait_for(entered.wait(), 25)
        note = await harness.prompt(Role.RESEARCHER, "user-interjection-probe")
        assert note != first
        await harness.prompt(Role.REVIEWER, "review-probe")
        await harness.prompt(Role.JUDGE, "judge-probe")
        release.set()
        await asyncio.gather(*(harness.wait_idle(role, timeout=25) for role in Role))
        events = []
        while not harness._events.empty():
            events.append(await harness.next_event())
        researcher = role_session_id(group_id, Role.RESEARCHER)
        assert any(event.method == "tool/call" and event.data["name"] == "read" and event.session_id == researcher for event in events)
        assert any(event.method == "tool/result" and "fixture-observed-price-123" in event.data["text"]
                   and not event.data["failed"] and event.session_id == researcher for event in events)
        assert any(event.method == "user/message" and event.session_id == researcher
                   and "user-interjection-probe" in event.data["text"] for event in events)
        for role in Role:
            assert any(event.method == "assistant/message" and event.session_id == role_session_id(group_id, role) for event in events)
        assert any("research-probe" in history and "user-interjection-probe" in history for history, _ in calls)
        assert all("research-probe" not in history and "user-interjection-probe" not in history
                   for history, _ in calls if "review-probe" in history or "judge-probe" in history)
        assert all(names == {"read"} for _, names in calls), calls[0][1]
        await harness.close()
        harness = await connect()
        await harness.resume(Role.RESEARCHER)
        await harness.prompt(Role.RESEARCHER, "resumed-probe")
        await harness.wait_idle(Role.RESEARCHER, timeout=25)
        assert any(all(text in history for text in ("resumed-probe", "research-probe", "user-interjection-probe"))
                   for history, _ in calls)
    finally:
        release.set()
        if harness:
            await harness.close()
        await runner.cleanup()


@pytest.mark.integration
@pytest.mark.parametrize("provider,model", [("google", "gemini-2.5-flash"), ("qa-compatible", "group-probe")])
@pytest.mark.parametrize("finalizing", [False, True])
async def test_real_dsh_selected_model_tools_via_platform_broker(tmp_path, provider, model, finalizing):
    import httpx
    from quantagent.services.agent_runtime_config import ModelRunBudget, StageBudget
    from quantagent.services.dsh_sandbox import FINAL_INSTRUCTION, Destination, broker_app

    bin_path = os.getenv("QUANTAGENT_TEST_DSH_BIN_JS")
    if not bin_path:
        pytest.skip("Set QUANTAGENT_TEST_DSH_BIN_JS to the pinned npm DSH entrypoint.")
    patch = Path(__file__).resolve().parents[2] / "sandbox" / "dsh" / "quantagent.patch.yml"
    workspace, home = tmp_path / "work", tmp_path / "home"
    workspace.mkdir()
    file = workspace / "evidence.json"
    file.write_text("{\"price\": 73291}", encoding="utf-8")
    read_seen = []
    key = "test-broker-only-key"
    path = f"/models/{model}:streamGenerateContent" if provider == "google" else "/chat/completions"
    target = Destination(provider, model, f"https://example.invalid{path}", path, "alt=sse" if provider == "google" else "")

    async def upstream(request):
        assert request.url.host == "example.invalid" and request.url.path == path
        assert (request.headers.get("x-goog-api-key") if provider == "google" else request.headers.get("authorization")) in {key, f"Bearer {key}"}
        body = json.loads(request.content)
        assert key not in request.content.decode()
        seen = "73291" in request.content.decode()
        read_seen.append(seen)
        if finalizing and seen:
            assert FINAL_INSTRUCTION in request.content.decode()
            assert (body["toolConfig"]["functionCallingConfig"]["mode"] == "NONE" if provider == "google"
                    else body["tool_choice"] == "none")
        else:
            assert FINAL_INSTRUCTION not in request.content.decode()
        args = {"file_path": str(file)}
        if provider == "google":
            assert {row["name"] for tool in body["tools"] for row in tool["functionDeclarations"]} == {"read"}
            part = ({"text": "fixture final"} if seen else
                    {"functionCall": {"name": "read", "args": args}, "thoughtSignature": "Zml4dHVyZQ=="})
            if seen:
                assert "Zml4dHVyZQ==" in request.content.decode()
            data = {"candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP"}],
                    "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 4, "totalTokenCount": 14}}
            wire = f"data: {json.dumps(data)}\n\n"
        else:
            assert {tool["function"]["name"] for tool in body["tools"]} == {"read"}
            delta = ({"content": "fixture final"} if seen else {"tool_calls": [{"index": 0, "id": "read-1",
                       "type": "function", "function": {"name": "read", "arguments": json.dumps(args)}}]})
            data = {"id": "run-1", "object": "chat.completion.chunk", "model": model,
                    "choices": [{"index": 0, "delta": {"role": "assistant", **delta},
                                 "finish_reason": "stop" if seen else "tool_calls"}]}
            wire = f"data: {json.dumps(data)}\n\ndata: [DONE]\n\n"
        return httpx.Response(200, text=wire, headers={"content-type": "text/event-stream"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as transport:
        limits = StageBudget(calls=1 if finalizing else 2, token_budget=1_000_000, seconds=90)
        runtime = ModelRunBudget(limits, 4096)
        runner = web.AppRunner(broker_app(target, key, transport, runtime=runtime))
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = runner.addresses[0][1]
        env = {k: v for k, v in os.environ.items() if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"}}
        env.update(DSH_HOME=str(home), QA_MODEL_ID=model, DEEPSEEK_BASE_URL=f"http://127.0.0.1:{port}",
                   DEEPSEEK_API_KEY="local-placeholder", QA_DSH_POLICY=DSH_POLICY)
        harness = None
        try:
            harness = await DeepSeekHarness.start(("node", bin_path, "--profile", "sdk-minimal", "--patch", str(patch)),
                uuid4(), cwd=workspace, workspace=str(workspace), env=env, provider=provider, model=model)
            await harness.prompt(Role.RESEARCHER, f"read {file} and summarize")
            await harness.wait_idle(Role.RESEARCHER, timeout=18)
            events = []
            while not harness._events.empty():
                events.append(await harness.next_event())
            assert read_seen == [False, True], [(ev.method, ev.data) for ev in events]
            assert runtime.final_used is finalizing
            assert any(ev.method == "assistant/message" and ev.data.get("text") == "fixture final" for ev in events)
            call = next(ev for ev in events if ev.method == "tool/call")
            result = next(ev for ev in events if ev.method == "tool/result")
            assert result.data["toolCallId"] == call.data["callId"]
            assert json.loads(call.data["arguments"])["file_path"] == str(file)
            assert any(ev.method == "turn/end" and ev.data.get("reason") == "completed" for ev in events)
        finally:
            if harness:
                await harness.close()
            await runner.cleanup()


@pytest.mark.integration
@pytest.mark.parametrize("tool,args,denied", [
    ("qa_workspace", {"operation": "search", "query": "rule"}, False),
    ("qa_workspace", {"operation": "search", "query": "rule"}, True),
    ("mcp__quantagent__qa_news", {"operation": "query", "kind": "media",
                   "start_at": "2026-12-06T00:00:00Z", "end_at": "2026-12-06T06:00:00Z"}, False),
    ("mcp__quantagent__qa_market", {"operation": "query", "symbol": "ETH/BTC", "timeframe": "1h",
                   "start_at": "2026-11-08T00:00:00Z", "end_at": "2026-11-08T01:00:00Z"}, False),
    ("mcp__quantagent__qa_market", {"operation": "open_interest", "symbol": "BTC/USDT", "interval": "5m",
                   "start_at": "2026-11-08T21:00:00Z", "end_at": "2026-11-08T22:00:00Z"}, False),
    ("mcp__quantagent__qa_market", {"operation": "read", "key": "market"}, False),
    ("mcp__quantagent__qa_macro", {"operation": "sources"}, False),
])
async def test_real_dsh_workspace_plugin_runs_scoped_tool(tmp_path, tool, args, denied, monkeypatch):
    """Real pinned DSH, native tools, and MCP stdio discovery with a fixture model."""
    import httpx
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from quantagent.services.agent_group_workspace import WorkTools
    from quantagent.services.agent_group_tool_errors import ToolRejection
    from quantagent.services.dsh_sandbox import Destination, broker_app

    bin_path = os.getenv("QUANTAGENT_TEST_DSH_BIN_JS")
    if not bin_path:
        pytest.skip("Set QUANTAGENT_TEST_DSH_BIN_JS to the pinned npm DSH entrypoint.")
    package_root = Path(bin_path).resolve().parents[3]
    tools_js = package_root / "@deepseek-ai/dsh-tools/lib/index.js"
    assert tools_js.is_file()
    project = Path(__file__).resolve().parents[2] / "sandbox/dsh"
    calls, offered = [], []
    correcting = args.get("key") == "market"
    query = {"operation": "open_interest", "symbol": "BTC/USDT", "interval": "5m",
             "start_at": "2026-11-08T21:00:00Z", "end_at": "2026-11-08T22:00:00Z"}
    frozen = {"key": "market:" + "a" * 64, "fixture": "qa-workspace-tool-result"}
    reread = {"operation": "read", "key": frozen["key"]}
    scoped = WorkTools(SimpleNamespace(context={"kind": "study", "source": {"exchange": "gate"}},
                                       as_of=datetime(2026, 12, 8, tzinfo=timezone.utc)), "researcher", None)

    async def query_gate(*_, **__):
        return frozen

    monkeypatch.setattr("quantagent.services.agent_group_workspace.query_gate_research", query_gate)

    async def tool_call(name, args):
        calls.append((name, args))
        if correcting:
            return await scoped.call(name, args)
        if denied:
            raise ToolRejection("WORKSPACE_BLIND_READ_ONLY", "Use the supplied evidence; this phase is read-only.")
        return {"fixture": "qa-workspace-tool-result"}

    async def model(request):
        payload = await request.json()
        offered.append({entry["name"] for entry in payload["tools"]})
        if len(offered) == 1:
            return messages_response({"type": "tool_use", "id": "call-qaworkspace", "name": tool,
                                      "input": args}, "tool_use")
        wire_messages = json.dumps(payload["messages"])
        if correcting and len(offered) in (2, 3):
            if len(offered) == 2:
                assert "MARKET_EVIDENCE_KEY_INVALID" in wire_messages and "/workspace/evidence.json" in wire_messages
                next_args = query
            else:
                assert frozen["key"] in wire_messages
                next_args = reread
            return messages_response({"type": "tool_use", "id": f"call-qaworkspace-{len(offered)}",
                                      "name": tool, "input": next_args}, "tool_use")
        if denied:
            assert "WORKSPACE_BLIND_READ_ONLY" in wire_messages and "Use the supplied evidence" in wire_messages
        else:
            assert "qa-workspace-tool-result" in wire_messages
        return messages_response({"type": "text", "text": "fixture-complete"}, "end_turn")

    async def serve(app):
        runner = web.AppRunner(app)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        return runner, f"http://127.0.0.1:{runner.addresses[0][1]}"

    provider = web.Application()
    provider.router.add_post("/v1/messages", model)
    provider_runner, provider_url = await serve(provider)
    harness = broker_runner = None
    try:
        async with httpx.AsyncClient(trust_env=False) as client:
            broker_runner, url = await serve(broker_app(
                Destination("deepseek-official", "deepseek-v4-pro", provider_url + "/v1/messages", "/v1/messages"),
                "test-fixture", client, tools=SimpleNamespace(lock=asyncio.Lock(), call=tool_call, mcp_operations=scoped.mcp_operations)))
            plugin = tmp_path / "workspace.mjs"
            port = int(url.rsplit(":", 1)[1])
            # The production plugin calls the same handler via a private Unix socket.
            plugin.write_text((project / "workspace.mjs").read_text(encoding="utf-8").replace(
                "'@deepseek-ai/dsh-tools'", repr(tools_js.as_uri())).replace(
                "socketPath: '/workspace/model.sock'", f"hostname: '127.0.0.1', port: {port}"), encoding="utf-8")
            env = {key: value for key, value in os.environ.items() if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"}}
            patch = tmp_path / "quantagent.patch.yml"
            shutil.copyfile(project / "model-budget.mjs", tmp_path / "model-budget.mjs")
            mcp_bridge = tmp_path / "mcp-stdio.mjs"
            mcp_bridge.write_text((project / "mcp-stdio.mjs").read_text(encoding="utf-8").replace(
                "socketPath: '/workspace/model.sock'", f"hostname: '127.0.0.1', port: {port}"), encoding="utf-8")
            patch.write_text((project / "quantagent.patch.yml").read_text(encoding="utf-8").replace(
                "/opt/dsh/mcp-stdio.mjs", mcp_bridge.as_posix()).replace(
                "'@deepseek-ai/dsh-mcp-client'", repr((package_root / "@deepseek-ai/dsh-mcp-client/lib/index.js").as_uri())),
                encoding="utf-8")
            env.update(DSH_HOME=str(tmp_path / "home"), DEEPSEEK_BASE_URL=url, DEEPSEEK_API_KEY="fixture-key", QA_WORK_TOOLS="1", QA_DSH_POLICY=DSH_POLICY)
            harness = await DeepSeekHarness.start(("node", bin_path, "--profile", "sdk-minimal", "--patch",
                  str(patch)), uuid4(), cwd=tmp_path, workspace=str(tmp_path),
                  env=env, provider="deepseek-official", model="deepseek-v4-pro")
            await harness.prompt(Role.RESEARCHER, "Use your workspace search tool.")
            await harness.wait_idle(Role.RESEARCHER, timeout=25)
            events = []
            while not events or events[-1].method != "turn/end":
                events.append(await asyncio.wait_for(harness.next_event(), 5))
            results = [event.data for event in events if event.method == "tool/result"]
            assert offered and offered[0] == {"read", "qa_workspace", "qa_strategy", "qa_watch", "qa_backtest", "mcp__quantagent__qa_news", "mcp__quantagent__qa_market", "mcp__quantagent__qa_macro", "mcp__quantagent__qa_account", "mcp__quantagent__qa_factor", "mcp__quantagent__qa_strategy_library", "mcp__quantagent__qa_factor_compute"}
            if correcting:
                assert calls == [("qa_market", item) for item in (args, query, reread)]
                assert [item["failed"] for item in results] == [True, False, False]
                assert ToolRejection.matches(results[0]["text"])
                assert json.loads(results[1]["text"]) == json.loads(results[2]["text"]) == frozen
            else:
                assert calls == [(tool.removeprefix("mcp__quantagent__"), args)]
                assert len(results) == 1 and results[0]["failed"] == denied
                assert ToolRejection.matches(results[0]["text"]) == denied
    finally:
        if harness:
            await harness.close()
        if broker_runner:
            await broker_runner.cleanup()
        await provider_runner.cleanup()


@pytest.mark.integration
@pytest.mark.parametrize("protocol", ["deepseek-official", "qa-compatible"])
async def test_real_dsh_compacts_and_retries_normalized_overflow(tmp_path, protocol):
    import httpx
    from quantagent.services.dsh_sandbox import Destination, broker_app

    bin_path = os.getenv("QUANTAGENT_TEST_DSH_BIN_JS")
    if not bin_path:
        pytest.skip("Set QUANTAGENT_TEST_DSH_BIN_JS to the pinned npm DSH entrypoint.")
    patch = Path(__file__).resolve().parents[2] / "sandbox" / "dsh" / "quantagent.patch.yml"
    model = "deepseek-v4-pro" if protocol == "deepseek-official" else "context-probe"
    path = "/v1/messages" if protocol == "deepseek-official" else "/chat/completions"
    target = Destination(protocol, model, "https://fixture.invalid" + path, path)
    sent_overflow = False
    metrics, compacted = [], []

    def upstream(request):
        nonlocal sent_overflow
        raw = request.content.decode()
        if "third-turn" in raw and not sent_overflow:
            sent_overflow = True
            return httpx.Response(400, json={"error": {"code": "context_length_exceeded", "message": "provider-only-data"}})
        if "seed facts from first-turn" in raw and "second-turn" in raw and sent_overflow:
            # A summary request contains the old turn and the upstream summarization instruction.
            compacted.append(raw)
        if protocol == "deepseek-official":
            wire = messages_response({"type": "text", "text": "fixture response"}, "end_turn").body
        else:
            event = {"id": "fixture", "object": "chat.completion.chunk", "model": model, "choices": [{"index": 0,
                      "delta": {"role": "assistant", "content": "fixture response"}, "finish_reason": "stop"}]}
            wire = f"data: {json.dumps(event)}\n\ndata: [DONE]\n\n"
        return httpx.Response(200, content=wire, headers={"content-type": "text/event-stream"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
        app = broker_app(target, "fixture-key", client, on_finished=lambda report, _, outcome:
                         metrics.append((report.request_kind, report.requested_max_tokens, outcome)))
        runner = web.AppRunner(app)
        await runner.setup()
        harness = None
        try:
            await web.TCPSite(runner, "127.0.0.1", 0).start()
            port = runner.addresses[0][1]
            env = {k: v for k, v in os.environ.items() if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"}}
            env.update(DSH_HOME=str(tmp_path / "home"), QA_MODEL_ID=model, QA_DSH_POLICY=DSH_POLICY,
                       DEEPSEEK_BASE_URL=f"http://127.0.0.1:{port}", DEEPSEEK_API_KEY="fixture")
            harness = await DeepSeekHarness.start(("node", bin_path, "--profile", "sdk-minimal", "--patch", str(patch)),
                uuid4(), cwd=tmp_path, workspace=str(tmp_path), env=env, provider=protocol, model=model)
            turns = []
            for prompt in ("seed facts from first-turn", "second-turn", "third-turn"):
                await harness.prompt(Role.RESEARCHER, prompt)
                await harness.wait_idle(Role.RESEARCHER, timeout=20)
                while not harness._events.empty():
                    event = await harness.next_event()
                    if event.method == "turn/end":
                        turns.append(event.data["reason"])
            assert turns == ["completed"] * 3, (turns, metrics)
            assert sent_overflow and compacted
            assert ("compaction", 2048, "forwarded") in metrics
            assert metrics[-1] == ("regular", 32768 if protocol == "deepseek-official" else 4096, "forwarded")
        finally:
            if harness:
                await harness.close()
            await runner.cleanup()
