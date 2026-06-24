from quantclaw.core.bot_manager import sandbox_runtime_settings


def test_sandbox_runtime_settings_are_configurable(monkeypatch):
    monkeypatch.setenv("QUANTCLAW_SANDBOX_IMAGE", "registry.local/quantclaw-sandbox:2026-06-09")
    monkeypatch.setenv("QUANTCLAW_SANDBOX_NETWORK", "custom_quantclaw")
    monkeypatch.setenv("QUANTCLAW_HOST_ROOT", "/srv/quantclaw")
    monkeypatch.setenv("QUANTCLAW_SANDBOX_STATE_DIR_MODE", "0750")

    settings = sandbox_runtime_settings()

    assert settings["image"] == "registry.local/quantclaw-sandbox:2026-06-09"
    assert settings["network"] == "custom_quantclaw"
    assert settings["host_root"] == "/srv/quantclaw"
    assert settings["state_dir_mode"] == 0o750
