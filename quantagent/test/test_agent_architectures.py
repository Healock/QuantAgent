import json
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from quantagent.api.core import create_app
from quantagent.api.routers import agent_architectures
from quantagent.services.agent_architecture_manifest import ManifestError, parse_manifest

BASE = "/api/agent-architectures"
ORIGIN = "https://quant.example.test"
MANIFEST = {
    "schema_version": 1,
    "id": "cn.example.research",
    "name": "自定义行情研究",
    "version": "1.0.0",
    "kind": "research_agent",
    "runtime": {
        "type": "container",
        "image": "ghcr.io/example/research:1.0.0",
        "resources": {"cpu": "1.0", "mem": "512Mi", "max_output_bytes": 262144},
    },
    "io": {"input_schema": "quantagent.task/v1", "output_schema": "quantagent.signal/v1"},
    "limits": {"max_tokens_per_run": 60000, "max_cost_usd_per_day": 5, "max_signals_per_hour": 12},
    "review": {"contract_test": "required", "shadow_days": 14, "min_resolved_signals": 30, "max_drawdown_pct": 25},
}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("QUANTAGENT_ENV", "production")
    monkeypatch.setenv("QUANTAGENT_AUTH_DB", str(tmp_path / "auth.sqlite3"))
    monkeypatch.setenv("QUANTAGENT_PUBLIC_ORIGIN", ORIGIN)
    monkeypatch.setattr(agent_architectures, "REGISTRY_PATH", tmp_path / "registry.sqlite3")
    app = create_app()
    token = app.state.token_store.rotate()
    with TestClient(app, base_url=ORIGIN) as instance:
        yield instance, token


def login(client, token):
    assert client.post("/api/auth/login", headers={"Origin": ORIGIN}, json={"token": token}).is_success


def test_registry_contract_and_operator_boundary(client):
    browser, token = client
    identifier = MANIFEST["id"]
    address = f"{BASE}/{identifier}/1.0.0"
    original = json.dumps(MANIFEST, ensure_ascii=False, indent=2) + "\n"

    assert browser.get(BASE).status_code == 401
    assert browser.post(BASE, content=original, headers={"Origin": ORIGIN}).status_code == 401
    assert not agent_architectures.REGISTRY_PATH.exists()
    login(browser, token)
    data = browser.get(BASE).json()["data"]
    assert data["custom"] == []
    assert {item["id"]: item["status"] for item in data["builtins"]} == {
        "dsh": "adapter_verified",
        "claude-code": "not_integrated",
        "openclaw": "legacy_only",
    }
    assert browser.post(BASE, content=original, headers={"Origin": "https://unrelated.example"}).status_code == 403
    assert browser.post(BASE, content=json.dumps({**MANIFEST, "id": "dsh"})).status_code == 409
    response = browser.post(BASE, content=original, headers={"Origin": ORIGIN})
    assert response.status_code == 201
    first = response.json()["data"]
    assert first == {
        "id": identifier,
        "name": MANIFEST["name"],
        "version": "1.0.0",
        "runtime": "container",
        "status": "registered",
    }
    assert browser.post(BASE, content=original, headers={"Origin": ORIGIN}).status_code == 409
    assert browser.post(BASE, content=json.dumps({**MANIFEST, "version": "2.0.0"})).status_code == 201

    # A new application instance opens the same durable registry, with the same AuthGate.
    with TestClient(create_app(), base_url=ORIGIN) as restarted:
        login(restarted, token)
        assert restarted.get(address).json()["data"]["manifest"] == original
        assert [row["version"] for row in restarted.get(BASE).json()["data"]["custom"]] == ["1.0.0", "2.0.0"]
        assert restarted.delete(address, headers={"Origin": "https://unrelated.example"}).status_code == 403
        assert restarted.delete(address, headers={"Origin": ORIGIN}).status_code == 200
        assert restarted.get(address).status_code == 404
        assert restarted.get(f"{BASE}/{identifier}/2.0.0").is_success
        assert restarted.delete(f"{BASE}/dsh/0.2.2-rc.5").status_code == 404


def test_empty_business_fields_and_denied_capability_defaults():
    data = parse_manifest(json.dumps({**MANIFEST, "description": None}))
    assert data.capabilities.egress == []
    assert data.capabilities.tools == []
    assert data.capabilities.news == data.capabilities.memory == "none"
    assert data.runtime.env_allow == []
    assert data.runtime.resources.timeout_s == 120
    assert data.limits.max_concurrent_tasks == 2


@pytest.mark.parametrize(
    "runtime_type,entry",
    [
        ("process", "my-agent"),
        ("cli_agent", "my-agent --json"),
        ("remote_http", "https://agent.example.net/tasks"),
    ],
)
def test_runtime_forms_are_only_validated(runtime_type, entry):
    data = deepcopy(MANIFEST)
    data["entry"] = entry
    data["runtime"]["type"] = runtime_type
    del data["runtime"]["image"]
    assert parse_manifest(json.dumps(data)).runtime.type == runtime_type


@pytest.mark.parametrize(
    "path,value,expected",
    [
        (("schema_version",), True, "schema_version"),
        (("status",), "active", "未定义"),
        (("kind",), "executor", "kind"),
        (("io", "output_schema"), "quantagent.signal/v2", "io.output_schema"),
        (("runtime", "resources", "cpu"), "0.0", "runtime.resources.cpu"),
        (("runtime", "resources", "mem"), "unlimited", "runtime.resources.mem"),
        (("runtime", "env_allow"), ["KEY=secret-never-echo"], "runtime.env_allow.0"),
        (("runtime", "image"), None, "runtime.image"),
        (("runtime", "resources"), None, "runtime.resources"),
        (("limits", "max_cost_usd_per_day"), -1, "limits.max_cost_usd_per_day"),
        (("limits", "max_concurrent_tasks"), None, "limits.max_concurrent_tasks"),
        (("review", "contract_test"), "optional", "review.contract_test"),
        (("review", "shadow_days"), 0, "review.shadow_days"),
    ],
)
def test_invalid_contract_never_echoes_input(path, value, expected):
    manifest = deepcopy(MANIFEST)
    target = manifest
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(ManifestError) as error:
        parse_manifest(json.dumps(manifest))
    assert expected in str(error.value)
    assert "secret-never-echo" not in str(error.value)


@pytest.mark.parametrize(
    "source",
    [
        "id: a\nid: b",
        "key: &a [1]\nother: *a",
        "key: !!python/object:object {}",
        "{{} : 1}",
        "---\n{}\n---\n{}",
        "[" * 14 + "]" * 14,
    ],
)
def test_yaml_parser_rejects_ambiguous_or_unsafe_shapes(source):
    with pytest.raises(ManifestError):
        parse_manifest(source)


def test_registration_bounds_content(client):
    browser, token = client
    login(browser, token)
    assert browser.post(BASE, content=(b"a" * 16384 for _ in range(3))).status_code == 413
    assert browser.post(BASE, content=b"\xff").status_code == 422
    assert browser.post(BASE, content="runtime: [").status_code == 422
    assert browser.get(BASE).json()["data"]["custom"] == []
