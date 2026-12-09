import json
from uuid import uuid4

import httpx
import pytest
from aiohttp.test_utils import TestClient, TestServer
from fastapi import FastAPI
from pydantic import ValidationError

from quantagent.api.routers.config import router
from quantagent.services import config_files
from quantagent.services.agent_runtime_config import (
    AgentRuntimeConfig, ContextPolicy, MemoryPolicy, ModelRunBudget, StageBudget, bounded_memory,
)
from quantagent.services.dsh_sandbox import CONTEXT_ERROR, FINAL_INSTRUCTION, Destination, broker_app


def test_runtime_validation_and_model_selection():
    with pytest.raises(ValidationError):
        ContextPolicy(model_window=16_384)
    with pytest.raises(ValidationError):
        ContextPolicy(compact_at_percent=60, retain_percent=80)
    with pytest.raises(ValidationError):
        ContextPolicy(summary_tokens=8192)
    with pytest.raises(ValidationError):
        StageBudget(calls=1, token_budget=8192, seconds=60, final_seconds=60)
    provider = str(uuid4())
    config = AgentRuntimeConfig.model_validate({"models": [{"provider_id": provider, "model": "models/test-model",
                                                           "model_window": 128_000, "context_window": 100_000}]})
    assert config.for_model(provider, "test-model", "google", 4096).context_window == 100_000
    assert config.for_model(str(uuid4()), "test-model", "google", 4096).model_window is None
    assert config.for_model(provider, "deepseek-flash", "deepseek-official", 32768).context_window == 1_048_576
    with pytest.raises(ValidationError):
        AgentRuntimeConfig.model_validate({"models": [item.model_dump() for item in config.models] * 2})


async def test_runtime_settings_round_trip_without_changing_active_snapshot(monkeypatch, tmp_path):
    monkeypatch.setattr(config_files, "QUANTAGENT_CONFIG_PATH", tmp_path / "quantagent.json")
    config_files.write_quantagent_config({"display": {"display_timezone": "UTC"}})
    app = FastAPI()
    app.include_router(router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://settings") as client:
        initial = (await client.get("/agent-runtime")).json()["data"]
        active = AgentRuntimeConfig.model_validate(initial)
        assert initial["research"]["calls"] == 60
        initial["research"]["calls"] = 90
        assert (await client.put("/agent-runtime", json=initial)).status_code == 200
        assert (await client.get("/agent-runtime")).json()["data"]["research"]["calls"] == 90
        assert active.research.calls == 60
        initial["fallback"]["summary_tokens"] = 65536
        assert (await client.put("/agent-runtime", json=initial)).status_code == 422
        assert config_files.read_quantagent_config()["display"] == {"display_timezone": "UTC"}
        assert config_files.read_quantagent_config()["agent_runtime"]["fallback"]["summary_tokens"] == 2048


def test_memory_and_time_token_reserve():
    records = [{"text": "最新"}, {"text": "最近旧消息" * 100}, {"text": "旧资料"}]
    assert bounded_memory(records, MemoryPolicy(estimated_tokens=60), char_limit=60) == [records[0], records[2]]
    assert bounded_memory(records, MemoryPolicy(estimated_tokens=0), char_limit=1000) == []
    config = StageBudget(calls=60, token_budget=10_000, seconds=90, final_seconds=20)
    runtime = ModelRunBudget(config, 1024)
    assert runtime.reserve_reason() is None
    runtime.accounted_tokens = 6000
    assert runtime.reserve_reason(2000) == "tokens"
    runtime.started -= 75
    assert runtime.reserve_reason() == "time"


@pytest.mark.parametrize("protocol", ["deepseek-official", "qa-compatible", "google"])
async def test_model_run_reserves_exactly_one_tool_free_request(protocol):
    target = Destination(protocol, "model", "https://model.invalid/model", "/model")
    budget = ModelRunBudget(StageBudget(calls=2, token_budget=200_000, seconds=90), 4096)
    observed, reasons, metrics = [], [], []
    body = {"stream": True, "model": "model", "max_tokens": 100, "messages": [{"role": "user", "content": "read"}]}
    if protocol == "deepseek-official":
        body["tools"] = [{"name": "read", "input_schema": {"type": "object"}}]
    elif protocol == "qa-compatible":
        body["tools"] = [{"type": "function", "function": {"name": "read"}}]
    else:
        body = {"generationConfig": {"maxOutputTokens": 100}, "contents": [{"role": "user", "parts": [{"text": "read"}]}],
                "tools": [{"functionDeclarations": [{"name": "read"}]}]}

    async def on_final(reason):
        reasons.append(reason)

    def upstream(request):
        observed.append(json.loads(request.content))
        assert "x-qa-model-purpose" not in request.headers
        return httpx.Response(200, text="data: {}\n\n", headers={"content-type": "text/event-stream"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
        app = broker_app(target, "test-key", client, runtime=budget, on_final=on_final,
                         on_finished=lambda metric, *_: metrics.append(metric))
        async with TestClient(TestServer(app)) as broker:
            for headers in ({}, {"x-qa-model-purpose": "compaction"}):
                response = await broker.post(target.path, json=body, headers=headers)
                assert response.status == 200
                await response.read()
            response = await broker.post(target.path, json=body, headers={"x-qa-model-purpose": "compaction"})
            assert response.status == 400 and not budget.final_used
            response = await broker.post(target.path, json=body)
            assert response.status == 200
            await response.read()
            assert (await broker.post(target.path, json=body)).status == 400

    assert observed[:2] == [body, body]
    assert len(observed) == 3 and FINAL_INSTRUCTION in json.dumps(observed[2])
    assert observed[2]["tools"] == body["tools"]
    if protocol == "google":
        assert observed[2]["toolConfig"]["functionCallingConfig"]["mode"] == "NONE"
    else:
        assert observed[2]["tool_choice"] == ({"type": "none"} if protocol == "deepseek-official" else "none")
    assert reasons == ["calls"]
    assert [item.request_kind for item in metrics] == ["regular", "compaction", "final"]
    assert [item.regular_calls for item in metrics] == [1, 2, 2]


async def test_model_context_overflow_is_normalized_without_leaking_upstream_text():
    target = Destination("qa-compatible", "model", "https://model.invalid/model", "/model")
    outcome = []
    body = {"stream": True, "model": "model", "max_tokens": 100}
    upstream = httpx.MockTransport(lambda _: httpx.Response(400, json={"error": {
        "code": "context_length_exceeded", "message": "arbitrary upstream body that must not be relayed"}}))
    async with httpx.AsyncClient(transport=upstream) as client:
        async with TestClient(TestServer(broker_app(target, "test-key", client, outcome.append))) as broker:
            response = await broker.post(target.path, json=body)
            assert response.status == 400
            assert (await response.json())["error"]["message"] == CONTEXT_ERROR
    assert outcome == ["DSH_MODEL_CONTEXT_OVERFLOW"]
