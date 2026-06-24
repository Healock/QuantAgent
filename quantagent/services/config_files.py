from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from quantagent.services.openclaw_workspace import normalize_persona_config


DATA_DIR = Path(os.getcwd()) / "data"
BOT_CONFIG_DIR = DATA_DIR / "bots"
QUANTAGENT_CONFIG_PATH = DATA_DIR / "quantagent.json"
logger = logging.getLogger(__name__)


class ConfigFileReadError(RuntimeError):
    pass


def default_bot_runtime_config() -> dict[str, Any]:
    return {
        "openclaw_enabled": False,
        "openclaw_command": "openclaw",
        "openclaw_agent_id": "",
    }


def normalize_bot_runtime_config(value: dict[str, Any] | None) -> dict[str, Any]:
    config = default_bot_runtime_config()
    if isinstance(value, dict):
        config.update(value)
    config["openclaw_enabled"] = bool(config.get("openclaw_enabled"))
    config["openclaw_command"] = str(config.get("openclaw_command") or "openclaw").strip() or "openclaw"
    config["openclaw_agent_id"] = str(config.get("openclaw_agent_id") or "").strip()
    return config


def bot_config_path(bot_id: str) -> Path:
    return BOT_CONFIG_DIR / f"{bot_id}.json"


def read_json_file(path: Path, default: dict[str, Any] | None = None) -> dict[str, Any]:
    if not path.exists():
        return dict(default or {})
    try:
        with path.open("r", encoding="utf-8") as handle:
            value = json.load(handle)
        return value if isinstance(value, dict) else dict(default or {})
    except json.JSONDecodeError as exc:
        logger.error("Config JSON parse failed: %s", path)
        raise ConfigFileReadError(f"Invalid JSON config file: {path}") from exc
    except OSError as exc:
        logger.error("Config file read failed: %s", path)
        raise ConfigFileReadError(f"Cannot read config file: {path}") from exc


def write_json_file(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    backup_path = path.with_suffix(f"{path.suffix}.bak")
    if path.exists():
        try:
            path.replace(backup_path)
        except OSError:
            logger.warning("Failed to rotate config backup for %s", path, exc_info=True)
    tmp_path = path.with_suffix(f"{path.suffix}.tmp")
    with tmp_path.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
    tmp_path.replace(path)


def read_bot_file_config(bot_id: str) -> dict[str, Any]:
    config = read_json_file(
        bot_config_path(bot_id),
        {"runtime_config": default_bot_runtime_config(), "persona_config": normalize_persona_config(None)},
    )
    config["runtime_config"] = normalize_bot_runtime_config(config.get("runtime_config"))
    config["persona_config"] = normalize_persona_config(config.get("persona_config"))
    return config


def write_bot_file_config(bot_id: str, data: dict[str, Any]) -> dict[str, Any]:
    current = read_bot_file_config(bot_id)
    current.update(data)
    current["runtime_config"] = normalize_bot_runtime_config(current.get("runtime_config"))
    current["persona_config"] = normalize_persona_config(current.get("persona_config"))
    current["bot_id"] = str(bot_id)
    current["updated_at"] = datetime.now(timezone.utc).isoformat()
    write_json_file(bot_config_path(bot_id), current)
    return current


def write_quantagent_config(data: dict[str, Any]) -> dict[str, Any]:
    current = read_json_file(QUANTAGENT_CONFIG_PATH, {})
    current.update(data)
    current["updated_at"] = datetime.now(timezone.utc).isoformat()
    write_json_file(QUANTAGENT_CONFIG_PATH, current)
    return current


def read_quantagent_config() -> dict[str, Any]:
    return read_json_file(QUANTAGENT_CONFIG_PATH, {})
