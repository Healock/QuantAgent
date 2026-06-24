import json

import sandbox.runner as runner


def test_strategy_generation_blocks_when_openclaw_is_disabled(monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "USE_OPENCLAW", False)
    monkeypatch.setattr(runner, "OPENCLAW_STATE_DIR", tmp_path)

    result = runner.handle_strategy_generation_request(
        {
            "payload": {
                "request_id": "request-1",
                "bot": {"allowed_symbols": ["ETH_USDT"], "risk_config": {"default_leverage": 2}},
            }
        }
    )

    assert result["type"] == "strategy_authoring_blocked"
    assert result["reason"] == "OPENCLAW_DISABLED"
    assert not (tmp_path / "strategies" / "request-1" / "strategy.py").exists()


def test_openclaw_tick_does_not_emit_mock_trade_signal(monkeypatch):
    events: list[tuple[str, dict]] = []

    class FakeRedisClient:
        def close(self):
            return None

    monkeypatch.setattr(runner, "USE_OPENCLAW", True)
    monkeypatch.setattr(runner.redis, "from_url", lambda *args, **kwargs: FakeRedisClient())
    monkeypatch.setattr(runner, "publish", lambda _client, event_type, payload: events.append((event_type, payload)))
    monkeypatch.setattr(runner, "publish_new_openclaw_usage", lambda _client: None)
    runner._price_history.clear()

    runner.process_task(
        json.dumps(
            {
                "type": "tick",
                "payload": {
                    "symbol": "ETH_USDT",
                    "price": 2500,
                    "context": {"trigger": {"action_hint": "BUY", "reason": "unit test trigger"}},
                },
            }
        )
    )

    signals = [payload for event_type, payload in events if event_type == "signal"]
    assert signals
    assert signals[-1]["action"] == "HOLD"
    assert signals[-1]["decision_source"] == "system_blocked"
    assert signals[-1].get("mock_generated") is not True
