from __future__ import annotations

import os
from typing import Any

from quantagent.models.bot_instance import BotInstance
from quantagent.services.mock_market import DEFAULT_MOCK_SCENARIO, MOCK_PROVIDER, normalize_mock_scenario, normalize_mock_seed


DEFAULT_PROVIDER = "ccxt"


def normalize_provider(value: Any) -> str:
    provider = str(value or DEFAULT_PROVIDER).strip().lower()
    return MOCK_PROVIDER if provider == MOCK_PROVIDER else DEFAULT_PROVIDER


def global_market_config() -> dict[str, Any]:
    provider = normalize_provider(os.getenv("QUANTAGENT_MARKET_PROVIDER", DEFAULT_PROVIDER))
    return {
        "inherit_global": False,
        "provider": provider,
        "exchange": os.getenv("QUANTAGENT_MARKET_EXCHANGE", "okx").strip().lower(),
        "scenario": normalize_mock_scenario(os.getenv("QUANTAGENT_MOCK_SCENARIO", DEFAULT_MOCK_SCENARIO)),
        "seed": normalize_mock_seed(os.getenv("QUANTAGENT_MOCK_SEED", "42")),
        "symbol": os.getenv("QUANTAGENT_MOCK_SYMBOL", "ETH_USDT").strip().upper().replace("/", "_"),
        "timeframe": os.getenv("QUANTAGENT_MARKET_TIMEFRAME", "1h").strip(),
    }


def normalize_market_config(value: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {"inherit_global": True}
    inherit_global = bool(value.get("inherit_global", True))
    provider = normalize_provider(value.get("provider"))
    result: dict[str, Any] = {
        "inherit_global": inherit_global,
        "provider": provider,
    }
    if provider == MOCK_PROVIDER:
        result.update(
            {
                "scenario": normalize_mock_scenario(value.get("scenario")),
                "seed": normalize_mock_seed(value.get("seed")),
                "symbol": str(value.get("symbol") or "ETH_USDT").strip().upper().replace("/", "_"),
                "timeframe": str(value.get("timeframe") or "1h").strip(),
            }
        )
    else:
        result.update(
            {
                "exchange": str(value.get("exchange") or "okx").strip().lower(),
                "timeframe": str(value.get("timeframe") or "1h").strip(),
            }
        )
    return result


def resolve_bot_market_config(bot: BotInstance) -> dict[str, Any]:
    raw = getattr(bot, "market_config", None) or {}
    config = normalize_market_config(raw)
    if config.get("inherit_global", True):
        return global_market_config()
    return config
