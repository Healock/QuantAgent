import pytest

from quantagent.api.core import api_cors_settings, create_app
from quantagent.services import secret_box


def test_production_requires_explicit_secret_key(monkeypatch):
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("JWT_SECRET", raising=False)
    monkeypatch.setenv("QUANTAGENT_ENV", "production")

    with pytest.raises(RuntimeError, match="ENCRYPTION_KEY"):
        secret_box.ensure_secret_key_ready()


def test_plaintext_secret_rejected_in_production(monkeypatch):
    monkeypatch.setenv("ENCRYPTION_KEY", "test-key")
    monkeypatch.setenv("QUANTAGENT_ENV", "production")

    with pytest.raises(ValueError, match="Plaintext"):
        secret_box.decrypt_secret("plain-api-key")


def test_cors_settings_do_not_pair_wildcard_with_credentials(monkeypatch):
    monkeypatch.delenv("QUANTAGENT_CORS_ORIGINS", raising=False)

    settings = api_cors_settings()

    assert settings["allow_origins"] != ["*"]
    assert settings["allow_credentials"] is False


def test_unknown_api_route_returns_404():
    from fastapi.testclient import TestClient

    client = TestClient(create_app())

    response = client.get("/api/does-not-exist")

    assert response.status_code == 404


def test_admin_token_protects_api_writes_when_configured(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("QUANTAGENT_ADMIN_TOKEN", "admin-secret")
    client = TestClient(create_app())

    rejected = client.post("/api/does-not-exist")
    accepted = client.post("/api/does-not-exist", headers={"X-QuantAgent-Admin-Token": "admin-secret"})

    assert rejected.status_code == 401
    assert accepted.status_code != 401


async def test_legacy_bridge_can_stay_off_during_cutover(monkeypatch):
    from quantagent.core.result_bridge import ResultBridge

    async def unexpected_drain():
        pytest.fail("Disabled result bridge must not drain legacy queues")

    bridge = ResultBridge()
    monkeypatch.setenv("QUANTAGENT_RESULT_BRIDGE_ENABLED", "false")
    monkeypatch.setattr(bridge, "_drain_once", unexpected_drain)

    await bridge.run()
