from pathlib import Path

import pytest

from quantagent.services.config_files import ConfigFileReadError, read_json_file, write_json_file


def test_missing_json_config_returns_default(tmp_path: Path):
    assert read_json_file(tmp_path / "missing.json", {"ok": True}) == {"ok": True}


def test_invalid_json_config_raises_instead_of_silent_default(tmp_path: Path):
    path = tmp_path / "bot.json"
    path.write_text("{not-valid-json", encoding="utf-8")

    with pytest.raises(ConfigFileReadError):
        read_json_file(path, {"openclaw_enabled": False})


def test_write_json_file_keeps_backup_of_previous_config(tmp_path: Path):
    path = tmp_path / "bot.json"
    write_json_file(path, {"version": 1})
    write_json_file(path, {"version": 2})

    assert path.read_text(encoding="utf-8")
    assert path.with_suffix(".json.bak").exists()
