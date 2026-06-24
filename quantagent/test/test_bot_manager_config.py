from quantagent.core.bot_manager import sandbox_runtime_settings


def test_sandbox_runtime_settings_are_configurable(monkeypatch):
    monkeypatch.setenv("QUANTAGENT_SANDBOX_IMAGE", "registry.local/quantagent-sandbox:2026-06-09")
    monkeypatch.setenv("QUANTAGENT_SANDBOX_NETWORK", "custom_quantagent")
    monkeypatch.setenv("QUANTAGENT_HOST_ROOT", "/srv/quantagent")
    monkeypatch.setenv("QUANTAGENT_SANDBOX_STATE_DIR_MODE", "0750")

    settings = sandbox_runtime_settings()

    assert settings["image"] == "registry.local/quantagent-sandbox:2026-06-09"
    assert settings["network"] == "custom_quantagent"
    assert settings["host_root"] == "/srv/quantagent"
    assert settings["state_dir_mode"] == 0o750
