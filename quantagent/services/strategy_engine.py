from __future__ import annotations

import math
import os
import uuid
import json
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import ccxt.async_support as ccxt

from quantagent.models.bot_event_log import BotEventLog
from quantagent.models.bot_instance import BotInstance, BotMode
from quantagent.models.bot_strategy import (
    BacktestRun,
    BacktestStatus,
    BacktestTrade,
    BotStrategy,
    BotStrategyVersion,
    IndicatorDefinition,
    StrategyStatus,
)
from quantagent.models.market_candle import MarketCandle
from quantagent.services.market_source import resolve_bot_market_config
from quantagent.services.data_sources import resolve_data_source, resolve_bot_data_source, source_to_market_config, serialize_data_source, dataset_key_from_metrics
from quantagent.services.mock_market import MOCK_PROVIDER, normalize_mock_scenario
from quantagent.services.python_strategy_runtime import (
    execute_python_backtest,
    source_hash,
    validate_python_strategy,
    resolve_strategy_factors,
)


ALLOWED_INDICATORS = {
    "sma",
    "ema",
    "rsi",
    "macd",
    "bollinger",
    "atr",
    "volume_sma",
    "price_change_pct",
    "crosses_above",
    "crosses_below",
}
ALLOWED_INPUTS = {"open", "high", "low", "close", "volume", "news_sentiment", "spread"}
REQUIRED_STRATEGY_FIELDS = {
    "name",
    "version",
    "purpose",
    "symbols",
    "timeframe",
    "indicators",
    "entry_rules",
    "exit_rules",
    "risk_rules",
    "cooldown_rules",
    "invalid_market_conditions",
    "author_reasoning",
}
REQUIRED_INDICATOR_FIELDS = {"name", "kind", "inputs", "params", "expression", "output", "warmup_bars"}


def clamp_float(value: Any, default: float, minimum: float, maximum: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        parsed = default
    return max(minimum, min(maximum, parsed))


def global_max_leverage() -> float:
    return clamp_float(os.getenv("GLOBAL_MAX_LEVERAGE"), DEFAULT_MAX_LEVERAGE, 1.0, 125.0)


def bot_max_leverage(risk_config: dict[str, Any]) -> float:
    return clamp_float(risk_config.get("max_leverage"), min(DEFAULT_MAX_LEVERAGE, global_max_leverage()), 1.0, global_max_leverage())


def normalize_directions(value: Any) -> list[str]:
    if isinstance(value, str):
        raw_items = [item.strip().upper() for item in value.split(",")]
    elif isinstance(value, list):
        raw_items = [str(item).strip().upper() for item in value]
    else:
        raw_items = list(DEFAULT_ALLOWED_DIRECTIONS)
    directions = [item for item in raw_items if item in {"LONG", "SHORT"}]
    return directions or ["LONG"]


@dataclass
class Candle:
    time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass
class BacktestOptions:
    data_source_id: str | None = None
    symbol: str | None = None
    timeframe: str | None = None
    limit: int = 5000
    min_candles: int | None = None
    force_refresh: bool = False
    start_at: datetime | None = None
    end_at: datetime | None = None
    walk_forward: bool = True
    update_strategy_state: bool = True


DEFAULT_FEE_RATE = 0.0005
DEFAULT_MAX_LEVERAGE = 5.0
DEFAULT_LEVERAGE = 1.0
DEFAULT_ALLOWED_DIRECTIONS = ["LONG", "SHORT"]
LEGACY_JSON_RUNTIME = "legacy_mvp_macd_only"
LEGACY_JSON_RUNTIME_WARNING = "JSON DSL is interpreted by the legacy MVP MACD/EMA/RSI runtime."


def legacy_json_runtime_metadata() -> dict[str, str]:
    return {
        "strategy_runtime": LEGACY_JSON_RUNTIME,
        "strategy_runtime_warning": LEGACY_JSON_RUNTIME_WARNING,
    }


def next_version_label(existing_labels: list[str], declared_version: str) -> str:
    base = str(declared_version or "1.0.0").strip() or "1.0.0"
    if base not in existing_labels:
        return base
    revision = 1
    while f"{base}+rev.{revision}" in existing_labels:
        revision += 1
    return f"{base}+rev.{revision}"


def can_hard_delete_strategy(status: str, has_backtests: bool, has_active_history: bool) -> bool:
    return status in {StrategyStatus.DRAFT.value, StrategyStatus.REJECTED.value} and not has_backtests and not has_active_history


def execution_profile_hash(risk_config: dict[str, Any] | None) -> str:
    profile = risk_config or {}
    return source_hash(json.dumps(profile, sort_keys=True, default=str))


def is_backtest_compatible_with_bot(metrics: dict[str, Any] | None, bot: Any, expected_dataset_key: str | None) -> bool:
    metrics = metrics or {}
    if not expected_dataset_key or dataset_key_from_metrics(metrics) != expected_dataset_key:
        return False
    expected_version_id = getattr(bot, "active_strategy_version_id", None)
    if expected_version_id and str(metrics.get("strategy_version_id") or "") != str(expected_version_id):
        return False
    expected_profile = execution_profile_hash(getattr(bot, "risk_config", None) or {})
    return metrics.get("execution_profile_hash") == expected_profile


def normalize_backtest_datetime(value: datetime | None) -> datetime | None:
    if not value:
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def build_strategy_candidate(bot: Any) -> dict[str, Any]:
    symbols = getattr(bot, "allowed_symbols", None) or ["BTC_USDT"]
    primary_symbol = str(symbols[0]).upper().replace("/", "_")
    risk_config = getattr(bot, "risk_config", None) or {}
    max_position_pct = float(risk_config.get("max_position_pct") or 0.1)
    max_daily_loss_pct = float(risk_config.get("max_daily_loss_pct") or 0.2)
    default_leverage = clamp_float(risk_config.get("default_leverage"), 1.0, 1.0, bot_max_leverage(risk_config))
    allowed_directions = normalize_directions(risk_config.get("allowed_directions") or DEFAULT_ALLOWED_DIRECTIONS)

    return {
        "name": "MACD Contract Trend Strategy",
        "version": "1.0.0",
        "purpose": (
            "Use real exchange candles to research a MACD-based perpetual contract strategy. "
            "The bot proposes structured strategy logic; QuantAgent validates, backtests, and controls execution."
        ),
        "symbols": [primary_symbol],
        "timeframe": "1h",
        "indicators": [
            {
                "name": "MACD 12-26-9",
                "kind": "macd",
                "inputs": ["close"],
                "params": {"fast": 12, "slow": 26, "signal": 9},
                "expression": {"fn": "macd", "field": "close", "fast": 12, "slow": 26, "signal": 9},
                "output": "macd",
                "warmup_bars": 35,
            },
            {
                "name": "Trend EMA 200",
                "kind": "ema",
                "inputs": ["close"],
                "params": {"period": 200},
                "expression": {"fn": "ema", "field": "close", "period": 200},
                "output": "ema_200",
                "warmup_bars": 200,
            },
            {
                "name": "RSI 14",
                "kind": "rsi",
                "inputs": ["close"],
                "params": {"period": 14},
                "expression": {"fn": "rsi", "field": "close", "period": 14},
                "output": "rsi_14",
                "warmup_bars": 14,
            },
            {
                "name": "Momentum Drift",
                "kind": "price_change_pct",
                "inputs": ["close"],
                "params": {"period": 12},
                "expression": {"fn": "price_change_pct", "field": "close", "period": 12},
                "output": "momentum_drift",
                "warmup_bars": 12,
            },
        ],
        "entry_rules": [
            {
                "all": [
                    {"crosses_above": ["macd.histogram", 0]},
                    {"gt": ["close", "ema_200"]},
                    {"gt": ["momentum_drift", 0]},
                    {"lt": ["rsi_14", 70]},
                ]
            }
        ],
        "exit_rules": [
            {
                "any": [
                    {"crosses_below": ["macd.histogram", 0]},
                    {"lt": ["momentum_drift", -0.002]},
                    {"gt": ["rsi_14", 78]},
                ]
            }
        ],
        "short_entry_rules": [
            {
                "all": [
                    {"crosses_below": ["macd.histogram", 0]},
                    {"lt": ["close", "ema_200"]},
                    {"lt": ["momentum_drift", 0]},
                    {"gt": ["rsi_14", 30]},
                ]
            }
        ],
        "short_exit_rules": [
            {
                "any": [
                    {"crosses_above": ["macd.histogram", 0]},
                    {"gt": ["momentum_drift", 0.002]},
                    {"lt": ["rsi_14", 22]},
                ]
            }
        ],
        "risk_rules": {
            "max_position_pct": max_position_pct,
            "max_daily_loss_pct": max_daily_loss_pct,
            "stop_loss_pct": min(max_daily_loss_pct, 0.02),
            "take_profit_pct": min(max_daily_loss_pct * 2, 0.05),
            "leverage": default_leverage,
            "directions": allowed_directions,
            "force_hold_when_insufficient_data": True,
            "force_hold_during_extreme_volatility": True,
        },
        "cooldown_rules": {"bars_after_exit": 2, "bars_after_loss": 5},
        "invalid_market_conditions": [
            "insufficient indicator warmup",
            "extreme volatility detected by QuantAgent",
            "major unsummarized news event",
            "symbol not present in bot allowlist",
        ],
        "author_reasoning": (
            "Initial MACD contract strategy generated for real-data research. "
            "MACD histogram crossovers provide timing, EMA 200 filters trend regime, RSI blocks overheated entries, "
            "and QuantAgent backtesting decides whether this candidate can become active."
        ),
    }


def coerce_strategy_candidate(candidate: dict[str, Any], bot: Any) -> dict[str, Any]:
    return candidate


def validate_strategy_candidate(candidate: dict[str, Any], bot: Any) -> list[str]:
    errors: list[str] = []
    missing = sorted(REQUIRED_STRATEGY_FIELDS - set(candidate.keys()))
    if missing:
        errors.append(f"Missing strategy fields: {', '.join(missing)}")

    symbols = [str(symbol).upper().replace("/", "_") for symbol in candidate.get("symbols") or []]
    allowed_symbols = [str(symbol).upper().replace("/", "_") for symbol in (getattr(bot, "allowed_symbols", None) or [])]
    if not symbols:
        errors.append("Strategy must include at least one symbol.")
    if allowed_symbols:
        disallowed = sorted(set(symbols) - set(allowed_symbols))
        if disallowed:
            errors.append(f"Strategy uses symbols outside bot allowlist: {', '.join(disallowed)}")

    risk_config = getattr(bot, "risk_config", None) or {}
    risk_rules = candidate.get("risk_rules") or {}
    if not isinstance(risk_rules, dict):
        errors.append("risk_rules must be an object.")
        risk_rules = {}
    max_allowed_leverage = bot_max_leverage(risk_config)
    leverage = clamp_float(risk_rules.get("leverage"), DEFAULT_LEVERAGE, 1.0, 125.0)
    if leverage > max_allowed_leverage:
        errors.append(f"Strategy leverage {leverage:g} exceeds bot/global max leverage {max_allowed_leverage:g}.")
    bot_directions = set(normalize_directions(risk_config.get("allowed_directions") or DEFAULT_ALLOWED_DIRECTIONS))
    strategy_directions = set(normalize_directions(risk_rules.get("directions") or list(bot_directions)))
    disallowed_directions = sorted(strategy_directions - bot_directions)
    if disallowed_directions:
        errors.append(f"Strategy uses directions outside bot allowlist: {', '.join(disallowed_directions)}")

    indicators = candidate.get("indicators")
    if not isinstance(indicators, list) or not indicators:
        errors.append("Strategy must define at least one indicator.")
        return errors

    outputs: set[str] = set()
    for index, indicator in enumerate(indicators, start=1):
        if not isinstance(indicator, dict):
            errors.append(f"Indicator #{index} must be an object.")
            continue
        missing_indicator = sorted(REQUIRED_INDICATOR_FIELDS - set(indicator.keys()))
        if missing_indicator:
            errors.append(f"Indicator #{index} missing fields: {', '.join(missing_indicator)}")
        kind = str(indicator.get("kind") or "").lower()
        if kind not in ALLOWED_INDICATORS:
            errors.append(f"Indicator #{index} uses unsupported kind: {kind or 'missing'}")
        expression = indicator.get("expression") or {}
        if isinstance(expression, dict):
            fn = str(expression.get("fn") or kind).lower()
            if fn not in ALLOWED_INDICATORS:
                errors.append(f"Indicator #{index} uses unsupported expression function: {fn}")
        inputs = indicator.get("inputs") or []
        for item in inputs:
            if str(item) not in ALLOWED_INPUTS:
                errors.append(f"Indicator #{index} uses unsupported input field: {item}")
        output = str(indicator.get("output") or "").strip()
        if not output:
            errors.append(f"Indicator #{index} must define output.")
        outputs.add(output)

    for section in ("entry_rules", "exit_rules"):
        rules = candidate.get(section)
        if not isinstance(rules, list) or not rules:
            errors.append(f"{section} must contain at least one rule.")
        elif not _validate_rule_references(rules, outputs):
            errors.append(f"{section} references an unknown indicator output.")

    return errors


def _validate_rule_references(value: Any, outputs: set[str]) -> bool:
    allowed_rule_fields = outputs | ALLOWED_INPUTS | {
        f"{output}.{suffix}" for output in outputs for suffix in ("line", "signal", "histogram")
    }
    if isinstance(value, list):
        return all(_validate_rule_references(item, outputs) for item in value)
    if not isinstance(value, dict):
        return True
    for key, rule_value in value.items():
        if key in {"all", "any"}:
            return _validate_rule_references(rule_value, outputs)
        if key in {"gt", "lt", "crosses_above", "crosses_below"}:
            if not isinstance(rule_value, list):
                return False
            for item in rule_value:
                if isinstance(item, str) and item not in allowed_rule_fields:
                    try:
                        float(item)
                    except ValueError:
                        return False
            return True
    return True


async def create_strategy_from_candidate(
    bot: BotInstance,
    candidate: dict[str, Any],
    source: str = "template_generator",
) -> tuple[BotStrategy, BotStrategyVersion, list[str]]:
    candidate = coerce_strategy_candidate(candidate, bot)
    errors = validate_strategy_candidate(candidate, bot)
    status = StrategyStatus.REJECTED if errors else StrategyStatus.VALIDATED
    strategy = await BotStrategy.create(
        id=uuid.uuid4(),
        bot=bot,
        name=str(candidate.get("name") or "Unnamed Strategy"),
        status=status,
        is_active=False,
        source=source,
    )
    version = await BotStrategyVersion.create(
        id=uuid.uuid4(),
        strategy=strategy,
        version=str(candidate.get("version") or "1.0.0"),
        purpose=str(candidate.get("purpose") or ""),
        timeframe=str(candidate.get("timeframe") or "1m"),
        symbols=candidate.get("symbols") or [],
        strategy_json=candidate,
        author_reasoning=str(candidate.get("author_reasoning") or ""),
        validation_errors=errors,
    )
    strategy.current_version_id = version.id
    await strategy.save()
    for indicator in candidate.get("indicators") or []:
        if isinstance(indicator, dict):
            await IndicatorDefinition.create(
                id=uuid.uuid4(),
                strategy_version=version,
                name=str(indicator.get("name") or indicator.get("output") or "indicator"),
                kind=str(indicator.get("kind") or ""),
                inputs=indicator.get("inputs") or [],
                params=indicator.get("params") or {},
                expression=indicator.get("expression") or {},
                output=str(indicator.get("output") or ""),
                warmup_bars=int(indicator.get("warmup_bars") or 0),
            )
    return strategy, version, errors


async def create_strategy_from_python_source(
    bot: Any,
    source_code: str,
    artifact_path: str | None = None,
    source: str = "openclaw_python_strategy_writer",
    parent_strategy_id: str | None = None,
    revision_reason: str | None = None,
    change_origin: str = "openclaw",
    parent_version_id: str | None = None,
    *,
    sandbox_validation: dict[str, Any] | None = None,
) -> tuple[BotStrategy, BotStrategyVersion, list[str]]:
    validation, pins, errors = await _validate_strategy_draft(source_code, sandbox_validation)
    return await _store_strategy_draft(
        bot, source_code, validation, pins, errors, artifact_path=artifact_path, source=source,
        parent_strategy_id=parent_strategy_id, revision_reason=revision_reason, change_origin=change_origin,
        parent_version_id=parent_version_id,
    )


async def register_research_strategy_draft(
    group_id, source_code: str, *, allowed_factor_versions,
) -> tuple[BotStrategy, BotStrategyVersion, list[str]]:
    """Register a detached formal draft for a caller-authorized research group."""
    from tortoise.transactions import in_transaction

    from quantagent.services.factor_registry import require_research_group
    from quantagent_strategy.factors import FactorError

    group_id = await require_research_group(group_id)
    if allowed_factor_versions is None:
        raise FactorError("Supply an explicit collection of allowed (factor_id, version) pairs.")
    if not isinstance(source_code, str) or not source_code.strip() or len(source_code) > 32_000:
        raise FactorError("Strategy source must contain 1 to 32,000 characters.")
    validation, pins, errors = await _validate_strategy_draft(source_code, allowed_factor_versions=allowed_factor_versions)
    async with in_transaction():
        return await _store_strategy_draft(
            None, source_code, validation, pins, errors, source="qa_workspace", change_origin="researcher",
            owner_group_id=group_id,
        )


async def get_research_strategy_draft(group_id, strategy_id, version_id) -> tuple[BotStrategy, BotStrategyVersion]:
    from quantagent.services.factor_registry import FactorNotFound, require_research_group

    try:
        group_id = await require_research_group(group_id)
        strategy_id = uuid.UUID(str(strategy_id))
        version_id = uuid.UUID(str(version_id))
    except ValueError as exc:
        raise FactorNotFound("Strategy draft not found in the research group.") from exc
    strategy = await BotStrategy.get_or_none(id=strategy_id, owner_group_id=group_id)
    version = await BotStrategyVersion.get_or_none(id=version_id, strategy_id=strategy_id) if strategy else None
    if strategy is None or version is None:
        raise FactorNotFound("Strategy draft not found in the research group.")
    return strategy, version


async def promote_research_strategy_draft(
    strategy_id: uuid.UUID, version_id: uuid.UUID, account_id: uuid.UUID,
) -> tuple[BotStrategy, BotStrategyVersion]:
    """Copy a validated group version to its authorized paper account."""
    from tortoise.transactions import in_transaction

    from quantagent.models.agent_group import AgentGroup, AgentGroupBinding
    from quantagent.models.execution import GroupExecutionConfig
    from quantagent.services.factor_registry import FactorNotFound
    from quantagent_strategy.factors import FactorError

    draft = await BotStrategy.get_or_none(id=strategy_id, owner_group_id__isnull=False)
    if draft is None:
        raise FactorNotFound("Group strategy draft not found.")
    group_id = draft.owner_group_id
    _, original = await get_research_strategy_draft(group_id, strategy_id, version_id)
    source_code = original.source_code
    definition = original.strategy_json or {}
    if (original.validation_status != "PASSED" or original.validation_errors or not source_code
            or original.source_language not in {"python", "factor_dsl"}
            or definition.get("execution_contract") != "frozen_ohlcv_v1"
            or original.artifact_hash != source_hash(source_code)):
        raise FactorError("Promotion requires a validated, intact group strategy version.")
    validation, pins, errors = await _validate_strategy_draft(source_code)
    if (errors or pins != definition.get("factor_dependencies")
            or validation.get("source_language") != original.source_language):
        raise FactorError("The source or exact factor pins could not be revalidated for promotion.")

    async with in_transaction() as db:
        # Match the lock order of group execution configuration writes.
        bot = await BotInstance.filter(id=account_id, mode=BotMode.SIMULATION).using_db(db).select_for_update().first()
        if bot is None:
            raise FactorError("Promotion requires a simulated account.")
        group = await AgentGroup.filter(id=group_id).using_db(db).select_for_update().first()
        route = await GroupExecutionConfig.filter(
            group_id=group_id, account_id=bot.id, account_kind="paper", mode="paper",
        ).using_db(db).select_for_update().first() if group else None
        if route is None or await AgentGroupBinding.filter(bot_id=bot.id).exclude(group_id=group_id).using_db(db).exists():
            raise FactorError("The simulated account is not authorized for this group's paper execution.")
        draft = await BotStrategy.filter(id=strategy_id, owner_group_id=group_id).using_db(db).select_for_update().first()
        version = await BotStrategyVersion.filter(id=version_id, strategy_id=strategy_id).using_db(db).select_for_update().first()
        if (not draft or not version or draft.status != StrategyStatus.DRAFT or draft.is_active or draft.bot_id
                or version.source_code != source_code or version.artifact_hash != original.artifact_hash
                or version.strategy_json != definition or version.source_language != original.source_language
                or version.validation_status != "PASSED" or version.validation_errors):
            raise FactorError("The group draft changed or is no longer eligible for promotion.")

        prior = await BotStrategyVersion.filter(
            strategy__bot_id=bot.id, parent_version_id=version.id, change_origin="operator_promotion",
        ).using_db(db).first()
        if prior:
            return await BotStrategy.get(id=prior.strategy_id).using_db(db), prior

        promotion = {"group_id": str(group_id), "strategy_id": str(draft.id),
                     "version_id": str(version.id), "account_id": str(bot.id)}
        strategy = await BotStrategy.create(
            bot=bot, name=draft.name, status=StrategyStatus.DRAFT, is_active=False,
            source="group_draft_promotion", using_db=db,
        )
        promoted = await BotStrategyVersion.create(
            strategy=strategy, version=version.version, purpose=version.purpose, timeframe=version.timeframe,
            symbols=version.symbols, strategy_json={**definition, "promotion": promotion},
            source_language=version.source_language, source_code=source_code, artifact_hash=version.artifact_hash,
            sdk_version=validation.get("sdk_version"), parent_version_id=version.id,
            change_origin="operator_promotion", validation_status="PASSED", backtest_status="NOT_RUN", using_db=db,
        )
        strategy.current_version_id = promoted.id
        await strategy.save(using_db=db, update_fields=["current_version_id"])
        await BotEventLog.create(
            bot=bot, event_type="strategy_draft_promoted",
            payload={"origin": promotion, "strategy_id": str(strategy.id), "version_id": str(promoted.id)}, using_db=db,
        )
        return strategy, promoted


async def _validate_strategy_draft(source_code, validation=None, *, allowed_factor_versions=None):
    from quantagent.services.factor_registry import factor_provenance
    from quantagent_strategy.factors import FactorError

    if validation is None:
        validation = await validate_python_strategy(source_code)
    errors = list(validation.get("validation_errors") or [])
    if not errors and validation.get("status") != "VALIDATED":
        errors.append("Strategy runner did not validate the draft.")
    specs = {}
    if not errors:
        try:
            if allowed_factor_versions is None:
                _, specs = await resolve_strategy_factors(source_code, validation)
            else:
                _, specs = await resolve_strategy_factors(source_code, validation, allowed_factor_versions=allowed_factor_versions)
        except FactorError as exc:
            errors.append(str(exc))
    return validation, factor_provenance(specs), errors


async def _store_strategy_draft(
    bot, source_code, validation, pins, errors, *, source, change_origin, artifact_path=None,
    parent_strategy_id=None, revision_reason=None, parent_version_id=None, owner_group_id=None,
):
    meta = validation.get("meta") or {}
    source_language = validation.get("source_language") or ("factor_dsl" if source_code.lstrip().startswith("{") else "python")
    status = StrategyStatus.DRAFT if owner_group_id else StrategyStatus.VALIDATED
    if errors:
        status = StrategyStatus.REJECTED
    name = str(meta.get("name") or "Python QuantAgent Strategy")
    owner_bot_id = getattr(bot, "id", None) if isinstance(bot, BotInstance) else None
    strategy = None
    if parent_strategy_id:
        strategy = await BotStrategy.get_or_none(id=parent_strategy_id, bot_id=owner_bot_id, owner_group_id__isnull=True)
    if strategy is None:
        strategy = await BotStrategy.create(
            id=uuid.uuid4(),
            bot=bot if isinstance(bot, BotInstance) else None,
            name=name,
            owner_group_id=owner_group_id,
            status=status,
            is_active=False,
            source=source,
        )
    strategy_json = {
        "source_language": source_language,
        "artifact_path": artifact_path,
        "factor_dependencies": pins,
        "execution_contract": "frozen_ohlcv_v1",
        "sdk_version": validation.get("sdk_version"),
        "parent_strategy_id": parent_strategy_id,
        "revision_reason": revision_reason,
        "meta": meta,
    }
    existing_labels = [row.version for row in await BotStrategyVersion.filter(strategy=strategy).all()]
    version_label = next_version_label(existing_labels, str(meta.get("version") or "1.0.0"))
    version = await BotStrategyVersion.create(
        id=uuid.uuid4(),
        strategy=strategy,
        version=version_label,
        purpose=str(meta.get("description") or "OpenClaw-authored QuantAgent Python strategy."),
        timeframe=str(meta.get("timeframe") or "1h"),
        symbols=[str(item).upper().replace("/", "_") for item in (meta.get("symbols") or getattr(bot, "allowed_symbols", None) or ["ETH_USDT"])],
        strategy_json=strategy_json,
        source_language=source_language,
        source_code=source_code,
        artifact_path=artifact_path,
        artifact_hash=source_hash(source_code),
        sdk_version=str(validation.get("sdk_version") or ""),
        author_reasoning=revision_reason or ("Registered from the research workspace." if owner_group_id
                                             else "OpenClaw wrote a QuantAgent Python strategy artifact."),
        validation_errors=errors,
        parent_version_id=parent_version_id,
        change_origin=change_origin,
        change_note=revision_reason,
        validation_status="FAILED" if errors else "PASSED",
        backtest_status="NOT_RUN",
    )
    # A draft cannot replace the selected version of a running strategy.
    await BotStrategy.filter(id=strategy.id, is_active=False).update(
        name=name, status=status, source=source, current_version_id=version.id,
    )
    await strategy.refresh_from_db()
    return strategy, version, errors


async def record_strategy_event(bot: BotInstance, event_type: str, payload: dict[str, Any]) -> None:
    await BotEventLog.create(id=uuid.uuid4(), bot=bot, event_type=event_type, payload=payload)


async def record_strategy_event_for_runtime(bot: Any, event_type: str, payload: dict[str, Any]) -> None:
    if isinstance(bot, BotInstance):
        await record_strategy_event(bot, event_type, payload)


async def generate_strategy_workflow(bot: BotInstance) -> tuple[BotStrategy, BotStrategyVersion, BacktestRun | None]:
    candidate = build_strategy_candidate(bot)
    strategy, version, errors = await create_strategy_from_candidate(bot, candidate)
    await record_strategy_event(
        bot,
        "strategy_drafted",
        {"strategy_id": str(strategy.id), "version_id": str(version.id), "candidate": candidate},
    )
    if errors:
        await record_strategy_event(
            bot,
            "strategy_rejected",
            {"strategy_id": str(strategy.id), "version_id": str(version.id), "errors": errors},
        )
        return strategy, version, None

    await record_strategy_event(
        bot,
        "strategy_validated",
        {"strategy_id": str(strategy.id), "version_id": str(version.id)},
    )
    backtest = await run_backtest_for_strategy(bot, strategy, version)
    if backtest.status == BacktestStatus.PASSED and _mode_value(bot.mode) == BotMode.SIMULATION.value:
        await activate_strategy(bot, strategy)
    return strategy, version, backtest


def choose_current_strategy_version(versions: list[Any], current_version_id: Any | None) -> Any | None:
    if not versions:
        return None
    if current_version_id:
        target = str(current_version_id)
        for version in versions:
            if str(getattr(version, "id", "")) == target:
                return version
    return sorted(versions, key=lambda item: getattr(item, "created_at", None) or datetime.min, reverse=True)[0]


async def latest_strategy_version(strategy: BotStrategy) -> BotStrategyVersion | None:
    current_version_id = getattr(strategy, "current_version_id", None)
    if current_version_id:
        version = await BotStrategyVersion.get_or_none(id=current_version_id, strategy=strategy)
        if version:
            return version
    version = await BotStrategyVersion.filter(strategy=strategy).order_by("-created_at").first()
    if version and str(getattr(strategy, "current_version_id", "") or "") != str(version.id):
        strategy.current_version_id = version.id
        await strategy.save()
    return version


async def latest_backtest(strategy: BotStrategy) -> BacktestRun | None:
    return await BacktestRun.filter(strategy=strategy).order_by("-created_at").first()


async def latest_backtest_for_version(version: BotStrategyVersion | None) -> BacktestRun | None:
    if not version:
        return None
    return await BacktestRun.filter(strategy_version=version).order_by("-created_at").first()


async def latest_backtests_by_dataset(version: BotStrategyVersion | None) -> list[BacktestRun]:
    if not version:
        return []
    runs = await BacktestRun.filter(strategy_version=version).order_by("-created_at").limit(100)
    seen: set[str] = set()
    result: list[BacktestRun] = []
    for run in runs:
        key = dataset_key_from_metrics(run.metrics or {})
        if not key:
            key = f"legacy:{run.id}"
        if key in seen:
            continue
        seen.add(key)
        result.append(run)
    return result


async def latest_backtest_for_bot_source(bot: BotInstance, version: BotStrategyVersion | None) -> BacktestRun | None:
    if not version:
        return None
    source = await resolve_bot_data_source(bot)
    symbols = [str(symbol).upper().replace("/", "_") for symbol in (version.symbols or getattr(bot, "allowed_symbols", None) or [])]
    symbol = symbols[0] if symbols else "ETH_USDT"
    timeframe = version.timeframe or "1h"
    expected_key = f"{source.id}:{symbol}:{timeframe}" if source else None
    for run in await BacktestRun.filter(strategy_version=version).order_by("-created_at").limit(50):
        if is_backtest_compatible_with_bot(run.metrics or {}, bot, expected_key):
            return run
    return None


async def _backtest_market_config(bot: Any, options: BacktestOptions) -> dict[str, Any]:
    source = await resolve_data_source(options.data_source_id) if options.data_source_id else await resolve_bot_data_source(bot)
    return source_to_market_config(source)


def _backtest_dataset_payload(
    market_config: dict[str, Any],
    candles: list[Candle],
    version: BotStrategyVersion,
    options: BacktestOptions,
    data_source: str,
) -> dict[str, Any]:
    symbol = options.symbol or ((version.symbols or ["ETH_USDT"])[0])
    timeframe = options.timeframe or version.timeframe or "1h"
    requested_start = normalize_backtest_datetime(options.start_at)
    requested_end = normalize_backtest_datetime(options.end_at)
    provider = market_config.get("provider", "ccxt")
    scenario = normalize_mock_scenario(market_config.get("scenario")) if provider == MOCK_PROVIDER else None
    exchange = MOCK_PROVIDER if provider == MOCK_PROVIDER else market_config.get("exchange")
    candle_source = f"mock:{scenario}" if provider == MOCK_PROVIDER and scenario else None
    return {
        "data_source_id": market_config.get("data_source_id"),
        "data_source_name": market_config.get("data_source_name"),
        "provider": provider,
        "exchange": exchange,
        "mock_scenario": scenario,
        "seed": market_config.get("seed") if provider == MOCK_PROVIDER else None,
        "symbol": str(symbol).upper().replace("/", "_"),
        "timeframe": timeframe,
        "requested_start": requested_start.isoformat() if requested_start else None,
        "requested_end": requested_end.isoformat() if requested_end else None,
        "requested_min_candles": options.min_candles or options.limit,
        "actual_candles": len(candles),
        "data_start": candles[0].time.isoformat() if candles else None,
        "data_end": candles[-1].time.isoformat() if candles else None,
        "data_source": data_source,
        "candle_source": candle_source,
        "evaluation_start": requested_start.isoformat() if requested_start else (candles[0].time.isoformat() if candles else None),
        "evaluation_end": requested_end.isoformat() if requested_end else (candles[-1].time.isoformat() if candles else None),
    }


async def run_backtest_for_strategy(
    bot: Any,
    strategy: BotStrategy,
    version: BotStrategyVersion | None = None,
    options: BacktestOptions | None = None,
) -> BacktestRun:
    options = options or BacktestOptions()
    options.start_at = normalize_backtest_datetime(options.start_at)
    options.end_at = normalize_backtest_datetime(options.end_at)
    version = version or await latest_strategy_version(strategy)
    if not version:
        return await BacktestRun.create(
            id=uuid.uuid4(),
            strategy=strategy,
            strategy_version=None,
            status=BacktestStatus.ERROR,
            reason="Strategy has no version to backtest.",
        )

    contract = (getattr(version, "strategy_json", None) or {}).get("execution_contract")
    if contract == "frozen_ohlcv_v1" and getattr(strategy, "is_active", False):
        options = replace(options, update_strategy_state=False)
    if options.update_strategy_state:
        strategy.status = StrategyStatus.BACKTESTING
        strategy.current_version_id = version.id
        await strategy.save()
    await record_strategy_event_for_runtime(
        bot,
        "backtest_started",
        {"strategy_id": str(strategy.id), "version_id": str(version.id)},
    )

    candles, data_source = await load_backtest_candles(bot, version, options)
    market_config = await _backtest_market_config(bot, options)
    dataset = _backtest_dataset_payload(market_config, candles, version, options, data_source)
    risk_snapshot = getattr(bot, "risk_config", None) or {}
    profile_hash = execution_profile_hash(risk_snapshot)
    if len(candles) < 220:
        run = await BacktestRun.create(
            id=uuid.uuid4(),
            strategy=strategy,
            strategy_version=version,
            status=BacktestStatus.INSUFFICIENT_DATA,
            reason="Need at least 220 candles to warm up MACD and trend indicators.",
            metrics={
                "candles": len(candles),
                "data_source": data_source,
                "data_provider": market_config.get("provider", "ccxt"),
                "mock_scenario": market_config.get("scenario") if market_config.get("provider") == MOCK_PROVIDER else None,
                "dataset": dataset,
                "risk_config_snapshot": risk_snapshot,
                "execution_profile_hash": profile_hash,
            },
        )
        if options.update_strategy_state:
            version.backtest_status = BacktestStatus.INSUFFICIENT_DATA.value
            await version.save()
        if options.update_strategy_state:
            strategy.status = StrategyStatus.NEEDS_REVISION
            await strategy.save()
        await record_strategy_event_for_runtime(bot, "backtest_completed", serialize_backtest(run))
        return run

    if getattr(version, "source_language", "json_dsl") in {"python", "factor_dsl"}:
        metrics, trades, runner_result = await execute_python_backtest(
            version.source_code or "",
            candles,
            getattr(bot, "risk_config", None) or {},
            data_source=data_source,
            symbols=version.symbols or getattr(bot, "allowed_symbols", None) or ["ETH_USDT"],
            evaluation_start_at=options.start_at,
            strategy_version_id=str(version.id),
        )
        if runner_result.get("status") != "COMPLETED":
            metrics["data_provider"] = market_config.get("provider", "ccxt")
            metrics["mock_scenario"] = market_config.get("scenario") if market_config.get("provider") == MOCK_PROVIDER else None
            metrics["dataset"] = dataset
            metrics["risk_config_snapshot"] = risk_snapshot
            metrics["execution_profile_hash"] = profile_hash
            run = await BacktestRun.create(
                id=uuid.uuid4(),
                strategy=strategy,
                strategy_version=version,
                status=BacktestStatus.ERROR if runner_result.get("status") == "ERROR" else BacktestStatus.FAILED,
                reason="Strategy runner failed validation or execution.",
                metrics=metrics,
            )
            if options.update_strategy_state:
                version.backtest_status = run.status.value if hasattr(run.status, "value") else str(run.status)
                await version.save()
                strategy.status = StrategyStatus.NEEDS_REVISION
                await strategy.save()
            await record_strategy_event_for_runtime(bot, "strategy_backtest_failed", serialize_backtest(run))
            return run
    else:
        metrics, trades = execute_mvp_backtest(
            candles,
            version.strategy_json,
            getattr(bot, "risk_config", None) or {},
            data_source=data_source,
            evaluation_start_at=options.start_at,
        )
    metrics["data_provider"] = market_config.get("provider", "ccxt")
    metrics["mock_scenario"] = market_config.get("scenario") if market_config.get("provider") == MOCK_PROVIDER else None
    metrics["dataset"] = dataset
    metrics["risk_config_snapshot"] = risk_snapshot
    metrics["execution_profile_hash"] = profile_hash
    metrics["strategy_version_id"] = str(version.id) if getattr(version, "id", None) else None
    metrics["requested_start"] = options.start_at.isoformat() if options.start_at else None
    metrics["requested_end"] = options.end_at.isoformat() if options.end_at else None
    metrics["requested_min_candles"] = options.limit
    if options.walk_forward:
        if getattr(version, "source_language", "json_dsl") in {"python", "factor_dsl"}:
            metrics["walk_forward"] = await execute_python_walk_forward_analysis(
                candles,
                version.source_code or "",
                getattr(bot, "risk_config", None) or {},
                version.symbols or getattr(bot, "allowed_symbols", None) or ["ETH_USDT"],
                data_source=data_source,
                strategy_version_id=str(version.id),
            )
        else:
            metrics["walk_forward"] = execute_walk_forward_analysis(
                candles,
                version.strategy_json,
                getattr(bot, "risk_config", None) or {},
                data_source=data_source,
            )
    max_daily_loss = abs(float((getattr(bot, "risk_config", None) or {}).get("max_daily_loss_pct") or 0.2))
    risk_violations = 1 if abs(metrics["max_drawdown"]) > max_daily_loss else 0
    walk_forward_passed = not options.walk_forward or bool((metrics.get("walk_forward") or {}).get("passed", False))
    min_trades = 1 if data_source.startswith("market_candles") or data_source.startswith("ccxt_on_demand") else 5
    return_floor = float(os.getenv("QUANTAGENT_BACKTEST_MIN_RETURN", "-0.01" if min_trades == 1 else "0"))
    passed = (
        metrics["trade_count"] >= min_trades
        and risk_violations == 0
        and metrics["total_return"] >= return_floor
        and walk_forward_passed
    )
    status = BacktestStatus.PASSED if passed else BacktestStatus.FAILED
    reason = (
        "Backtest gate passed."
        if passed
        else (
            "Backtest gate failed: return, drawdown, trade count, or walk-forward threshold not met. "
            f"min_trades={min_trades}, return_floor={return_floor}, walk_forward_passed={walk_forward_passed}."
        )
    )

    run = await BacktestRun.create(
        id=uuid.uuid4(),
        strategy=strategy,
        strategy_version=version,
        status=status,
        total_return=metrics["total_return"],
        max_drawdown=metrics["max_drawdown"],
        win_rate=metrics["win_rate"],
        trade_count=metrics["trade_count"],
        risk_violations=risk_violations,
        reason=reason,
        metrics=metrics,
    )
    for trade in trades:
        await BacktestTrade.create(id=uuid.uuid4(), backtest=run, **trade)

    if options.update_strategy_state:
        version.backtest_status = status.value if hasattr(status, "value") else str(status)
        await version.save()
        strategy.status = StrategyStatus.VALIDATED if passed else StrategyStatus.NEEDS_REVISION
        if not passed and strategy.is_active:
            strategy.is_active = False
        await strategy.save()
    await record_strategy_event_for_runtime(bot, "backtest_completed", serialize_backtest(run))
    return run


async def activate_strategy(bot: BotInstance, strategy: BotStrategy) -> None:
    if getattr(strategy, "owner_group_id", None):
        return
    if _mode_value(bot.mode) != BotMode.SIMULATION.value:
        strategy.status = StrategyStatus.NEEDS_REVISION
        await strategy.save()
        await record_strategy_event(
            bot,
            "strategy_rejected",
            {"strategy_id": str(strategy.id), "reason": "LIVE strategies cannot auto-activate before explicit contract trading approval."},
        )
        return

    version = await latest_strategy_version(strategy)
    if version and (version.strategy_json or {}).get("execution_contract") == "frozen_ohlcv_v1":
        return
    latest = await latest_backtest_for_bot_source(bot, version)
    if not latest or latest.status != BacktestStatus.PASSED:
        strategy.status = StrategyStatus.NEEDS_REVISION
        await strategy.save()
        await record_strategy_event(
            bot,
            "strategy_revision_requested",
            {"strategy_id": str(strategy.id), "reason": "Strategy must pass backtest before activation."},
        )
        return

    active_rows = await BotStrategy.filter(bot=bot, is_active=True)
    for row in active_rows:
        row.is_active = False
        if row.id != strategy.id:
            row.status = StrategyStatus.VALIDATED
        await row.save()
    strategy.is_active = True
    strategy.status = StrategyStatus.ACTIVE_SIMULATION
    await strategy.save()
    await record_strategy_event(
        bot,
        "strategy_activated",
        {"strategy_id": str(strategy.id), "backtest_id": str(latest.id), "mode": _mode_value(bot.mode)},
    )


async def run_frozen_strategy_backtest(
    version: BotStrategyVersion,
    ohlcv: list[dict[str, Any]],
    risk_config: dict[str, Any],
    *,
    evidence_key: str,
    evaluation_start_at: datetime | None = None,
    paper_group: bool = False,
) -> dict[str, Any]:
    """Persist backtest evidence from input that the caller has already authorized."""
    from tortoise.transactions import in_transaction

    from quantagent.services.factor_registry import normalize_ohlcv
    from quantagent_strategy.factors import FactorError

    if (not version.strategy_id or version.validation_status != "PASSED" or version.source_language not in {"python", "factor_dsl"}
            or not version.source_code or (version.strategy_json or {}).get("execution_contract") != "frozen_ohlcv_v1"):
        raise FactorError("Register and validate an exact strategy version under the current contract first.")
    if not isinstance(evidence_key, str) or not 1 <= len(evidence_key) <= 200:
        raise FactorError("An authorized frozen OHLCV evidence key is required.")
    candles = normalize_ohlcv(ohlcv)
    metrics, trades, result = await execute_python_backtest(
        version.source_code, candles, risk_config, "frozen_ohlcv", version.symbols,
        evaluation_start_at=evaluation_start_at, paper_group=paper_group, strategy_version_id=str(version.id),
    )
    if "provenance" in metrics:
        metrics["provenance"]["evidence_key"] = evidence_key
    completed = result.get("status") == "COMPLETED"
    # Research execution records the outcome. The platform activation gate uses a compatible approved dataset.
    async with in_transaction() as db:
        run = await BacktestRun.create(
            strategy_id=version.strategy_id, strategy_version_id=version.id,
            status=BacktestStatus.COMPLETED if completed else BacktestStatus.ERROR,
            reason="Research backtest completed. Operator activation requires the platform backtest gate." if completed
            else "Strategy runner could not complete the frozen backtest.",
            metrics=metrics, total_return=metrics.get("total_return", 0), max_drawdown=metrics.get("max_drawdown", 0),
            win_rate=metrics.get("win_rate"), trade_count=metrics.get("trade_count", 0), using_db=db,
        )
        if trades:
            await BacktestTrade.bulk_create([BacktestTrade(backtest_id=run.id, **trade) for trade in trades], using_db=db)
    return {**serialize_backtest(run), "execution_status": result.get("status")}


async def activate_exact_strategy_version(strategy: BotStrategy, version: BotStrategyVersion, backtest: BacktestRun) -> None:
    from tortoise.transactions import in_transaction

    from quantagent.models.execution import GroupExecutionConfig
    from quantagent.services.factor_registry import factor_provenance
    from quantagent_strategy.factors import FactorError

    if getattr(strategy, "owner_group_id", None):
        raise FactorError("Group-owned research drafts cannot be activated.")
    if not strategy.bot_id or version.strategy_id != strategy.id or backtest.strategy_version_id != version.id:
        raise FactorError("Activation requires a bot and matching strategy version and backtest.")
    metrics = backtest.metrics or {}
    provenance = metrics.get("provenance") or {}
    if (backtest.status != BacktestStatus.PASSED or version.validation_status != "PASSED"
            or provenance.get("contract") != "frozen_ohlcv_v1" or not provenance.get("runner_image")
            or provenance.get("strategy_version_id") != str(version.id)
            or provenance.get("strategy_source_hash") != source_hash(version.source_code or "")
            or not metrics.get("_frozen_ohlcv")):
        raise FactorError("The selected version requires a passing backtest recorded under the frozen OHLCV contract.")
    _, specs = await resolve_strategy_factors(version.source_code or "")
    pins = factor_provenance(specs)
    if provenance.get("factor_dependencies") != pins or pins != (version.strategy_json or {}).get("factor_dependencies", {}):
        raise FactorError("The selected backtest has different factor pins.")
    bot = await strategy.bot
    source = await resolve_bot_data_source(bot)
    symbols = version.symbols or bot.allowed_symbols or ["ETH_USDT"]
    symbol = str(symbols[0]).upper().replace("/", "_")
    dataset_key = f"{source.id}:{symbol}:{version.timeframe or '1h'}" if source else None
    if _mode_value(bot.mode) != BotMode.SIMULATION.value or not is_backtest_compatible_with_bot(metrics, bot, dataset_key):
        raise FactorError("The selected backtest must match the bot's simulated market and current risk settings.")
    async with in_transaction() as db:
        locked_bot = await BotInstance.filter(id=bot.id).using_db(db).select_for_update().first()
        promotion = (version.strategy_json or {}).get("promotion")
        if strategy.source == "group_draft_promotion" and (
            not promotion or promotion.get("account_id") != str(bot.id) or not await GroupExecutionConfig.filter(
                group_id=promotion.get("group_id"), account_id=bot.id, account_kind="paper", mode="paper",
            ).using_db(db).select_for_update().first()
        ):
            raise FactorError("The group's simulated execution account is no longer authorized for this version.")
        if locked_bot is None or locked_bot.mode != BotMode.SIMULATION or locked_bot.risk_config != bot.risk_config:
            raise FactorError("The account changed during activation. Recheck the account and backtest.")
        await BotStrategy.filter(bot_id=bot.id, is_active=True).exclude(id=strategy.id).using_db(db).update(
            is_active=False, status=StrategyStatus.VALIDATED,
        )
        await BotStrategy.filter(id=strategy.id).using_db(db).update(
            is_active=True, status=StrategyStatus.ACTIVE_SIMULATION, current_version_id=version.id,
        )
    await record_strategy_event(bot, "strategy_activated", {"strategy_id": str(strategy.id), "version_id": str(version.id),
                                                              "backtest_id": str(backtest.id), "mode": "SIMULATION"})


async def load_backtest_candles(
    bot: Any,
    version: BotStrategyVersion,
    options: BacktestOptions | None = None,
) -> tuple[list[Candle], str]:
    options = options or BacktestOptions()
    options.start_at = normalize_backtest_datetime(options.start_at)
    options.end_at = normalize_backtest_datetime(options.end_at)
    timeframe = options.timeframe or version.timeframe or os.getenv("QUANTAGENT_MARKET_TIMEFRAME", "1h")
    limit = max(80, min(int(options.min_candles or options.limit or 5000), 10000))
    symbols = [str(symbol).upper().replace("/", "_") for symbol in (version.symbols or [])]
    market_symbol = str(options.symbol).upper().replace("/", "_") if options.symbol else (symbols[0] if symbols else None)
    market_config = await _backtest_market_config(bot, options)
    provider = market_config.get("provider", "ccxt")
    exchange_filter = MOCK_PROVIDER if provider == MOCK_PROVIDER else None
    if provider != MOCK_PROVIDER:
        exchange_filter = market_config.get("exchange") or os.getenv("QUANTAGENT_MARKET_EXCHANGE", "okx")
    if market_symbol:
        market_rows = []
        if not options.force_refresh:
            market_query = MarketCandle.filter(symbol=market_symbol, timeframe=timeframe, is_closed=True)
            if exchange_filter:
                market_query = market_query.filter(exchange=exchange_filter)
            if options.start_at:
                market_query = market_query.filter(timestamp__gte=options.start_at)
            if options.end_at:
                market_query = market_query.filter(timestamp__lte=options.end_at)
            market_rows = await market_query.order_by("-timestamp").limit(limit)
            if (options.start_at or options.end_at) and len(market_rows) < limit:
                backfill_query = MarketCandle.filter(symbol=market_symbol, timeframe=timeframe, is_closed=True)
                if exchange_filter:
                    backfill_query = backfill_query.filter(exchange=exchange_filter)
                if options.start_at:
                    backfill_query = backfill_query.filter(timestamp__lt=options.start_at)
                elif market_rows:
                    backfill_query = backfill_query.filter(timestamp__lt=market_rows[-1].timestamp)
                needed = limit - len(market_rows)
                market_rows = market_rows + await backfill_query.order_by("-timestamp").limit(needed)
        if len(market_rows) >= limit or ((options.start_at or options.end_at) and len(market_rows) >= 220):
            source_name = "market_candles"
            if provider == MOCK_PROVIDER:
                source_name = f"market_candles_mock:{normalize_mock_scenario(market_config.get('scenario'))}"
            return [
                Candle(
                    time=row.timestamp,
                    open=float(row.open),
                    high=float(row.high),
                    low=float(row.low),
                    close=float(row.close),
                    volume=float(row.volume),
                )
                for row in reversed(market_rows)
            ], source_name
        if provider == MOCK_PROVIDER:
            from quantagent.services.market_data import ensure_mock_candles

            fetched = await ensure_mock_candles(
                market_symbol,
                timeframe,
                limit,
                scenario=market_config.get("scenario"),
                seed=market_config.get("seed"),
            )
            if len(fetched) >= 80:
                return fetched, f"market_candles_mock:{normalize_mock_scenario(market_config.get('scenario'))}"
        fetched = await fetch_backtest_candles_from_exchange(market_symbol, timeframe, limit, exchange_id=exchange_filter)
        if len(fetched) >= 80:
            return fetched, f"ccxt_on_demand:{exchange_filter or 'default'}"
        if len(market_rows) >= 80:
            source_name = "market_candles_partial"
            if provider == MOCK_PROVIDER:
                source_name = f"market_candles_mock_partial:{normalize_mock_scenario(market_config.get('scenario'))}"
            return [
                Candle(
                    time=row.timestamp,
                    open=float(row.open),
                    high=float(row.high),
                    low=float(row.low),
                    close=float(row.close),
                    volume=float(row.volume),
                )
                for row in reversed(market_rows)
            ], source_name

    events = await BotEventLog.filter(bot=bot, event_type="tick_enqueued").order_by("created_at")
    candles: list[Candle] = []
    for event in events:
        payload = event.payload or {}
        inner = payload.get("payload") if isinstance(payload.get("payload"), dict) else payload
        price = inner.get("price") if isinstance(inner, dict) else None
        try:
            close = float(price)
        except (TypeError, ValueError):
            continue
        event_time = event.created_at or datetime.utcnow()
        candles.append(
            Candle(
                time=event_time,
                open=close,
                high=close * 1.001,
                low=close * 0.999,
                close=close,
                volume=1000.0,
            )
        )
    if len(candles) >= 80:
        return candles, "tick_events"
    return [], "data_unavailable"


async def fetch_backtest_candles_from_exchange(symbol: str, timeframe: str, limit: int, exchange_id: str | None = None) -> list[Candle]:
    exchange_id = exchange_id or os.getenv("QUANTAGENT_MARKET_EXCHANGE", "okx")
    exchange_class = getattr(ccxt, exchange_id, None)
    if not exchange_class:
        return []
    exchange = exchange_class({"enableRateLimit": True})
    try:
        rows = await fetch_ohlcv_window(exchange, symbol, timeframe, limit)
    except Exception:
        return []
    finally:
        try:
            await exchange.close()
        except Exception:
            pass

    candles: list[Candle] = []
    cutoff_ms = datetime.now(timezone.utc).timestamp() * 1000 - timeframe_to_ms(timeframe)
    for row in rows:
        if len(row) < 6:
            continue
        timestamp, open_, high, low, close, volume = row[:6]
        if float(timestamp) > cutoff_ms:
            continue
        candles.append(
            Candle(
                time=datetime.fromtimestamp(float(timestamp) / 1000, tz=timezone.utc).replace(tzinfo=None),
                open=float(open_),
                high=float(high),
                low=float(low),
                close=float(close),
                volume=float(volume),
            )
        )
    return candles


def timeframe_to_ms(timeframe: str) -> int:
    unit = timeframe[-1]
    try:
        amount = int(timeframe[:-1])
    except ValueError:
        amount = 1
    return amount * {"m": 60_000, "h": 3_600_000, "d": 86_400_000, "w": 604_800_000}.get(unit, 60_000)


async def fetch_ohlcv_window(exchange: Any, symbol: str, timeframe: str, limit: int) -> list[list[Any]]:
    target = max(1, min(int(limit), 5000))
    batch_size = min(300, target)
    tf_ms = timeframe_to_ms(timeframe)
    end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    rows_by_time: dict[int, list[Any]] = {}

    while len(rows_by_time) < target:
        since = max(0, end_ms - (batch_size * tf_ms))
        batch = await exchange.fetch_ohlcv(symbol.replace("_", "/"), timeframe=timeframe, since=since, limit=batch_size)
        if not batch:
            break
        for row in batch:
            if len(row) >= 6:
                rows_by_time[int(row[0])] = row
        first_ts = int(batch[0][0])
        if first_ts >= end_ms or len(batch) < 2:
            break
        end_ms = first_ts - tf_ms

    return [row for _, row in sorted(rows_by_time.items())][-target:]


def synthetic_candles() -> list[Candle]:
    rows: list[Candle] = []
    base_time = datetime.utcnow() - timedelta(minutes=144)
    for index in range(144):
        cycle = math.sin(index / 2.2) * 3.2
        trend = index * 0.055
        price = 100.0 + trend + cycle
        high = price * (1 + 0.002 + abs(math.sin(index)) * 0.001)
        low = price * (1 - 0.002 - abs(math.cos(index)) * 0.001)
        rows.append(
            Candle(
                time=base_time + timedelta(minutes=index),
                open=price * (1 - 0.001),
                high=high,
                low=low,
                close=price,
                volume=1000 + (index % 8) * 35,
            )
        )
    return rows


def execute_mvp_backtest(
    candles: list[Candle],
    strategy_json: dict[str, Any],
    risk_config: dict[str, Any],
    data_source: str = "unknown",
    evaluation_start_at: datetime | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    evaluation_start_at = normalize_backtest_datetime(evaluation_start_at)
    closes = [row.close for row in candles]
    macd_line, macd_signal, macd_hist = macd(closes, 12, 26, 9)
    trend_ema = ema(closes, 200)
    rsi_values = rsi(closes, 14)
    drift = price_change_pct(closes, 12)
    risk_rules = strategy_json.get("risk_rules") or {}
    max_leverage = bot_max_leverage(risk_config)
    leverage = clamp_float(risk_rules.get("leverage"), risk_config.get("default_leverage") or DEFAULT_LEVERAGE, 1.0, max_leverage)
    position_pct = clamp_float(risk_rules.get("max_position_pct"), risk_config.get("max_position_pct") or 0.1, 0.001, 1.0)
    fee_rate = clamp_float(risk_config.get("fee_rate"), DEFAULT_FEE_RATE, 0.0, 0.05)
    stop_loss = clamp_float(risk_rules.get("stop_loss_pct"), 0.02, 0.001, 1.0)
    take_profit = clamp_float(risk_rules.get("take_profit_pct"), stop_loss * 2, 0.001, 2.0)
    allowed_directions = set(normalize_directions(risk_rules.get("directions") or risk_config.get("allowed_directions") or DEFAULT_ALLOWED_DIRECTIONS))

    position_direction: str | None = None
    entry_price = 0.0
    entry_time: datetime | None = None
    entry_stop_loss_price: float | None = None
    entry_take_profit_price: float | None = None
    equity = 0.0
    gross_equity = 0.0
    peak = 0.0
    max_drawdown = 0.0
    trades: list[dict[str, Any]] = []
    cooldown = 0

    evaluation_start_index = 210
    if evaluation_start_at:
        matching_indexes = [index for index, candle in enumerate(candles) if candle.time >= evaluation_start_at]
        evaluation_start_index = max(210, matching_indexes[0]) if matching_indexes else len(candles)

    for index in range(evaluation_start_index, len(candles)):
        if cooldown > 0:
            cooldown -= 1
        prev_hist, now_hist = macd_hist[index - 1], macd_hist[index]
        prev_macd, now_macd = macd_line[index - 1], macd_line[index]
        now_signal = macd_signal[index]
        now_trend_ema = trend_ema[index]
        now_rsi = rsi_values[index]
        now_drift = drift[index]
        price = candles[index].close

        indicator_ready = all(
            value is not None
            for value in (prev_hist, now_hist, prev_macd, now_macd, now_signal, now_trend_ema, now_rsi, now_drift)
        )
        if not indicator_ready:
            continue

        crossed_above = prev_hist <= 0 < now_hist
        crossed_below = prev_hist >= 0 > now_hist
        long_regime = price > now_trend_ema and now_macd > now_signal
        short_regime = price < now_trend_ema and now_macd < now_signal
        trend_continuation = now_hist > 0 and long_regime and now_drift > 0.0008
        short_trend_continuation = now_hist < 0 and short_regime and now_drift < -0.0008
        should_enter_long = (
            position_direction is None
            and cooldown == 0
            and "LONG" in allowed_directions
            and (crossed_above or trend_continuation)
            and long_regime
            and now_drift > 0
            and now_rsi < 70
        )
        should_enter_short = (
            position_direction is None
            and cooldown == 0
            and "SHORT" in allowed_directions
            and (crossed_below or short_trend_continuation)
            and short_regime
            and now_drift < 0
            and now_rsi > 30
        )
        should_exit = False
        exit_reason = ""
        price_return = 0.0
        if position_direction:
            raw_return = (price - entry_price) / entry_price
            price_return = raw_return if position_direction == "LONG" else -raw_return
            leveraged_return = price_return * leverage
            if position_direction == "LONG":
                rule_exit = (
                    crossed_below
                    or now_drift < -0.002
                    or now_rsi > 78
                    or price < now_trend_ema * 0.996
                )
            else:
                rule_exit = (
                    crossed_above
                    or now_drift > 0.002
                    or now_rsi < 22
                    or price > now_trend_ema * 1.004
                )
            stop_hit = leveraged_return <= -stop_loss
            take_profit_hit = leveraged_return >= take_profit
            should_exit = rule_exit or stop_hit or take_profit_hit
            if stop_hit:
                exit_reason = "stop loss"
            elif take_profit_hit:
                exit_reason = "take profit"
            else:
                exit_reason = "rule exit"

        if should_enter_long or should_enter_short:
            position_direction = "LONG" if should_enter_long else "SHORT"
            entry_price = price
            entry_time = candles[index].time
            stop_move = stop_loss / max(leverage, 1e-9)
            take_move = take_profit / max(leverage, 1e-9)
            if position_direction == "LONG":
                entry_stop_loss_price = entry_price * (1 - stop_move)
                entry_take_profit_price = entry_price * (1 + take_move)
            else:
                entry_stop_loss_price = entry_price * (1 + stop_move)
                entry_take_profit_price = entry_price * (1 - take_move)
            continue

        if position_direction and should_exit:
            gross_return = price_return * leverage * position_pct
            fee_cost = fee_rate * leverage * position_pct * 2
            net_return = gross_return - fee_cost
            gross_equity += gross_return
            equity += net_return
            peak = max(peak, equity)
            max_drawdown = min(max_drawdown, equity - peak)
            trades.append(
                {
                    "symbol": str((strategy_json.get("symbols") or ["BTC_USDT"])[0]),
                    "direction": position_direction,
                    "entry_price": Decimal(str(round(entry_price, 8))),
                    "exit_price": Decimal(str(round(price, 8))),
                    "stop_loss_price": Decimal(str(round(entry_stop_loss_price, 8))) if entry_stop_loss_price is not None else None,
                    "take_profit_price": Decimal(str(round(entry_take_profit_price, 8))) if entry_take_profit_price is not None else None,
                    "pnl_percent": net_return * 100,
                    "reason": exit_reason,
                    "opened_at": entry_time,
                    "closed_at": candles[index].time,
                }
            )
            position_direction = None
            entry_stop_loss_price = None
            entry_take_profit_price = None
            cooldown = int((strategy_json.get("cooldown_rules") or {}).get("bars_after_exit") or 2)

    if position_direction:
        price = candles[-1].close
        raw_return = (price - entry_price) / entry_price
        price_return = raw_return if position_direction == "LONG" else -raw_return
        gross_return = price_return * leverage * position_pct
        fee_cost = fee_rate * leverage * position_pct * 2
        net_return = gross_return - fee_cost
        gross_equity += gross_return
        equity += net_return
        peak = max(peak, equity)
        max_drawdown = min(max_drawdown, equity - peak)
        trades.append(
            {
                "symbol": str((strategy_json.get("symbols") or ["BTC_USDT"])[0]),
                "direction": position_direction,
                "entry_price": Decimal(str(round(entry_price, 8))),
                "exit_price": Decimal(str(round(price, 8))),
                "stop_loss_price": Decimal(str(round(entry_stop_loss_price, 8))) if entry_stop_loss_price is not None else None,
                "take_profit_price": Decimal(str(round(entry_take_profit_price, 8))) if entry_take_profit_price is not None else None,
                "pnl_percent": net_return * 100,
                "reason": "end of backtest",
                "opened_at": entry_time,
                "closed_at": candles[-1].time,
            }
        )

    wins = len([trade for trade in trades if trade["pnl_percent"] > 0])
    trade_count = len(trades)
    total_return = equity
    long_trades = len([trade for trade in trades if trade["direction"] == "LONG"])
    short_trades = len([trade for trade in trades if trade["direction"] == "SHORT"])
    if not trades:
        max_drawdown = 0.0
    metrics = {
        **legacy_json_runtime_metadata(),
        "total_return": round(total_return, 6),
        "total_return_pct": round(total_return * 100, 4),
        "gross_return": round(gross_equity, 6),
        "gross_return_pct": round(gross_equity * 100, 4),
        "net_return": round(total_return, 6),
        "net_return_pct": round(total_return * 100, 4),
        "max_drawdown": round(max_drawdown, 6),
        "max_drawdown_pct": round(max_drawdown * 100, 4),
        "win_rate": round(wins / trade_count, 6) if trade_count else None,
        "trade_count": trade_count,
        "long_trades": long_trades,
        "short_trades": short_trades,
        "candles": len(candles),
        "evaluation_candles": max(0, len(candles) - evaluation_start_index),
        "warmup_candles": min(evaluation_start_index, len(candles)),
        "evaluation_start": candles[evaluation_start_index].time.isoformat() if evaluation_start_index < len(candles) else (evaluation_start_at.isoformat() if evaluation_start_at else None),
        "data_source": data_source,
        "data_start": candles[0].time.isoformat() if candles else None,
        "data_end": candles[-1].time.isoformat() if candles else None,
        "leverage": leverage,
        "max_leverage": max_leverage,
        "position_pct": position_pct,
        "fee_rate": fee_rate,
        "funding_cost": None,
        "stop_loss_pct": round(stop_loss * 100, 4),
        "take_profit_pct": round(take_profit * 100, 4),
        "strategy_family": "macd_contract_trend",
    }
    return metrics, trades


def execute_walk_forward_analysis(
    candles: list[Candle],
    strategy_json: dict[str, Any],
    risk_config: dict[str, Any],
    data_source: str = "unknown",
) -> dict[str, Any]:
    if len(candles) < 880:
        return {
            "enabled": True,
            "passed": False,
            "reason": "Need at least 880 candles for four walk-forward windows.",
            "segments": [],
            "data_source": data_source,
        }

    segment_count = 4
    segment_size = len(candles) // segment_count
    segments: list[dict[str, Any]] = []
    for index in range(segment_count):
        start = index * segment_size
        end = len(candles) if index == segment_count - 1 else (index + 1) * segment_size
        segment_candles = candles[start:end]
        metrics, _ = execute_mvp_backtest(segment_candles, strategy_json, risk_config, data_source=data_source)
        segments.append(
            {
                "index": index + 1,
                "start": segment_candles[0].time.isoformat() if segment_candles else None,
                "end": segment_candles[-1].time.isoformat() if segment_candles else None,
                "candles": len(segment_candles),
                "net_return": metrics["net_return"],
                "max_drawdown": metrics["max_drawdown"],
                "trade_count": metrics["trade_count"],
                "win_rate": metrics["win_rate"],
            }
        )

    positive_segments = len([segment for segment in segments if segment["net_return"] >= 0])
    active_segments = len([segment for segment in segments if segment["trade_count"] > 0])
    return {
        "enabled": True,
        "passed": positive_segments >= 2 and active_segments >= 3,
        "segment_count": segment_count,
        "positive_segments": positive_segments,
        "active_segments": active_segments,
        "segments": segments,
        "data_source": data_source,
    }


async def execute_python_walk_forward_analysis(
    candles: list[Candle],
    source_code: str,
    risk_config: dict[str, Any],
    symbols: list[str],
    data_source: str = "unknown",
    strategy_version_id: str | None = None,
) -> dict[str, Any]:
    if len(candles) < 880:
        return {
            "enabled": True,
            "passed": False,
            "reason": "Need at least 880 candles for four walk-forward windows.",
            "segments": [],
            "data_source": data_source,
        }

    segment_count = 4
    segment_size = len(candles) // segment_count
    segments: list[dict[str, Any]] = []
    for index in range(segment_count):
        start = index * segment_size
        end = len(candles) if index == segment_count - 1 else (index + 1) * segment_size
        segment_candles = candles[start:end]
        metrics, _trades, result = await execute_python_backtest(
            source_code,
            segment_candles,
            risk_config,
            data_source=data_source,
            symbols=symbols,
            strategy_version_id=strategy_version_id,
        )
        status = result.get("status")
        segments.append(
            {
                "index": index + 1,
                "start": segment_candles[0].time.isoformat() if segment_candles else None,
                "end": segment_candles[-1].time.isoformat() if segment_candles else None,
                "candles": len(segment_candles),
                "status": status,
                "provenance": metrics.get("provenance"),
                "net_return": metrics.get("net_return", 0),
                "max_drawdown": metrics.get("max_drawdown", 0),
                "trade_count": metrics.get("trade_count", 0),
                "win_rate": metrics.get("win_rate"),
            }
        )

    positive_segments = len([segment for segment in segments if segment["net_return"] >= 0])
    active_segments = len([segment for segment in segments if segment["trade_count"] > 0])
    valid_segments = len([segment for segment in segments if segment["status"] == "COMPLETED"])
    return {
        "enabled": True,
        "passed": valid_segments == segment_count and positive_segments >= 2 and active_segments >= 3,
        "segment_count": segment_count,
        "positive_segments": positive_segments,
        "active_segments": active_segments,
        "valid_segments": valid_segments,
        "segments": segments,
        "data_source": data_source,
    }


def ema(values: list[float], period: int) -> list[float | None]:
    result: list[float | None] = [None] * len(values)
    if len(values) < period:
        return result
    multiplier = 2 / (period + 1)
    seed = sum(values[:period]) / period
    result[period - 1] = seed
    previous = seed
    for index in range(period, len(values)):
        previous = (values[index] - previous) * multiplier + previous
        result[index] = previous
    return result


def macd(
    values: list[float],
    fast_period: int = 12,
    slow_period: int = 26,
    signal_period: int = 9,
) -> tuple[list[float | None], list[float | None], list[float | None]]:
    fast_values = ema(values, fast_period)
    slow_values = ema(values, slow_period)
    macd_line: list[float | None] = [None] * len(values)
    for index, (fast_value, slow_value) in enumerate(zip(fast_values, slow_values)):
        if fast_value is not None and slow_value is not None:
            macd_line[index] = fast_value - slow_value

    numeric_line = [value if value is not None else 0.0 for value in macd_line]
    raw_signal = ema(numeric_line, signal_period)
    signal_line: list[float | None] = [None] * len(values)
    histogram: list[float | None] = [None] * len(values)
    first_ready = next((index for index, value in enumerate(macd_line) if value is not None), None)
    if first_ready is None:
        return macd_line, signal_line, histogram

    for index in range(first_ready + signal_period, len(values)):
        if macd_line[index] is not None and raw_signal[index] is not None:
            signal_line[index] = raw_signal[index]
            histogram[index] = macd_line[index] - raw_signal[index]
    return macd_line, signal_line, histogram


def rsi(values: list[float], period: int) -> list[float | None]:
    result: list[float | None] = [None] * len(values)
    if len(values) <= period:
        return result
    gains: list[float] = []
    losses: list[float] = []
    for index in range(1, period + 1):
        change = values[index] - values[index - 1]
        gains.append(max(change, 0))
        losses.append(abs(min(change, 0)))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    for index in range(period + 1, len(values)):
        change = values[index] - values[index - 1]
        avg_gain = ((avg_gain * (period - 1)) + max(change, 0)) / period
        avg_loss = ((avg_loss * (period - 1)) + abs(min(change, 0))) / period
        if avg_loss == 0:
            result[index] = 100
        else:
            rs = avg_gain / avg_loss
            result[index] = 100 - (100 / (1 + rs))
    return result


def price_change_pct(values: list[float], period: int) -> list[float | None]:
    result: list[float | None] = [None] * len(values)
    for index in range(period, len(values)):
        base = values[index - period]
        result[index] = ((values[index] - base) / base) if base else 0
    return result


def serialize_strategy(
    strategy: BotStrategy,
    version: BotStrategyVersion | None = None,
    backtest: BacktestRun | None = None,
) -> dict[str, Any]:
    return {
        "id": str(strategy.id),
        "name": strategy.name,
        "status": _enum_value(strategy.status),
        "is_active": strategy.is_active,
        "source": strategy.source,
        "owner_group_id": str(strategy.owner_group_id) if getattr(strategy, "owner_group_id", None) else None,
        "current_version_id": str(getattr(strategy, "current_version_id", "") or "") or None,
        "archived_at": strategy.archived_at.isoformat() if getattr(strategy, "archived_at", None) else None,
        "created_at": strategy.created_at.isoformat() if strategy.created_at else None,
        "updated_at": strategy.updated_at.isoformat() if strategy.updated_at else None,
        "latest_version": serialize_strategy_version(version) if version else None,
        "latest_backtest": serialize_backtest(backtest) if backtest else None,
    }


def serialize_strategy_version(version: BotStrategyVersion, include_source: bool = False) -> dict[str, Any]:
    payload = {
        "id": str(version.id),
        "version": version.version,
        "purpose": version.purpose,
        "timeframe": version.timeframe,
        "symbols": version.symbols or [],
        "strategy_json": version.strategy_json or {},
        "factor_dependencies": (version.strategy_json or {}).get("factor_dependencies", {}),
        "source_language": getattr(version, "source_language", "json_dsl"),
        "artifact_path": getattr(version, "artifact_path", None),
        "artifact_hash": getattr(version, "artifact_hash", None),
        "sdk_version": getattr(version, "sdk_version", None),
        "author_reasoning": version.author_reasoning,
        "validation_errors": version.validation_errors or [],
        "parent_version_id": str(version.parent_version_id) if getattr(version, "parent_version_id", None) else None,
        "change_origin": getattr(version, "change_origin", "generated"),
        "change_note": getattr(version, "change_note", None),
        "validation_status": getattr(version, "validation_status", "PENDING"),
        "backtest_status": getattr(version, "backtest_status", "NOT_RUN"),
        "created_at": version.created_at.isoformat() if version.created_at else None,
    }
    if include_source:
        payload["source_code"] = getattr(version, "source_code", None)
    return payload


def serialize_backtest(run: BacktestRun) -> dict[str, Any]:
    metrics = {key: value for key, value in (run.metrics or {}).items() if key != "_frozen_ohlcv"}
    dataset = metrics.get("dataset") or {}
    version = getattr(run, "strategy_version", None)
    if not hasattr(version, "version"):
        version = None
    return {
        "id": str(run.id),
        "strategy_version_id": str(getattr(run, "strategy_version_id", "") or "") or None,
        "strategy_version": serialize_strategy_version(version) if version else None,
        "status": _enum_value(run.status),
        "total_return": run.total_return,
        "max_drawdown": run.max_drawdown,
        "win_rate": run.win_rate,
        "trade_count": run.trade_count,
        "risk_violations": run.risk_violations,
        "reason": run.reason,
        "metrics": metrics,
        "dataset": dataset,
        "created_at": run.created_at.isoformat() if run.created_at else None,
    }


def _enum_value(value: Any) -> str:
    return value.value if hasattr(value, "value") else str(value)


def _mode_value(value: Any) -> str:
    return value.value if hasattr(value, "value") else str(value)
