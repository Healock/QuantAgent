from sandbox.runner import normalize_usage


def test_normalize_usage_reads_input_output_tokens():
    usage = normalize_usage(
        {
            "input_tokens": 11,
            "output_tokens": 7,
            "total_tokens": 18,
            "cost": {"usd": 0.0123},
            "model": "openclaw-test",
        },
        "transcript_usage",
        {"sessionId": "session-1"},
    )

    assert usage is not None
    assert usage["session_id"] == "session-1"
    assert usage["model"] == "openclaw-test"
    assert usage["input_tokens"] == 11
    assert usage["output_tokens"] == 7
    assert usage["total_tokens"] == 18
    assert usage["cost_usd"] == 0.0123


def test_normalize_usage_reads_prompt_completion_and_cache_tokens():
    usage = normalize_usage(
        {
            "prompt_tokens": 20,
            "completion_tokens": 5,
            "cacheRead": 3,
            "cacheWrite": 2,
        },
        "session_response_usage",
        {"key": "session-key", "modelLabel": "provider/model"},
    )

    assert usage is not None
    assert usage["session_key"] == "session-key"
    assert usage["model"] == "provider/model"
    assert usage["input_tokens"] == 20
    assert usage["output_tokens"] == 5
    assert usage["cache_read_tokens"] == 3
    assert usage["cache_write_tokens"] == 2
    assert usage["total_tokens"] == 30
    assert usage["cost_usd"] is None
