from sandbox.runner import (
    ASYNC_TASK_TYPES,
    build_agent_tool_feedback_instruction,
    build_chat_instruction,
    compact_openclaw_event_payload,
    fallback_candidates_for_scene,
    extract_agent_tool_code_request,
    openclaw_error_chat_response,
    parse_openai_compatible_response,
    should_try_model_fallback,
)
from quantagent.services.model_runtime import build_model_fallback_env_payload


def test_chat_instruction_allows_agent_tool_code_request():
    instruction = build_chat_instruction()

    assert "agent_tool_code_request" in instruction
    assert "from quantagent.agent import market" in instruction
    assert "from quantagent.agent import data, news, portfolio, report" in instruction
    assert "market.analyze_trend" in instruction
    assert "Tool manifest" in instruction
    assert "Tool selection guide" in instruction
    assert "infer the user's analysis intent" in instruction
    assert "prefer the most semantically specific analysis tool" in instruction
    assert "Evidence response structure" in instruction
    assert "Tool facts" in instruction
    assert "Model inference" in instruction
    assert "Trading plan" in instruction
    assert "Missing evidence" in instruction
    assert "YTD" in instruction
    assert "Raw candles may be loaded inside Agent tool code" in instruction
    assert "do not paste raw candle arrays" in instruction
    assert "Do not request direct order execution" in instruction
    assert "Asia/Shanghai" in instruction
    assert "prefer 5m or 15m" in instruction


def test_chat_tasks_are_processed_serially_to_avoid_openclaw_config_conflicts():
    assert "chat" not in ASYNC_TASK_TYPES
    assert "strategy_authoring_request" in ASYNC_TASK_TYPES


def test_chat_instruction_uses_configured_display_timezone(monkeypatch):
    monkeypatch.setenv("QUANTAGENT_DISPLAY_TIMEZONE", "UTC")

    instruction = build_chat_instruction()

    assert "current user display timezone is UTC" in instruction


def test_extract_agent_tool_code_request_accepts_python_code():
    result = {
        "type": "agent_tool_code_request",
        "reason": "Need daily candles.",
        "code": "from quantagent.agent import market\nprint(market.snapshot(timeframe='1d'))",
    }

    request = extract_agent_tool_code_request(result)

    assert request["reason"] == "Need daily candles."
    assert "market.snapshot" in request["code"]


def test_extract_agent_tool_code_request_rejects_missing_code():
    assert extract_agent_tool_code_request({"type": "agent_tool_code_request"}) is None
    assert extract_agent_tool_code_request({"type": "chat_response", "message": "hello"}) is None


def test_agent_tool_feedback_instruction_requires_final_chat_response():
    instruction = build_agent_tool_feedback_instruction()

    assert "chat_response" in instruction
    assert "tool result" in instruction.lower()
    assert "do not invent" in instruction.lower()
    assert "analysis_status" in instruction
    assert "Tool facts" in instruction
    assert "Model inference" in instruction
    assert "Missing evidence" in instruction


def test_openclaw_error_chat_response_surfaces_rate_limit_reason():
    result = {
        "error": "OpenClaw chat failed.",
        "model_ref": "google/gemini-3.5-flash",
        "stderr": "Google Generative AI API error (429): Your project has exceeded its monthly spending cap. [code=RESOURCE_EXHAUSTED]",
        "returncode": 1,
    }

    response = openclaw_error_chat_response(result)

    assert response["type"] == "chat_response"
    assert "OpenClaw 调用失败" in response["message"]
    assert "monthly spending cap" in response["message"]
    assert response["observations"]["error_type"] == "rate_limit"


def test_retryable_openclaw_errors_trigger_model_fallback():
    assert should_try_model_fallback({"error": "OpenClaw chat failed.", "stderr": "429 RESOURCE_EXHAUSTED"})
    assert should_try_model_fallback({"error": "OpenClaw chat failed.", "stderr": "503 service unavailable"})
    assert should_try_model_fallback({"error": "OpenClaw chat timed out after 120s."})
    assert should_try_model_fallback({"error": "OpenClaw model selection failed.", "stderr": "model not found"})
    assert should_try_model_fallback({"error": "OpenClaw model selection failed.", "stderr": "ConfigMutationConflictError: config changed since last load"})


def test_fallback_candidates_are_scene_scoped(monkeypatch):
    monkeypatch.setenv(
        "QUANTAGENT_MODEL_FALLBACKS",
        '{"real_time_analysis":[{"provider":"laozhang","base_url":"https://api.example.test/v1","model":"gemini-3.5-flash","api_key":"secret"}]}',
    )

    candidates = fallback_candidates_for_scene("real_time_analysis")

    assert candidates[0]["provider"] == "laozhang"
    assert candidates[0]["model"] == "gemini-3.5-flash"
    assert fallback_candidates_for_scene("strategy_research") == []


def test_parse_openai_compatible_response_extracts_json_content():
    body = {
        "choices": [
            {
                "message": {
                    "content": '{"type":"chat_response","message":"ok","observations":{"source":"fallback"}}'
                }
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }

    parsed = parse_openai_compatible_response(body)

    assert parsed["type"] == "chat_response"
    assert parsed["message"] == "ok"
    assert parsed["_openclaw_meta"]["provider_path"] == "openai_compatible_fallback"


def test_compact_openclaw_payload_preserves_fallback_meta():
    compact = compact_openclaw_event_payload(
        {
            "type": "chat_response",
            "message": "ok",
            "_openclaw_meta": {
                "provider_path": "openai_compatible_fallback",
                "provider": "laozhang",
                "model": "gemini-3.5-flash",
                "model_ref": "laozhang/gemini-3.5-flash",
                "fallback_used": True,
            },
        }
    )

    assert compact["_openclaw_meta_summary"]["fallback_used"] is True
    assert compact["_openclaw_meta_summary"]["provider"] == "laozhang"
    assert compact["_openclaw_meta_summary"]["model"] == "gemini-3.5-flash"


def test_manual_model_fallback_payload_is_scene_scoped_and_ordered():
    payload = build_model_fallback_env_payload(
        [
            {
                "scene": "real_time_analysis",
                "provider": "backup-b",
                "base_url": "https://b.example.test/v1",
                "api_key": "secret-b",
                "model": "model-b",
                "priority": 20,
            },
            {
                "scene": "real_time_analysis",
                "provider": "backup-a",
                "base_url": "https://a.example.test/v1",
                "api_key": "secret-a",
                "model": "model-a",
                "priority": 10,
            },
            {
                "scene": "strategy_research",
                "provider": "missing-key",
                "base_url": "https://missing.example.test/v1",
                "api_key": "",
                "model": "model-c",
                "priority": 1,
            },
        ],
        auto_candidates=[
            {
                "provider": "auto",
                "base_url": "https://auto.example.test/v1",
                "api_key": "auto-secret",
                "model": "auto-model",
            }
        ],
    )

    assert list(payload) == ["real_time_analysis"]
    assert [item["provider"] for item in payload["real_time_analysis"]] == ["backup-a", "backup-b"]
    assert payload["real_time_analysis"][0]["model"] == "model-a"


def test_auto_model_fallback_is_only_used_when_no_manual_rows_exist():
    payload = build_model_fallback_env_payload(
        [],
        auto_candidates=[
            {
                "provider": "auto",
                "base_url": "https://auto.example.test/v1",
                "api_key": "auto-secret",
                "model": "auto-model",
                "model_verified": True,
            }
        ],
    )

    assert payload == {
        "*": [
            {
                "provider": "auto",
                "base_url": "https://auto.example.test/v1",
                "api_key": "auto-secret",
                "model": "auto-model",
            }
        ]
    }
