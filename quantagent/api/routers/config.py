import os
from typing import Any

import ccxt
import dotenv
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from quantagent.services.agent_runtime_config import AgentRuntimeConfig, load_runtime_config
from quantagent.services.mock_market import DEFAULT_MOCK_SCENARIO, serialize_mock_scenarios
from quantagent.services.config_files import write_quantagent_config
from quantagent.services.display_time import get_display_timezone, valid_display_timezone

router = APIRouter()

ENV_FILE_PATH = os.path.join(os.getcwd(), ".env")


class BasicEnvSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE_PATH, extra="ignore")

    DATABASE_URL: str = Field(
        "postgres://quantagent:quantagent_secret@localhost:7532/quantagent_db",
        title="Database URL",
        description="PostgreSQL connection string.",
        json_schema_extra={"is_secret": True},
    )
    REDIS_URL: str = Field("redis://localhost:6379/0", title="Redis URL", description="Redis connection string.")
    JWT_SECRET: str = Field(
        "generate_a_strong_random_secret_here",
        title="JWT secret",
        description="Secret used to sign access tokens.",
        json_schema_extra={"is_secret": True},
    )
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(1440, title="Access token minutes", description="Access token lifetime.")
    OPENCLAW_API_KEY: str = Field(
        "",
        title="OpenClaw API Key",
        description="Optional OpenClaw API key.",
        json_schema_extra={"is_secret": True},
    )
    OPENCLAW_BASE_URL: str = Field("https://api.openclaw.ai/v1", title="OpenClaw Base URL", description="OpenClaw API base URL.")
    QUANTAGENT_USE_OPENCLAW: bool = Field(False, title="Enable Bot OpenClaw", description="Run Bot strategy work through OpenClaw sandbox.")
    OPENCLAW_COMMAND: str = Field("openclaw", title="OpenClaw command", description="Command used inside sandbox.")
    OPENCLAW_AGENT_ID: str = Field("", title="OpenClaw Agent ID", description="Optional existing OpenClaw agent id.")
    GEMINI_API_KEY: str = Field(
        "",
        title="Gemini API Key",
        description="Optional Gemini API key for OpenClaw onboarding.",
        json_schema_extra={"is_secret": True},
    )
    DEBUG_MODE: bool = Field(False, title="Debug mode", description="Enable verbose runtime logs.")
    GLOBAL_MAX_LEVERAGE: int = Field(125, title="Global max leverage", description="Global hard cap for leverage.")
    FORCE_PAPER_TRADE: bool = Field(True, title="Force paper trade", description="Block live execution paths.")
    EMERGENCY_STOP: bool = Field(True, title="Emergency stop", description="Reject all new live orders while enabled.")
    SUPER_USERS: str = Field("admin,healock", title="Super users", description="Comma-separated admin user ids.")
    QUANTAGENT_DISPLAY_TIMEZONE: str = Field(
        "Asia/Shanghai",
        title="Display timezone",
        description="Timezone used by charts, tooltips, Bot runtime intervals, and user-facing timestamps.",
    )


class MarketEnvSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE_PATH, extra="ignore")

    QUANTAGENT_MARKET_PROVIDER: str = Field("ccxt", title="Market provider", description="Market data provider: ccxt or mock.")
    QUANTAGENT_MARKET_EXCHANGE: str = Field("okx", title="Market exchange", description="CCXT exchange id.")
    QUANTAGENT_MARKET_TIMEFRAME: str = Field("1h", title="Default timeframe", description="OHLCV timeframe.")
    QUANTAGENT_MARKET_POLL_SECONDS: int = Field(20, title="Poll seconds", description="Polling interval in seconds.")
    QUANTAGENT_MARKET_CANDLE_LIMIT: int = Field(120, title="Candle limit", description="Candles fetched per poll.")
    QUANTAGENT_MOCK_SCENARIO: str = Field(DEFAULT_MOCK_SCENARIO, title="Mock scenario", description="Deterministic mock market scenario.")
    QUANTAGENT_MOCK_SYMBOL: str = Field("ETH_USDT", title="Mock symbol", description="Default mock symbol.")
    QUANTAGENT_MOCK_SEED: int = Field(42, title="Mock seed", description="Seed for deterministic mock candles.")
    QUANTAGENT_MARKET_API_KEY: str = Field(
        "",
        title="Market API key",
        description="Optional authenticated market data API key.",
        json_schema_extra={"is_secret": True},
    )
    QUANTAGENT_MARKET_API_SECRET: str = Field(
        "",
        title="Market API secret",
        description="Optional authenticated market data API secret.",
        json_schema_extra={"is_secret": True},
    )
    QUANTAGENT_MARKET_API_PASSPHRASE: str = Field(
        "",
        title="Market API passphrase",
        description="Optional exchange API passphrase.",
        json_schema_extra={"is_secret": True},
    )


class OpenClawRuntimePayload(BaseModel):
    QUANTAGENT_USE_OPENCLAW: bool = False
    OPENCLAW_COMMAND: str = "openclaw"
    OPENCLAW_AGENT_ID: str = ""
    GEMINI_API_KEY: str = ""


class DisplayConfigPayload(BaseModel):
    display_timezone: str = Field(min_length=1, max_length=100)


MARKET_CONFIG_KEYS = set(MarketEnvSettings.model_fields.keys())
MARKET_PROVIDER_OPTIONS = ["ccxt", "mock"]
MARKET_EXCHANGE_OPTIONS = sorted(set(getattr(ccxt, "exchanges", []) or ["okx", "gate", "bybit", "kucoin"]))
MARKET_TIMEFRAME_OPTIONS = ["1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "12h", "1d"]
MOCK_SCENARIO_OPTIONS = [item["id"] for item in serialize_mock_scenarios()]
DISPLAY_TIMEZONE_OPTIONS = ["Asia/Shanghai", "UTC", "Asia/Hong_Kong", "Asia/Tokyo", "America/New_York", "Europe/London"]


def _settings_to_schema(
    settings: BaseSettings,
    overrides: dict[str, Any] | None = None,
    options: dict[str, list[str]] | None = None,
) -> list[dict[str, Any]]:
    result = []
    overrides = overrides or {}
    options = options or {}
    for key, field in settings.model_fields.items():
        value = overrides.get(key, getattr(settings, key))
        field_type = "str"
        if field.annotation is bool:
            field_type = "bool"
        elif field.annotation is int:
            field_type = "int"
        elif key == "SUPER_USERS":
            field_type = "list"
            value = [item.strip() for item in str(value).split(",") if item.strip()]

        is_secret = bool(field.json_schema_extra.get("is_secret", False)) if field.json_schema_extra else False
        result.append(
            {
                "key": key,
                "title": field.title or key,
                "desc": field.description or "",
                "type": field_type,
                "value": "********" if is_secret and value else value,
                "isSecret": is_secret,
                "options": options.get(key),
            }
        )
    return result


def _ensure_env_file() -> None:
    if not os.path.exists(ENV_FILE_PATH):
        open(ENV_FILE_PATH, "w", encoding="utf-8").close()


def _set_env_value(key: str, value: str) -> None:
    _ensure_env_file()
    lines: list[str] = []
    found = False
    with open(ENV_FILE_PATH, "r", encoding="utf-8") as file:
        for raw_line in file.readlines():
            if raw_line.startswith(f"{key}="):
                lines.append(f"{key}={value}\n")
                found = True
            else:
                lines.append(raw_line)
    if not found:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] = f"{lines[-1]}\n"
        lines.append(f"{key}={value}\n")
    with open(ENV_FILE_PATH, "w", encoding="utf-8") as file:
        file.writelines(lines)


def _file_env_values() -> dict[str, Any]:
    return {key: value for key, value in dotenv.dotenv_values(ENV_FILE_PATH).items() if value is not None}


def _market_runtime_values() -> dict[str, Any]:
    defaults = MarketEnvSettings()
    file_values = _file_env_values()
    values: dict[str, Any] = {}
    for key, field in MarketEnvSettings.model_fields.items():
        raw_value = file_values.get(key, os.environ.get(key, getattr(defaults, key)))
        if field.annotation is int:
            try:
                raw_value = int(raw_value)
            except (TypeError, ValueError):
                raw_value = getattr(defaults, key)
        values[key] = raw_value
    return values


@router.get("/basic")
async def get_basic_config():
    zone = _current_display_timezone()
    return {
        "status": "success",
        "data": _settings_to_schema(
            BasicEnvSettings(),
            overrides={"QUANTAGENT_DISPLAY_TIMEZONE": zone},
            options={"QUANTAGENT_DISPLAY_TIMEZONE": _display_options(zone)},
        ),
    }


@router.put("/basic")
async def update_basic_config(payload: dict[str, Any]):
    key_name = "QUANTAGENT_DISPLAY_TIMEZONE"
    display = _validate_display_timezone(payload[key_name]) if key_name in payload else None
    if display:
        payload = {**payload, key_name: display}
    try:
        _ensure_env_file()
        current = BasicEnvSettings()
        for key, value in payload.items():
            if key not in BasicEnvSettings.model_fields:
                continue
            field = BasicEnvSettings.model_fields[key]
            is_secret = bool(field.json_schema_extra.get("is_secret", False)) if field.json_schema_extra else False
            if is_secret and value == "********":
                value = getattr(current, key)
            if isinstance(value, list):
                value = ",".join(str(item) for item in value)
            elif isinstance(value, bool):
                value = "True" if value else "False"
            _set_env_value(key, str(value))
            os.environ[key] = str(value)
        snapshot = {"basic": {key: os.environ.get(key, "") for key in BasicEnvSettings.model_fields}}
        if display:
            snapshot["display"] = {"display_timezone": display}
        write_quantagent_config(snapshot)
        return {"status": "success", "message": "Basic config saved. Restart engine to apply runtime settings."}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Basic config save failed: {exc}") from exc


def _current_display_timezone() -> str:
    return get_display_timezone(BasicEnvSettings().QUANTAGENT_DISPLAY_TIMEZONE)


def _display_options(timezone: str) -> list[str]:
    return list(dict.fromkeys([*DISPLAY_TIMEZONE_OPTIONS, timezone]))


def _validate_display_timezone(value: object) -> str:
    timezone = value.strip() if isinstance(value, str) else ""
    if not valid_display_timezone(timezone):
        raise HTTPException(status_code=422, detail="请输入有效的 IANA 时区，例如 Asia/Shanghai 或 UTC。")
    return timezone


def _display_response(timezone: str):
    return {"status": "success", "data": {"display_timezone": timezone, "timezone_options": _display_options(timezone)}}


@router.get("/display")
async def get_display_config():
    return _display_response(_current_display_timezone())


@router.put("/display")
async def update_display_config(payload: DisplayConfigPayload):
    timezone = _validate_display_timezone(payload.display_timezone)
    write_quantagent_config({"display": {"display_timezone": timezone}})
    return _display_response(timezone)


@router.get("/market")
async def get_market_config():
    return {
        "status": "success",
        "data": _settings_to_schema(
            MarketEnvSettings(),
            overrides=_market_runtime_values(),
            options={
                "QUANTAGENT_MARKET_PROVIDER": MARKET_PROVIDER_OPTIONS,
                "QUANTAGENT_MARKET_EXCHANGE": MARKET_EXCHANGE_OPTIONS,
                "QUANTAGENT_MARKET_TIMEFRAME": MARKET_TIMEFRAME_OPTIONS,
                "QUANTAGENT_MOCK_SCENARIO": MOCK_SCENARIO_OPTIONS,
            },
        ),
    }


@router.put("/market")
async def update_market_config(payload: dict[str, Any]):
    try:
        _ensure_env_file()
        current = MarketEnvSettings()
        for key, value in payload.items():
            if key not in MARKET_CONFIG_KEYS:
                continue
            field = MarketEnvSettings.model_fields[key]
            is_secret = bool(field.json_schema_extra.get("is_secret", False)) if field.json_schema_extra else False
            if is_secret and value == "********":
                value = getattr(current, key)
            if key == "QUANTAGENT_MARKET_PROVIDER":
                value = str(value).strip().lower()
                if value not in MARKET_PROVIDER_OPTIONS:
                    raise HTTPException(status_code=400, detail=f"Unsupported market provider: {value}")
            if key == "QUANTAGENT_MARKET_EXCHANGE":
                value = str(value).strip().lower()
                if value not in MARKET_EXCHANGE_OPTIONS:
                    raise HTTPException(status_code=400, detail=f"Unsupported market exchange: {value}")
            if key == "QUANTAGENT_MARKET_TIMEFRAME":
                value = str(value).strip()
                if value not in MARKET_TIMEFRAME_OPTIONS:
                    raise HTTPException(status_code=400, detail=f"Unsupported market timeframe: {value}")
            if key == "QUANTAGENT_MOCK_SCENARIO":
                value = str(value).strip().lower()
                if value not in MOCK_SCENARIO_OPTIONS:
                    raise HTTPException(status_code=400, detail=f"Unsupported mock scenario: {value}")
            _set_env_value(key, str(value))
            os.environ[key] = str(value)
        write_quantagent_config({"market": _market_runtime_values()})
        return {"status": "success", "message": "Market data config saved and hot reloaded."}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Market config save failed: {exc}") from exc


def _openclaw_runtime_values() -> dict[str, Any]:
    current = BasicEnvSettings()
    return {
        "QUANTAGENT_USE_OPENCLAW": current.QUANTAGENT_USE_OPENCLAW,
        "OPENCLAW_COMMAND": current.OPENCLAW_COMMAND,
        "OPENCLAW_AGENT_ID": current.OPENCLAW_AGENT_ID,
        "GEMINI_API_KEY": "********" if current.GEMINI_API_KEY else "",
        "GEMINI_API_KEY_PRESENT": bool(current.GEMINI_API_KEY),
    }


@router.get("/openclaw/runtime")
async def get_openclaw_runtime_config():
    return {"status": "success", "data": _openclaw_runtime_values()}


@router.put("/openclaw/runtime")
async def update_openclaw_runtime_config(payload: OpenClawRuntimePayload):
    current = BasicEnvSettings()
    values = payload.model_dump()
    if values["GEMINI_API_KEY"] == "********":
        values["GEMINI_API_KEY"] = current.GEMINI_API_KEY
    for key, value in values.items():
        if isinstance(value, bool):
            value = "True" if value else "False"
        _set_env_value(key, str(value))
        os.environ[key] = str(value)
    write_quantagent_config({"openclaw_runtime_defaults": _openclaw_runtime_values()})
    return {"status": "success", "message": "OpenClaw runtime saved. Restart running Bots to apply sandbox env.", "data": _openclaw_runtime_values()}


@router.get("/agent-runtime")
async def get_agent_runtime_config():
    return {"status": "success", "data": load_runtime_config().model_dump()}


@router.put("/agent-runtime")
async def update_agent_runtime_config(payload: AgentRuntimeConfig):
    config = payload.model_dump()
    write_quantagent_config({"agent_runtime": config})
    return {"status": "success", "data": config}
