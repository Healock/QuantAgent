from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from quantagent.api.core import create_app
from quantagent.api.routers import config
from quantagent.core.logger import LogBroadcaster
from quantagent.services import config_files
from quantagent.services.display_time import get_display_timezone


def test_display_timezone_is_validated_and_persisted(monkeypatch, tmp_path):
    monkeypatch.setattr(config_files, "QUANTAGENT_CONFIG_PATH", tmp_path / "quantagent.json")
    monkeypatch.setattr(config, "ENV_FILE_PATH", str(tmp_path / ".env"))
    monkeypatch.setenv("QUANTAGENT_TOKEN_LOGIN", "false")
    monkeypatch.delenv("QUANTAGENT_ENV", raising=False)
    monkeypatch.setenv("QUANTAGENT_DISPLAY_TIMEZONE", "UTC")
    path = "/api/sys/config/display"
    with TestClient(create_app()) as client:
        assert client.get(path).json()["data"]["display_timezone"] == "UTC"
        assert client.put(path, json={"display_timezone": "Pacific/Auckland"}).status_code == 200
        for invalid in ("", "Not/A_Zone", "/etc/localtime", "posix/Asia/Shanghai"):
            assert client.put(path, json={"display_timezone": invalid}).status_code == 422
        assert client.put("/api/sys/config/basic", json={"QUANTAGENT_DISPLAY_TIMEZONE": "Not/A_Zone"}).status_code == 422
    assert get_display_timezone() == "Pacific/Auckland"
    with TestClient(create_app()) as client:
        result = client.get(path).json()["data"]
        assert result["display_timezone"] == "Pacific/Auckland"
        assert "Pacific/Auckland" in result["timezone_options"]
    assert not (tmp_path / ".env").exists()


def test_log_timestamp_identifies_an_absolute_utc_instant():
    log = LogBroadcaster().ingest("INFO", "test", "message")
    assert datetime.fromisoformat(log["time"]).utcoffset() == timedelta(0)
