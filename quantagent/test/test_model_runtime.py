import uuid

from quantagent.services.model_runtime import build_model_fallback_env_payload


def test_model_group_payload_accepts_manual_fallback_rows():
    scene_id = str(uuid.uuid4())
    provider_id = str(uuid.uuid4())
    payload = {
        "name": "Manual Fallback Group",
        "description": "Primary with ordered fallback models.",
        "is_default": True,
        "bindings": [
            {
                "scene_id": scene_id,
                "provider_id": provider_id,
                "model_name": "primary-model",
            }
        ],
        "fallbacks": [
            {
                "scene_id": scene_id,
                "provider_id": provider_id,
                "model_name": "fallback-model",
                "priority": 1,
                "enabled": True,
            }
        ],
    }

    assert payload["fallbacks"][0]["priority"] == 1
    assert payload["fallbacks"][0]["model_name"] == "fallback-model"


def test_model_fallback_env_drops_incomplete_manual_candidates():
    payload = build_model_fallback_env_payload(
        [
            {
                "scene": "real_time_analysis",
                "provider": "valid",
                "base_url": "https://valid.example.test/v1",
                "api_key": "secret",
                "model": "valid-model",
                "priority": 1,
            },
            {
                "scene": "real_time_analysis",
                "provider": "no-key",
                "base_url": "https://no-key.example.test/v1",
                "api_key": "",
                "model": "bad-model",
                "priority": 2,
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

    assert payload == {
        "real_time_analysis": [
            {
                "provider": "valid",
                "base_url": "https://valid.example.test/v1",
                "api_key": "secret",
                "model": "valid-model",
            }
        ]
    }


def test_model_fallback_env_does_not_auto_fallback_when_manual_config_is_invalid():
    payload = build_model_fallback_env_payload(
        [
            {
                "scene": "real_time_analysis",
                "provider": "configured-but-missing-key",
                "base_url": "https://configured.example.test/v1",
                "api_key": "",
                "model": "fallback-model",
                "priority": 1,
            }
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

    assert payload == {}


def test_model_fallback_env_rejects_unverified_auto_candidates():
    payload = build_model_fallback_env_payload(
        [],
        auto_candidates=[
            {
                "provider": "auto",
                "base_url": "https://auto.example.test/v1",
                "api_key": "auto-secret",
                "model": "guessed-model",
            }
        ],
    )

    assert payload == {}


def test_model_fallback_env_keeps_verified_auto_candidates():
    payload = build_model_fallback_env_payload(
        [],
        auto_candidates=[
            {
                "provider": "auto",
                "base_url": "https://auto.example.test/v1",
                "api_key": "auto-secret",
                "model": "listed-model",
                "model_verified": True,
            }
        ],
    )

    assert payload["*"][0]["model"] == "listed-model"
