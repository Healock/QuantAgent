import asyncio
import json
import logging
import os
import re
import uuid
from collections import deque
from decimal import Decimal
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import redis
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from tortoise.exceptions import IntegrityError

from quantagent.api.routers.config import BasicEnvSettings
from quantagent.core.bot_manager import bot_manager
from quantagent.models.bot_event_log import BotEventLog
from tortoise.transactions import in_transaction

from quantagent.models.agent_group import AgentGroupBinding, AgentGroupRun
from quantagent.services.agent_group_contract import resolve_roles
from quantagent.services.agent_group_paper import assert_flat
from quantagent.services.agent_group_service import configuration as group_configuration
from quantagent.models.bot_instance import BotInstance, BotMode, BotStatus, LiveGateStatus
from quantagent.models.bot_strategy import BacktestRun, BacktestStatus, BotStrategy, BotStrategyVersion, StrategyStatus
from quantagent.models.bot_token_usage import BotTokenUsage
from quantagent.models.exchange import ExchangeAdapter
from quantagent.models.live_execution import ExecutionAuditEvent, ExecutionEnvironment, LiveFill, LiveOrder, LiveOrderIntent
from quantagent.models.market_candle import MarketCandle
from quantagent.models.paper_account import BotPaperLedgerEntry, BotPaperPosition
from quantagent.models.trade_log import TradeLog, TradeResult
from quantagent.services.model_runtime import openai_compatible_fallback_env, resolve_model_routing
from quantagent.services.market_source import normalize_market_config, resolve_bot_market_config
from quantagent.services.data_sources import (
    DataSourceResolutionError,
    dataset_key,
    dataset_key_from_metrics,
    resolve_bot_data_source,
    resolve_bot_market_config_async,
    serialize_data_source,
)
from quantagent.services.news_context import news_context_for_bot, normalize_news_config
from quantagent.services.config_files import (
    normalize_bot_runtime_config,
    read_bot_file_config,
    read_quantagent_config,
    write_bot_file_config,
    write_quantagent_config,
)
from quantagent.services.display_time import get_display_timezone
from quantagent.services.openclaw_workspace import (
    compose_system_prompt,
    normalize_persona_config,
    normalize_persona_library,
    persona_presets_from_config,
    sync_openclaw_workspace,
    workspace_document_status,
    openclaw_state_dir,
)
from quantagent.services.paper_account import (
    ensure_paper_account,
    normalize_paper_config,
    paper_account_config_for_bot,
    serialize_paper_account,
    serialize_paper_config,
)
from quantagent.services.live_execution import (
    live_arm_blockers,
    live_execution_config,
    paper_execution_verified,
    testnet_execution_verified,
)
from quantagent.services.strategy_sdk_contract import strategy_sdk_contract
from quantagent.services.strategy_engine import (
    BacktestOptions,
    activate_strategy,
    generate_strategy_workflow,
    latest_backtest_for_version,
    latest_backtest_for_bot_source,
    latest_strategy_version,
    run_backtest_for_strategy,
    serialize_backtest,
    serialize_strategy,
)
from quantagent.api.routers.market import assign_bot_color, bot_display_color

router = APIRouter()
logger = logging.getLogger(__name__)


class BotPayload(BaseModel):
    name: str
    description: Optional[str] = None
    system_prompt: Optional[str] = None
    mode: BotMode = BotMode.SIMULATION
    allowed_symbols: List[str] = Field(default_factory=list)
    risk_config: Dict[str, Any] = Field(default_factory=dict)
    model_group_id: Optional[str] = None
    data_source_id: Optional[str] = None
    market_config: Dict[str, Any] = Field(default_factory=dict)
    news_config: Dict[str, Any] = Field(default_factory=dict)
    paper_config: Dict[str, Any] = Field(default_factory=dict)
    runtime_config: Dict[str, Any] = Field(default_factory=dict)
    persona_config: Dict[str, Any] = Field(default_factory=dict)
    exchange_adapter_id: Optional[str] = None


class BotPersonaPayload(BaseModel):
    preset_id: str = "pragmatic"
    custom_text: str = ""


class PersonaPresetPayload(BaseModel):
    id: str
    name: str
    description: str = ""
    prompt: str


class PersonaLibraryPayload(BaseModel):
    presets: List[PersonaPresetPayload] = Field(default_factory=list)


class BotAction(BaseModel):
    action: str


class TickPayload(BaseModel):
    symbol: Optional[str] = None
    price: Optional[float] = None
    news: Optional[str] = None
    context: Dict[str, Any] = Field(default_factory=dict)


class ChatPayload(BaseModel):
    message: str = Field(min_length=1)
    scene: str = "real_time_analysis"


class BacktestPayload(BaseModel):
    data_source_id: Optional[str] = None
    symbol: Optional[str] = None
    timeframe: Optional[str] = None
    limit: int = Field(default=5000, ge=220, le=10000)
    min_candles: Optional[int] = Field(default=None, ge=220, le=10000)
    start_at: Optional[datetime] = None
    end_at: Optional[datetime] = None
    force_refresh: bool = False
    walk_forward: bool = True


class ResearchToolPayload(BaseModel):
    symbol: Optional[str] = None
    limit: int = Field(default=100, ge=1, le=5000)
    strategy_id: Optional[str] = None
    timeframe: Optional[str] = None


class ExecutionConfigPayload(BaseModel):
    exchange_adapter_id: Optional[str] = None


class LiveArmPayload(BaseModel):
    confirmed: bool = False
    armed_by: str = Field(default="operator", min_length=1, max_length=100)


def _default_risk_config() -> Dict[str, Any]:
    try:
        global_max_leverage = float(BasicEnvSettings().GLOBAL_MAX_LEVERAGE)
    except Exception:
        global_max_leverage = 5.0
    max_leverage = max(1.0, min(50.0, global_max_leverage))
    return {
        "max_position_pct": 0.1,
        "max_daily_loss_pct": 0.2,
        "max_consecutive_losses": 3,
        "max_leverage": max_leverage,
        "default_leverage": min(5.0, max_leverage),
        "allowed_directions": ["LONG", "SHORT"],
        "fee_rate": 0.0005,
    }


def _normalize_risk_config(value: Dict[str, Any] | None) -> Dict[str, Any]:
    config = _default_risk_config()
    if isinstance(value, dict):
        config.update(value)
    try:
        global_max_leverage = float(BasicEnvSettings().GLOBAL_MAX_LEVERAGE)
    except Exception:
        global_max_leverage = 5.0
    config["max_leverage"] = max(1.0, min(float(config.get("max_leverage") or 1), global_max_leverage))
    config["default_leverage"] = max(1.0, min(float(config.get("default_leverage") or 1), config["max_leverage"]))
    directions = config.get("allowed_directions") or ["LONG", "SHORT"]
    if isinstance(directions, str):
        directions = [item.strip().upper() for item in directions.split(",")]
    else:
        directions = [str(item).strip().upper() for item in directions]
    config["allowed_directions"] = [item for item in directions if item in {"LONG", "SHORT"}] or ["LONG"]
    config["fee_rate"] = max(0.0, min(float(config.get("fee_rate") or 0.0005), 0.05))
    return config


def _serialize_bot(bot: BotInstance) -> Dict[str, Any]:
    mode = bot.mode.value if hasattr(bot.mode, "value") else bot.mode
    status = bot.status.value if hasattr(bot.status, "value") else bot.status
    file_config = read_bot_file_config(str(bot.id))
    runtime_config = normalize_bot_runtime_config(file_config.get("runtime_config"))
    persona_config = normalize_persona_config(file_config.get("persona_config"))
    workspace_status = {
        "state_dir": str(openclaw_state_dir(str(bot.id))),
        "documents": workspace_document_status(openclaw_state_dir(str(bot.id))),
    }
    return {
        "id": str(bot.id),
        "name": bot.name,
        "description": bot.description,
        "display_color": bot_display_color(bot),
        "mode": mode,
        "status": status,
        "system_prompt": bot.system_prompt,
        "persona_config": persona_config,
        "workspace_status": workspace_status,
        "learned_rules": bot.learned_rules,
        "model_group_id": str(bot.model_group_id) if bot.model_group_id else None,
        "data_source_id": str(bot.data_source_id) if getattr(bot, "data_source_id", None) else None,
        "exchange_adapter_id": str(bot.exchange_adapter_id) if getattr(bot, "exchange_adapter_id", None) else None,
        "live_gate_status": bot.live_gate_status.value if hasattr(getattr(bot, "live_gate_status", None), "value") else getattr(bot, "live_gate_status", LiveGateStatus.UNCONFIGURED.value),
        "armed_at": bot.armed_at.isoformat() if getattr(bot, "armed_at", None) else None,
        "armed_by": getattr(bot, "armed_by", None),
        "active_plugins": bot.active_plugins or [],
        "allowed_symbols": bot.allowed_symbols or [],
        "market_config": getattr(bot, "market_config", None) or {"inherit_global": True},
        "resolved_market_config": resolve_bot_market_config(bot),
        "news_config": normalize_news_config(getattr(bot, "news_config", None)),
        "paper_config": serialize_paper_config(paper_account_config_for_bot(bot)),
        "runtime_config": runtime_config,
        "config_file": file_config,
        "risk_config": bot.risk_config or {},
        "created_at": bot.created_at.isoformat() if bot.created_at else None,
        "updated_at": bot.updated_at.isoformat() if bot.updated_at else None,
    }


async def _serialize_bot_async(bot: BotInstance) -> Dict[str, Any]:
    row = _serialize_bot(bot)
    try:
        source = await resolve_bot_data_source(bot)
        row["data_source"] = await serialize_data_source(source, include_stats=False) if source else None
        row["resolved_market_config"] = await resolve_bot_market_config_async(bot)
        row["data_source_error"] = None
    except DataSourceResolutionError as exc:
        row["data_source"] = None
        row["resolved_market_config"] = row["market_config"]
        row["data_source_error"] = str(exc)
    return row


def _payload_field_was_set(payload: BaseModel, field_name: str) -> bool:
    return field_name in getattr(payload, "model_fields_set", set())


def _workspace_config_for_bot(bot: BotInstance, file_config: Dict[str, Any] | None = None) -> Dict[str, Any]:
    config = file_config or read_bot_file_config(str(bot.id))
    return {
        "bot_id": str(bot.id),
        "name": bot.name,
        "mode": bot.mode.value if hasattr(bot.mode, "value") else bot.mode,
        "system_prompt": bot.system_prompt,
        "persona_config": normalize_persona_config(config.get("persona_config")),
        "runtime_config": normalize_bot_runtime_config(config.get("runtime_config")),
        "allowed_symbols": bot.allowed_symbols or [],
        "market_config": getattr(bot, "market_config", None) or {"inherit_global": True},
        "news_config": normalize_news_config(getattr(bot, "news_config", None)),
        "paper_config": serialize_paper_config(paper_account_config_for_bot(bot)),
        "risk_config": bot.risk_config or {},
        "model_group_id": str(bot.model_group_id) if bot.model_group_id else None,
        "data_source_id": str(bot.data_source_id) if getattr(bot, "data_source_id", None) else None,
        "exchange_adapter_id": str(bot.exchange_adapter_id) if getattr(bot, "exchange_adapter_id", None) else None,
        "user_preferences": {"timezone": get_display_timezone()},
    }


def _sync_bot_workspace(bot: BotInstance, file_config: Dict[str, Any] | None = None) -> Dict[str, Any]:
    return sync_openclaw_workspace(str(bot.id), _workspace_config_for_bot(bot, file_config))


def _normalize_symbols(symbols: List[str]) -> List[str]:
    cleaned = []
    for symbol in symbols:
        value = str(symbol).strip().upper()
        if value:
            cleaned.append(value)
    return cleaned


def _get_openclaw_config() -> Dict[str, Any]:
    config_path = os.path.join(os.getcwd(), "openclaw_config.json")
    if not os.path.exists(config_path):
        return {}
    with open(config_path, "r", encoding="utf-8") as f:
        return json.load(f)


def _redis_client() -> redis.Redis:
    settings = BasicEnvSettings()
    return redis.from_url(settings.REDIS_URL, decode_responses=True)


def _event_inner_payload(event_payload: Dict[str, Any]) -> Dict[str, Any]:
    payload = event_payload.get("payload")
    return payload if isinstance(payload, dict) else event_payload


def is_market_analysis_intent(message: str) -> bool:
    text = str(message or "").lower()
    keywords = [
        "行情",
        "走势",
        "做单",
        "开单",
        "多空",
        "做多",
        "做空",
        "买入",
        "卖出",
        "止盈",
        "止损",
        "仓位",
        "eth",
        "btc",
        "usdt",
        "price",
        "market",
        "long",
        "short",
        "trade",
    ]
    return any(keyword in text for keyword in keywords)


def extract_requested_symbol(message: str) -> Optional[str]:
    text = str(message or "").lower()
    explicit = re.search(r"\b([a-z]{2,12})[\s_/-]*(usdt|usd|usdc)\b", text)
    if explicit:
        base = explicit.group(1).upper()
        quote = explicit.group(2).upper()
        return f"{base}_{quote}"
    aliases = [
        ("bitcoin", "BTC_USDT"),
        ("btc", "BTC_USDT"),
        ("比特币", "BTC_USDT"),
        ("比特幣", "BTC_USDT"),
        ("大饼", "BTC_USDT"),
        ("ethereum", "ETH_USDT"),
        ("ether", "ETH_USDT"),
        ("eth", "ETH_USDT"),
        ("以太坊", "ETH_USDT"),
    ]
    for alias, symbol in aliases:
        if alias in text:
            return symbol
    return None


def extract_requested_timeframe(message: str) -> Optional[str]:
    text = str(message or "").lower()
    explicit_patterns = [
        (r"(?<!\d)([1-9]\d*)\s*d(?![a-z0-9])", "d"),
        (r"(?<!\d)([1-9]\d*)\s*h(?![a-z0-9])", "h"),
        (r"(?<!\d)([1-9]\d*)\s*m(?![a-z0-9])", "m"),
        (r"(?<!\d)([1-9]\d*)\s*w(?![a-z0-9])", "w"),
        (r"([1-9]\d*)\s*日\s*(?:线|k|k线|时间周期|周期)?", "d"),
        (r"([1-9]\d*)\s*天\s*(?:线|k|k线|时间周期|周期)?", "d"),
        (r"([1-9]\d*)\s*小时\s*(?:线|k|k线|时间周期|周期)?", "h"),
        (r"([1-9]\d*)\s*分钟\s*(?:线|k|k线|时间周期|周期)?", "m"),
    ]
    for pattern, unit in explicit_patterns:
        match = re.search(pattern, text)
        if match:
            return f"{int(match.group(1))}{unit}"
    aliases = [
        ("日线", "1d"),
        ("日k", "1d"),
        ("日 k", "1d"),
        ("daily", "1d"),
        ("day timeframe", "1d"),
        ("天线", "1d"),
        ("周线", "1w"),
        ("weekly", "1w"),
        ("小时线", "1h"),
        ("1小时", "1h"),
        ("hourly", "1h"),
        ("分钟线", "1m"),
    ]
    for alias, timeframe in aliases:
        if alias in text:
            return timeframe
    return None


def resolve_recent_requested_symbol(message: str, recent_messages: List[str] | None = None) -> Optional[str]:
    current = extract_requested_symbol(message)
    if current:
        return current
    for previous in recent_messages or []:
        symbol = extract_requested_symbol(previous)
        if symbol:
            return symbol
    return None


def choose_market_tool_timeframe(
    message: str,
    requested_timeframe: Optional[str],
    default_timeframe: Optional[str],
) -> str:
    if requested_timeframe:
        return requested_timeframe
    text = str(message or "").lower()
    if re.search(r"\b\d{1,2}:\d{2}\b", text) or "左右" in text:
        return "5m"
    return default_timeframe or "1h"


def choose_market_tool_limit(message: str, timeframe: str) -> int:
    text = str(message or "").lower()
    if timeframe in {"1m", "3m", "5m", "15m"} and (re.search(r"\b\d{1,2}:\d{2}\b", text) or "左右" in text):
        return 200
    return 30


def _timeframe_timedelta(timeframe: str) -> timedelta:
    match = re.match(r"^\s*([1-9]\d*)\s*([mhdw])\s*$", str(timeframe or "1h").lower())
    if not match:
        return timedelta(hours=1)
    value = int(match.group(1))
    unit = match.group(2)
    if unit == "m":
        return timedelta(minutes=value)
    if unit == "h":
        return timedelta(hours=value)
    if unit == "d":
        return timedelta(days=value)
    if unit == "w":
        return timedelta(weeks=value)
    return timedelta(hours=1)


def candle_window_is_stale(
    latest_timestamp: Optional[datetime],
    timeframe: str,
    *,
    now: Optional[datetime] = None,
) -> bool:
    if latest_timestamp is None:
        return True
    current = now or datetime.now(timezone.utc)
    latest = latest_timestamp
    if latest.tzinfo is None:
        latest = latest.replace(tzinfo=timezone.utc)
    return current - latest > (_timeframe_timedelta(timeframe) * 2)


def build_chat_honesty_guard() -> str:
    return (
        "QuantAgent evidence and honesty rules:\n"
        "- Do not invent prices, candles, indicators, news, positions, backtests, or PnL.\n"
        "- Only state specific market prices or indicator values when they appear in market_context or a tool result.\n"
        "- If market_context or tool result is missing or insufficient, say that the data is insufficient and ask QuantAgent to run a market tool.\n"
        "- When giving market or trade analysis, cite data source, symbol, timeframe, candle window, latest close, and risk assumptions.\n"
        "- Do not claim that a strategy, backtest, or calculation is verified unless QuantAgent provided the corresponding result.\n"
        "- OpenClaw may explain signals and research ideas, but it must not request direct order execution or bypass QuantAgent risk control."
    )


def summarize_context_evidence(context: Dict[str, Any] | None) -> Dict[str, Any]:
    context = context or {}
    market = context.get("market_context") if isinstance(context.get("market_context"), dict) else {}
    candles = market.get("candles") if isinstance(market.get("candles"), list) else []
    latest = candles[-1] if candles and isinstance(candles[-1], dict) else {}
    news = context.get("news_context") if isinstance(context.get("news_context"), dict) else {}
    news_events = news.get("events") if isinstance(news.get("events"), list) else []
    latest_news = news_events[0] if news_events and isinstance(news_events[0], dict) else {}
    profile = news.get("profile") if isinstance(news.get("profile"), dict) else {}
    account = context.get("account_context") if isinstance(context.get("account_context"), dict) else {}
    strategy_context = context.get("strategy_context") if isinstance(context.get("strategy_context"), dict) else {}
    active_strategy = strategy_context.get("active") if isinstance(strategy_context.get("active"), dict) else {}
    return {
        "market": {
            "provider": market.get("provider"),
            "exchange": market.get("exchange"),
            "scenario": market.get("scenario"),
            "symbol": market.get("symbol"),
            "timeframe": market.get("timeframe"),
            "window_candles": market.get("window_candles") or len(candles),
            "window_start": market.get("window_start"),
            "window_end": market.get("window_end"),
            "latest_close": latest.get("close"),
            "latest_time": latest.get("time"),
            "close_change_pct": market.get("close_change_pct"),
        },
        "news": {
            "profile": profile.get("name"),
            "mode": profile.get("mode") or news.get("mode"),
            "event_count": len(news_events),
            "latest_headline": latest_news.get("headline"),
            "latest_sentiment": latest_news.get("sentiment"),
        },
        "account": {
            "currency": account.get("currency"),
            "current_cash": account.get("current_cash"),
            "realized_pnl": account.get("realized_pnl"),
            "total_fees": account.get("total_fees"),
        },
        "strategy": {
            "active_id": active_strategy.get("id"),
            "active_name": active_strategy.get("name"),
            "active_version": active_strategy.get("version"),
            "active_status": active_strategy.get("status"),
        },
    }


def summarize_tool_evidence(tool_name: str, result: Dict[str, Any] | None) -> Dict[str, Any]:
    if tool_name in {"market_get_snapshot", "market_get_candles"}:
        return summarize_context_evidence({"market_context": result}).get("market") or {}
    if tool_name == "news_get_recent":
        return summarize_context_evidence({"news_context": result}).get("news") or {}
    if tool_name == "portfolio_get_paper_state":
        return summarize_context_evidence({"account_context": result}).get("account") or {}
    return {"summary": result}


def _conversation_text(event_type: str, payload: Dict[str, Any]) -> str:
    if event_type == "chat_user_message":
        return str(payload.get("message") or "")
    if event_type == "chat_status":
        return str(payload.get("message") or "Sandbox received chat task.")
    if event_type == "chat_response":
        message = payload.get("message")
        if isinstance(message, str) and message.strip():
            return message.strip()
        raw = payload.get("raw")
        if isinstance(raw, dict):
            raw_message = raw.get("message") or raw.get("error")
            if isinstance(raw_message, str):
                return raw_message
        return _extract_openclaw_text(payload) or json.dumps(payload, ensure_ascii=False)[:2000]
    if event_type == "strategy_authoring_requested":
        inner = payload.get("payload") if isinstance(payload.get("payload"), dict) else payload
        request = inner.get("user_request") or inner.get("objective") or "Python strategy authoring requested."
        return f"Strategy authoring requested: {request}"
    if event_type == "strategy_artifact_written":
        return f"Strategy artifact written: {payload.get('artifact_path') or payload.get('path') or '(missing path)'}"
    if event_type == "strategy_source_loaded":
        return f"QuantAgent loaded Python strategy source: {payload.get('strategy_id')}"
    if event_type == "strategy_validation_failed":
        return "Strategy validation failed: " + json.dumps(payload.get("errors") or payload, ensure_ascii=False)[:1200]
    if event_type == "tool_requested":
        return f"Tool requested: {payload.get('tool_name')}"
    if event_type == "tool_result":
        evidence = payload.get("evidence_summary")
        if isinstance(evidence, dict):
            return f"Tool result: {payload.get('tool_name')}\n" + json.dumps(evidence, ensure_ascii=False)[:1600]
        return f"Tool result: {payload.get('tool_name')}\n" + json.dumps(payload.get("result") or {}, ensure_ascii=False)[:1600]
    if event_type == "strategy_auto_revision_requested":
        return "Strategy correction requested after validation failure: " + json.dumps(payload.get("errors") or [], ensure_ascii=False)[:1000]
    if event_type == "strategy_auto_revision_exhausted":
        return "Automatic strategy correction stopped: " + str(payload.get("reason") or "retry limit reached")
    if event_type == "strategy_sdk_contract_sent":
        return f"QuantAgent supplied strategy SDK contract v{payload.get('sdk_version')} to OpenClaw."
    if event_type == "bot_context_prepared":
        evidence = payload.get("evidence_summary")
        if isinstance(evidence, dict):
            market = evidence.get("market") or {}
            news = evidence.get("news") or {}
            account = evidence.get("account") or {}
            strategy = evidence.get("strategy") or {}
            return (
                "QuantAgent prepared evidence for this request.\n"
                f"Market: {market.get('symbol')} {market.get('timeframe')} "
                f"{market.get('provider')}/{market.get('exchange') or market.get('scenario')} "
                f"{market.get('window_candles')} candles "
                f"{market.get('window_start')} -> {market.get('window_end')}, "
                f"latest_close={market.get('latest_close')}, change={market.get('close_change_pct')}%.\n"
                f"News: {news.get('event_count')} events, latest={news.get('latest_headline')}, sentiment={news.get('latest_sentiment')}.\n"
                f"Account: cash={account.get('current_cash')} {account.get('currency') or ''}, pnl={account.get('realized_pnl')}.\n"
                f"Strategy: {strategy.get('active_name') or 'none'} {strategy.get('active_version') or ''}."
            )
        return "QuantAgent prepared market, news, account, strategy and risk context for this request."
    if event_type == "news_context_attached":
        return "QuantAgent attached News plugin context to this request."
    if event_type in {"strategy_backtest_failed", "strategy_candidate_created"}:
        return json.dumps(payload, ensure_ascii=False)[:2000]
    return str(payload.get("message") or payload.get("error") or "")


def _conversation_role(event_type: str) -> str:
    if event_type == "chat_user_message":
        return "user"
    if event_type == "chat_status":
        return "status"
    if event_type == "chat_response":
        return "assistant"
    if event_type in {"strategy_artifact_written", "strategy_source_loaded", "strategy_candidate_created"}:
        return "assistant"
    return "system"


def _conversation_openclaw_meta(payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    summary = payload.get("_openclaw_meta_summary")
    if isinstance(summary, dict):
        return summary
    meta = payload.get("_openclaw_meta")
    if not isinstance(meta, dict):
        return None
    agent_meta = meta.get("agentMeta") if isinstance(meta.get("agentMeta"), dict) else {}
    return {
        "model": agent_meta.get("model"),
        "provider": agent_meta.get("provider"),
        "session_id": agent_meta.get("sessionId"),
        "session_file": agent_meta.get("sessionFile"),
        "duration_ms": meta.get("durationMs"),
        "usage": agent_meta.get("lastCallUsage") or agent_meta.get("usage"),
        "stop_reason": meta.get("stopReason"),
    }


def _conversation_payload_summary(payload: Dict[str, Any]) -> Dict[str, Any]:
    summary = {key: value for key, value in payload.items() if key not in {"_openclaw_meta", "raw"}}
    if isinstance(payload.get("raw"), dict):
        raw = payload["raw"]
        summary["raw"] = {
            key: value
            for key, value in raw.items()
            if key not in {"_openclaw_meta", "finalPromptText", "systemPromptReport", "systemPrompt"}
        }
    return summary


def _extract_openclaw_text(record: Dict[str, Any]) -> str:
    texts: List[str] = []
    for key in ("finalAssistantVisibleText", "finalAssistantRawText", "text", "content", "output"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            texts.append(value.strip())

    message = record.get("message")
    if isinstance(message, str) and message.strip():
        texts.append(message.strip())
    elif isinstance(message, dict):
        for key in ("text", "content", "message"):
            value = message.get(key)
            if isinstance(value, str) and value.strip():
                texts.append(value.strip())

    payloads = record.get("payloads")
    if isinstance(payloads, list):
        for payload in payloads:
            if not isinstance(payload, dict):
                continue
            for key in ("text", "content", "message"):
                value = payload.get(key)
                if isinstance(value, str) and value.strip():
                    texts.append(value.strip())

    return "\n".join(texts)[:6000]


def _compact_openclaw_record(record: Dict[str, Any], line_no: int) -> Dict[str, Any]:
    usage = record.get("usage") or record.get("responseUsage")
    message = record.get("message")
    role = record.get("role")
    if not role and isinstance(message, dict):
        role = message.get("role")
    return {
        "line": line_no,
        "timestamp": record.get("timestamp") or record.get("createdAt") or record.get("created_at"),
        "type": record.get("type") or record.get("event") or record.get("kind"),
        "role": role,
        "model": record.get("model") or record.get("modelLabel") or record.get("runtimeModel"),
        "text": _extract_openclaw_text(record),
        "usage": usage if isinstance(usage, dict) else None,
    }


def _openclaw_state_root(bot_id: str) -> Path:
    return Path(os.getcwd()) / "data" / "openclaw" / "bots" / str(bot_id)


def _openclaw_session_dirs(root: Path) -> List[Path]:
    dirs = []
    legacy = root / "sessions"
    if legacy.exists():
        dirs.append(legacy)
    agents_root = root / "agents"
    if agents_root.exists():
        for path in sorted(agents_root.glob("*/sessions")):
            if path.exists():
                dirs.append(path)
    return dirs


def _read_openclaw_transcripts(bot_id: str, max_files: int = 5, max_records: int = 80) -> Dict[str, Any]:
    root = _openclaw_state_root(bot_id)
    session_dirs = _openclaw_session_dirs(root)
    result: Dict[str, Any] = {
        "state_dir": str(root),
        "exists": root.exists(),
        "sessions_dir_exists": bool(session_dirs),
        "session_dirs": [str(path) for path in session_dirs],
        "transcripts": [],
        "errors": [],
    }
    if not session_dirs:
        return result

    transcript_paths = sorted(
        [path for sessions_dir in session_dirs for path in sessions_dir.glob("*.jsonl")],
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )[:max_files]
    for path in transcript_paths:
        records: deque[Dict[str, Any]] = deque(maxlen=max_records)
        try:
            with path.open("r", encoding="utf-8") as handle:
                for line_no, line in enumerate(handle, start=1):
                    if not line.strip():
                        continue
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError as exc:
                        result["errors"].append({"file": path.name, "line": line_no, "error": str(exc)})
                        continue
                    if isinstance(record, dict):
                        compact = _compact_openclaw_record(record, line_no)
                        if compact.get("text") or compact.get("usage") or compact.get("type"):
                            records.append(compact)
        except Exception as exc:
            result["errors"].append({"file": path.name, "error": str(exc)})
            continue
        result["transcripts"].append(
            {
                "file": str(path.relative_to(root)) if path.is_relative_to(root) else path.name,
                "updated_at": datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat(),
                "records": list(records),
            }
        )
    return result


def _decimal_to_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _estimate_trade_pnl(trade: TradeLog, latest_prices: Dict[str, float]) -> Optional[float]:
    if trade.pnl_percent is not None:
        return float(trade.pnl_percent)

    latest_price = latest_prices.get(trade.symbol)
    entry_price = _decimal_to_float(trade.entry_price)
    if latest_price is None or not entry_price:
        return None

    if trade.direction == "LONG":
        return ((latest_price - entry_price) / entry_price) * 100
    if trade.direction == "SHORT":
        return ((entry_price - latest_price) / entry_price) * 100
    return None


def _serialize_token_usage(row: BotTokenUsage) -> Dict[str, Any]:
    return {
        "id": str(row.id),
        "session_key": row.session_key,
        "session_id": row.session_id,
        "model": row.model,
        "input_tokens": row.input_tokens,
        "output_tokens": row.output_tokens,
        "cache_read_tokens": row.cache_read_tokens,
        "cache_write_tokens": row.cache_write_tokens,
        "total_tokens": row.total_tokens,
        "cost_usd": _decimal_to_float(row.cost_usd),
        "source": row.source,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


async def _active_strategy_summary(bot: BotInstance) -> Optional[Dict[str, Any]]:
    strategy = await BotStrategy.filter(bot=bot, is_active=True).order_by("-updated_at").first()
    if not strategy:
        return None
    version = await latest_strategy_version(strategy)
    backtest = await latest_backtest_for_version(version)
    return serialize_strategy(strategy, version, backtest)


async def _paper_account_summary(bot: BotInstance) -> Dict[str, Any]:
    account = await ensure_paper_account(bot)
    return serialize_paper_account(account)


async def _market_context_for_bot(
    bot: BotInstance,
    limit: int = 80,
    timeframe_override: Optional[str] = None,
    symbol_override: Optional[str] = None,
) -> Dict[str, Any]:
    config = await resolve_bot_market_config_async(bot)
    symbol = str(symbol_override or config.get("symbol") or (bot.allowed_symbols or ["ETH_USDT"])[0]).upper().replace("/", "_")
    timeframe = str(timeframe_override or config.get("timeframe") or "1h").lower()
    exchange = "mock" if config.get("provider") == "mock" else str(config.get("exchange") or "okx")
    if config.get("provider") == "mock":
        from quantagent.services.market_data import ensure_mock_candles

        await ensure_mock_candles(
            symbol,
            timeframe,
            max(260, min(limit, 200)),
            scenario=config.get("scenario"),
            seed=config.get("seed"),
        )
    else:
        existing_count = await MarketCandle.filter(symbol=symbol, timeframe=timeframe, exchange=exchange).count()
        latest_row = await MarketCandle.filter(symbol=symbol, timeframe=timeframe, exchange=exchange).order_by("-timestamp").first()
        if existing_count < min(limit, 30) or candle_window_is_stale(latest_row.timestamp if latest_row else None, timeframe):
            from quantagent.services.market_data import fetch_public_candles

            await fetch_public_candles(symbol, timeframe, max(80, min(limit, 300)), exchange_id=exchange)
    query = MarketCandle.filter(symbol=symbol, timeframe=timeframe, exchange=exchange)
    rows = list(reversed(await query.order_by("-timestamp").limit(max(1, min(limit, 200)))))
    candles = [
        {
            "time": row.timestamp.isoformat() if row.timestamp else None,
            "open": float(row.open),
            "high": float(row.high),
            "low": float(row.low),
            "close": float(row.close),
            "volume": float(row.volume),
        }
        for row in rows
    ]
    trend_pct = None
    if len(candles) >= 2 and candles[0]["close"]:
        trend_pct = round((candles[-1]["close"] - candles[0]["close"]) / candles[0]["close"] * 100, 6)
    return {
        "provider": config.get("provider", "ccxt"),
        "exchange": exchange,
        "scenario": config.get("scenario") if config.get("provider") == "mock" else None,
        "symbol": symbol,
        "timeframe": timeframe,
        "window_candles": len(candles),
        "window_start": candles[0]["time"] if candles else None,
        "window_end": candles[-1]["time"] if candles else None,
        "close_change_pct": trend_pct,
        "candles": candles,
    }


async def _bot_context_packet(bot: BotInstance) -> Dict[str, Any]:
    market_context = await _market_context_for_bot(bot, limit=20)
    news_context = await news_context_for_bot(bot, market_context.get("symbol"), limit=5)
    strategies = await BotStrategy.filter(bot=bot).order_by("-updated_at").limit(3)
    strategy_rows = []
    for strategy in strategies:
        version = await latest_strategy_version(strategy)
        backtest = await latest_backtest_for_version(version)
        metrics = backtest.metrics or {} if backtest else {}
        strategy_rows.append(
            {
                "id": str(strategy.id),
                "name": strategy.name,
                "status": strategy.status.value if hasattr(strategy.status, "value") else str(strategy.status),
                "is_active": strategy.is_active,
                "version": version.version if version else None,
                "timeframe": version.timeframe if version else None,
                "symbols": version.symbols if version else [],
                "latest_backtest": (
                    {
                        "status": (
                            backtest.status.value if hasattr(backtest.status, "value") else str(backtest.status)
                        ),
                        "net_return_pct": metrics.get("net_return_pct", metrics.get("total_return_pct")),
                        "max_drawdown_pct": metrics.get("max_drawdown_pct"),
                        "trade_count": backtest.trade_count,
                        "win_rate": backtest.win_rate,
                        "leverage": metrics.get("leverage"),
                        "data_provider": metrics.get("data_provider"),
                        "mock_scenario": metrics.get("mock_scenario"),
                    }
                    if backtest
                    else None
                ),
            }
        )
    active_strategy = next((row for row in strategy_rows if row["is_active"]), None)
    return {
        "market_context": market_context,
        "news_context": news_context,
        "account_context": await _paper_account_summary(bot),
        "strategy_context": {"recent": strategy_rows, "active": active_strategy},
        "risk_context": _normalize_risk_config(bot.risk_config or {}),
    }


async def _get_bot_or_404(bot_id: str) -> BotInstance:
    bot = await BotInstance.get_or_none(id=bot_id)
    if not bot:
        raise HTTPException(status_code=404, detail="Bot not found")
    return bot


async def _get_strategy_or_404(bot: BotInstance, strategy_id: str) -> BotStrategy:
    strategy = await BotStrategy.get_or_none(id=strategy_id, bot=bot)
    if not strategy:
        raise HTTPException(status_code=404, detail="Strategy not found")
    return strategy


async def _record_event(bot: BotInstance, event_type: str, payload: Dict[str, Any]):
    await BotEventLog.create(id=uuid.uuid4(), bot=bot, event_type=event_type, payload=payload)


async def _backtest_task_payload(
    bot: BotInstance,
    strategy: BotStrategy,
    version: Any,
    backtest: BacktestRun,
) -> Dict[str, Any]:
    model_routing = await resolve_model_routing(str(bot.model_group_id) if bot.model_group_id else None)
    return {
        "bot": {"id": str(bot.id), "name": bot.name, "mode": bot.mode.value if hasattr(bot.mode, "value") else bot.mode},
        "parent_strategy_id": str(strategy.id),
        "change_origin": "auto_revision",
        "strategy": serialize_strategy(strategy, version, backtest),
        "backtest": serialize_backtest(backtest),
        "scene": "backtest_optimization",
        "model_routing": model_routing,
        "expectation": (
            "Review this backtest. If it is weak, explain likely causes. "
            "If revision is needed, write a new QuantAgent Python strategy artifact and return strategy_artifact_written. "
            "Do not request direct execution or modify active strategy."
        ),
    }


async def _strategy_brief(bot: BotInstance) -> Dict[str, Any]:
    model_routing = await resolve_model_routing(str(bot.model_group_id) if bot.model_group_id else None)
    context_packet = await _bot_context_packet(bot)
    return {
        "bot": await _serialize_bot_async(bot),
        "objective": "Write a QuantAgent Python strategy file for medium/long-term crypto contract research.",
        "default_timeframe": "1h",
        "scene": "strategy_research",
        "model_routing": model_routing,
        "context": context_packet,
        "sdk_contract": strategy_sdk_contract(bot.risk_config or {}),
        "available_fields": ["open", "high", "low", "close", "volume", "spread", "news_sentiment"],
        "allowed_indicators": ["pandas-ta-classic: ema, sma, rsi, macd, atr, bollinger"],
        "output_contract": (
            "Write a Python file at strategies/{request_id}/strategy.py using quantagent_strategy. "
            "Return JSON with type=strategy_artifact_written and artifact_path. Do not return Markdown as the strategy."
        ),
        "tooling": {
            "artifact_event": "strategy_artifact_written",
            "sdk": "quantagent_strategy",
            "available_research_tools": [
                "market_get_snapshot",
                "market_get_candles",
                "news_get_recent",
                "portfolio_get_paper_state",
                "strategy_validate_artifact",
                "strategy_backtest_artifact",
            ],
            "constraints": [
                "Do not request direct order execution.",
                "Do not bypass QuantAgent risk control.",
                "Use timeframe 1h by default unless the strategy explains a different choice.",
                "Use pandas-ta-classic through ctx.ta or quantagent_strategy.ta.",
                "Define STRATEGY = StrategyMeta(...) and generate_signal(ctx) -> Signal; ctx.data contains candles through the current close.",
                "Signal accepts action BUY/SELL/HOLD or direction SignalDirection.LONG/SHORT/NEUTRAL.",
                "Include invalid market conditions, leverage, stop loss, and take profit.",
            ],
        },
    }


def _looks_like_strategy_authoring_request(message: str) -> bool:
    text = str(message or "").lower()
    deny_phrases = [
        "do not create",
        "do not modify",
        "do not change",
        "without creating",
        "without modifying",
        "\u4e0d\u8981\u521b\u5efa",
        "\u4e0d\u8981\u4fee\u6539",
        "\u4e0d\u8981\u66f4\u65b0",
        "\u4e0d\u8981\u5199",
    ]
    if any(phrase in text for phrase in deny_phrases):
        return False
    action_terms = [
        "write",
        "create",
        "generate",
        "revise",
        "update",
        "change",
        "switch",
        "optimize",
        "\u751f\u6210",
        "\u7f16\u5199",
        "\u5199\u4e00\u4e2a",
        "\u521b\u5efa",
        "\u4fee\u8ba2",
        "\u66f4\u65b0",
        "\u6539\u6210",
        "\u6362\u6210",
        "\u4f18\u5316",
    ]
    strategy_terms = [
        "strategy",
        "indicator",
        "ema",
        "macd",
        "rsi",
        "\u7b56\u7565",
        "\u6307\u6807",
    ]
    return any(term in text for term in action_terms) and any(term in text for term in strategy_terms)


def _looks_like_strategy_revision_request(message: str) -> bool:
    text = str(message or "").lower()
    revision_terms = [
        "revise",
        "update",
        "change",
        "switch",
        "optimize",
        "\u4fee\u8ba2",
        "\u66f4\u65b0",
        "\u6539\u6210",
        "\u6362\u6210",
        "\u4f18\u5316",
    ]
    return any(term in text for term in revision_terms)


async def _enqueue_strategy_authoring(
    bot: BotInstance,
    user_request: str | None = None,
    parent_strategy_id: str | None = None,
) -> Dict[str, Any]:
    brief = await _strategy_brief(bot)
    request_id = str(uuid.uuid4())
    brief["request_id"] = request_id
    if user_request:
        brief["user_request"] = user_request
    if parent_strategy_id:
        brief["parent_strategy_id"] = parent_strategy_id
    brief["change_origin"] = "openclaw"
    event = {
        "id": request_id,
        "type": "strategy_authoring_request",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "payload": brief,
    }
    client = _redis_client()
    client.rpush(f"qa:tasks:{bot.id}", json.dumps(event, ensure_ascii=False))
    await _record_event(
        bot,
        "strategy_sdk_contract_sent",
        {"request_id": request_id, "sdk_version": brief["sdk_contract"]["sdk_version"]},
    )
    await _record_event(
        bot,
        "bot_context_prepared",
        {"request_id": request_id, "context": brief["context"]},
    )
    await _record_event(
        bot,
        "news_context_attached",
        {"request_id": request_id, "news_context": brief["context"]["news_context"]},
    )
    await _record_event(bot, "strategy_authoring_requested", event)
    return event


async def _enqueue_backtest_result(
    bot: BotInstance,
    strategy: BotStrategy,
    version: Any,
    backtest: BacktestRun,
    force: bool = False,
) -> bool:
    status = bot.status.value if hasattr(bot.status, "value") else bot.status
    if status != BotStatus.RUNNING.value and not force:
        await _record_event(
            bot,
            "backtest_result_pending_delivery",
            {
                "strategy_id": str(strategy.id),
                "backtest_id": str(backtest.id),
                "reason": "Bot is not running; latest backtest will be sent on next start.",
            },
        )
        return False

    event = {
        "id": str(uuid.uuid4()),
        "type": "backtest_result",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "payload": await _backtest_task_payload(bot, strategy, version, backtest),
    }
    client = _redis_client()
    client.rpush(f"qa:tasks:{bot.id}", json.dumps(event, ensure_ascii=False))
    await _record_event(bot, "backtest_result_enqueued", event)
    return True


async def _enqueue_latest_backtest_result(bot: BotInstance) -> None:
    strategy = await BotStrategy.filter(bot=bot).order_by("-updated_at").first()
    if not strategy:
        return
    version = await latest_strategy_version(strategy)
    backtest = await latest_backtest_for_version(version)
    if not version or not backtest:
        return
    await _enqueue_backtest_result(bot, strategy, version, backtest, force=True)


@router.get("/")
async def list_bots():
    bots = await BotInstance.all().order_by("-created_at")
    active_strategies = await asyncio.gather(*[_active_strategy_summary(bot) for bot in bots])
    paper_accounts = await asyncio.gather(*[_paper_account_summary(bot) for bot in bots])
    data = []
    for bot, active_strategy, paper_account in zip(bots, active_strategies, paper_accounts):
        row = await _serialize_bot_async(bot)
        row["active_strategy"] = active_strategy
        row["paper_account"] = paper_account
        data.append(row)
    return {"status": "success", "data": data}


@router.get("/personas")
async def list_bot_personas():
    return {"status": "success", "data": persona_presets_from_config(read_quantagent_config())}


@router.put("/personas")
async def update_bot_personas(payload: PersonaLibraryPayload):
    library = normalize_persona_library(payload.model_dump())
    config = write_quantagent_config({"persona_library": library})
    return {"status": "success", "data": persona_presets_from_config(config)}


@router.post("/")
async def create_bot(payload: BotPayload):
    persona_config = normalize_persona_config(payload.persona_config if _payload_field_was_set(payload, "persona_config") else None)
    system_prompt = compose_system_prompt(persona_config, payload.system_prompt)
    risk_config = {**_normalize_risk_config(payload.risk_config), "display_color": await assign_bot_color()}
    paper_config = serialize_paper_config(normalize_paper_config(payload.paper_config, risk_config))
    try:
        bot = await BotInstance.create(
            id=uuid.uuid4(),
            name=payload.name,
            description=payload.description,
            system_prompt=system_prompt,
            mode=payload.mode,
            status=BotStatus.STOPPED,
            active_plugins=[],
            model_group_id=payload.model_group_id,
            exchange_adapter_id=payload.exchange_adapter_id if payload.mode == BotMode.LIVE else None,
            live_gate_status=LiveGateStatus.UNCONFIGURED,
            allowed_symbols=_normalize_symbols(payload.allowed_symbols),
            data_source_id=payload.data_source_id,
            market_config=normalize_market_config(payload.market_config),
            news_config=normalize_news_config(payload.news_config),
            paper_config=paper_config,
            risk_config=risk_config,
        )
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail=f"Bot create failed: {exc}")
    write_bot_file_config(
        str(bot.id),
        {
            "name": bot.name,
            "mode": bot.mode.value if hasattr(bot.mode, "value") else bot.mode,
            "runtime_config": normalize_bot_runtime_config(payload.runtime_config),
            "persona_config": persona_config,
            "data_source_id": str(bot.data_source_id) if getattr(bot, "data_source_id", None) else None,
            "market_config": bot.market_config,
            "news_config": bot.news_config,
            "paper_config": bot.paper_config,
            "risk_config": bot.risk_config,
            "model_group_id": str(bot.model_group_id) if bot.model_group_id else None,
            "exchange_adapter_id": str(bot.exchange_adapter_id) if getattr(bot, "exchange_adapter_id", None) else None,
        },
    )
    _sync_bot_workspace(bot)
    data = await _serialize_bot_async(bot)
    data["paper_account"] = serialize_paper_account(await ensure_paper_account(bot))
    return {"status": "success", "data": data}


@router.put("/{bot_id}/persona")
async def update_bot_persona(bot_id: str, payload: BotPersonaPayload):
    bot = await _get_bot_or_404(bot_id)
    status = bot.status.value if hasattr(bot.status, "value") else bot.status
    if status == BotStatus.RUNNING.value:
        raise HTTPException(status_code=400, detail="Stop the bot before editing its persona")
    persona_config = normalize_persona_config(payload.model_dump())
    bot.system_prompt = compose_system_prompt(persona_config)
    await bot.save()
    file_config = write_bot_file_config(str(bot.id), {"persona_config": persona_config, "name": bot.name})
    workspace_status = _sync_bot_workspace(bot, file_config)
    data = await _serialize_bot_async(bot)
    data["workspace_status"] = workspace_status
    return {"status": "success", "data": data}


@router.get("/{bot_id}/workspace-docs")
async def get_bot_workspace_docs(bot_id: str):
    bot = await _get_bot_or_404(bot_id)
    state_dir = openclaw_state_dir(str(bot.id))
    return {
        "status": "success",
        "data": {
            "bot_id": str(bot.id),
            "state_dir": str(state_dir),
            "documents": workspace_document_status(state_dir),
        },
    }


@router.post("/{bot_id}/workspace-docs/sync")
async def sync_bot_workspace_docs(bot_id: str):
    bot = await _get_bot_or_404(bot_id)
    return {"status": "success", "data": _sync_bot_workspace(bot)}


@router.get("/{bot_id}")
async def get_bot(bot_id: str):
    bot = await _get_bot_or_404(bot_id)
    data = await _serialize_bot_async(bot)
    data["active_strategy"] = await _active_strategy_summary(bot)
    data["paper_account"] = await _paper_account_summary(bot)
    return {"status": "success", "data": data}


async def _with_locked_bot(bot_id: str, operation, *args):
    async with in_transaction():
        bot = await BotInstance.select_for_update().get_or_none(id=bot_id)
        if not bot:
            raise HTTPException(404, "Bot not found.")
        try:
            return await operation(bot, *args)
        except HTTPException as exc:
            # Existing lifecycle operations persist their error status before an HTTP failure.
            failure = exc
    raise failure


@router.put("/{bot_id}")
async def update_bot(bot_id: str, payload: BotPayload, restart_if_running: bool = False):
    return await _with_locked_bot(bot_id, _update_locked_bot, payload, restart_if_running)


async def _update_locked_bot(bot: BotInstance, payload: BotPayload, restart_if_running: bool):
    bot_id = str(bot.id)
    if await AgentGroupBinding.filter(bot_id=bot.id).exists():
        raise HTTPException(409, "Stop, flatten and unbind the group Bot before changing its configuration.")
    status = bot.status.value if hasattr(bot.status, "value") else bot.status
    was_running = status == BotStatus.RUNNING.value
    if was_running and not restart_if_running:
        raise HTTPException(status_code=400, detail="Stop the bot before editing it")
    if was_running and payload.mode == BotMode.LIVE:
        raise HTTPException(status_code=400, detail="Running bots cannot be restarted into LIVE mode")
    if was_running:
        success, message = bot_manager.stop_bot(str(bot.id))
        if not success:
            raise HTTPException(status_code=500, detail=f"Bot config was not saved because stop failed: {message}")
        bot.status = BotStatus.STOPPED
        await bot.save()
        await _record_event(bot, "restart_requested", {"message": message, "stage": "stop_before_update"})

    prior_adapter_id = str(bot.exchange_adapter_id) if getattr(bot, "exchange_adapter_id", None) else None
    current_file_config = read_bot_file_config(str(bot.id))
    persona_config = normalize_persona_config(
        payload.persona_config if _payload_field_was_set(payload, "persona_config") else current_file_config.get("persona_config")
    )
    bot.name = payload.name
    bot.description = payload.description
    bot.system_prompt = compose_system_prompt(persona_config, payload.system_prompt)
    bot.mode = payload.mode
    bot.model_group_id = payload.model_group_id
    bot.data_source_id = payload.data_source_id
    bot.exchange_adapter_id = payload.exchange_adapter_id if payload.mode == BotMode.LIVE else None
    if payload.mode != BotMode.LIVE or prior_adapter_id != str(payload.exchange_adapter_id or ""):
        bot.live_gate_status = LiveGateStatus.UNCONFIGURED
        bot.armed_at = None
        bot.armed_by = None
    bot.allowed_symbols = _normalize_symbols(payload.allowed_symbols)
    bot.market_config = normalize_market_config(payload.market_config)
    bot.news_config = normalize_news_config(payload.news_config)
    risk_config = _normalize_risk_config(payload.risk_config or bot.risk_config)
    paper_input = payload.paper_config if _payload_field_was_set(payload, "paper_config") else getattr(bot, "paper_config", {})
    bot.paper_config = serialize_paper_config(normalize_paper_config(paper_input, risk_config))
    bot.risk_config = risk_config
    try:
        await bot.save()
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail=f"Bot update failed: {exc}")
    file_config = write_bot_file_config(
        str(bot.id),
        {
            "name": bot.name,
            "mode": bot.mode.value if hasattr(bot.mode, "value") else bot.mode,
            "runtime_config": normalize_bot_runtime_config(payload.runtime_config),
            "persona_config": persona_config,
            "data_source_id": str(bot.data_source_id) if getattr(bot, "data_source_id", None) else None,
            "market_config": bot.market_config,
            "news_config": bot.news_config,
            "paper_config": bot.paper_config,
            "risk_config": bot.risk_config,
            "model_group_id": str(bot.model_group_id) if bot.model_group_id else None,
            "exchange_adapter_id": str(bot.exchange_adapter_id) if getattr(bot, "exchange_adapter_id", None) else None,
        },
    )
    _sync_bot_workspace(bot, file_config)
    if was_running:
        try:
            restart_response = await start_bot(bot_id)
        except HTTPException as exc:
            bot = await _get_bot_or_404(bot_id)
            bot.status = BotStatus.ERROR
            await bot.save()
            await _record_event(bot, "restart_failed", {"message": exc.detail, "stage": "start_after_update"})
            raise HTTPException(status_code=500, detail=f"Bot config saved but restart failed: {exc.detail}")
        return {
            "status": "success",
            "message": "Bot config saved and sandbox restarted",
            "restarted": True,
            "data": restart_response.get("data"),
        }
    return {"status": "success", "restarted": False, "data": await _serialize_bot_async(bot)}


async def _live_readiness_data(bot: BotInstance) -> Dict[str, Any]:
    adapter = await ExchangeAdapter.get_or_none(id=bot.exchange_adapter_id) if getattr(bot, "exchange_adapter_id", None) else None
    active_strategy = await BotStrategy.filter(bot=bot, is_active=True).order_by("-updated_at").first()
    active_version = await latest_strategy_version(active_strategy) if active_strategy else None
    backtest_probe = bot
    if active_version:
        backtest_probe = type(
            "LiveReadinessBotProbe",
            (),
            {
                "risk_config": bot.risk_config or {},
                "active_strategy_version_id": str(active_version.id),
                "allowed_symbols": bot.allowed_symbols,
                "data_source_id": bot.data_source_id,
            },
        )()
    latest_compatible_backtest = await latest_backtest_for_bot_source(backtest_probe, active_version) if active_version else None
    passed_real_backtest = bool(
        latest_compatible_backtest
        and latest_compatible_backtest.status == BacktestStatus.PASSED
        and str((latest_compatible_backtest.metrics or {}).get("data_provider") or "ccxt") != "mock"
    )
    trade_count = await TradeLog.filter(bot=bot).count()
    ledger_count = await BotPaperLedgerEntry.filter(bot=bot).exclude(entry_type="INITIALIZE").count()
    position_count = await BotPaperPosition.filter(bot=bot).exclude(side="FLAT").count()
    paper_evidence = {
        "trade_count": trade_count,
        "ledger_count": ledger_count,
        "position_count": position_count,
        "pnl_updated": ledger_count > 0,
    }
    paper_verified = paper_execution_verified(paper_evidence)
    testnet_evidence = (adapter.testnet_verification_evidence if adapter and isinstance(adapter.testnet_verification_evidence, dict) else {}) or {}
    if adapter and adapter.testnet_verified_at:
        testnet_evidence.setdefault("verified_at", adapter.testnet_verified_at.isoformat())
        testnet_evidence.setdefault("exchange", adapter.exchange_code)
    testnet_verified = testnet_execution_verified(testnet_evidence)
    settings = BasicEnvSettings()
    blockers = live_arm_blockers(
        force_paper_trade=bool(settings.FORCE_PAPER_TRADE),
        emergency_stop=bool(settings.EMERGENCY_STOP),
        adapter_eligible=bool(adapter and adapter.eligible_for_live),
        strategy_passed=passed_real_backtest,
        paper_verified=paper_verified,
        testnet_verified=testnet_verified,
    )
    return {
        "bot_id": str(bot.id),
        "mode": bot.mode.value if hasattr(bot.mode, "value") else bot.mode,
        "exchange_adapter_id": str(adapter.id) if adapter else None,
        "adapter_name": adapter.name if adapter else None,
        "adapter_exchange_code": adapter.exchange_code if adapter else None,
        "strategy_passed_real_backtest": passed_real_backtest,
        "strategy_backtest_evidence": serialize_backtest(latest_compatible_backtest) if latest_compatible_backtest else None,
        "paper_verified": paper_verified,
        "paper_evidence": paper_evidence,
        "testnet_verified": testnet_verified,
        "testnet_evidence": testnet_evidence,
        "eligible_for_live": bool(adapter and adapter.eligible_for_live),
        "force_paper_trade": bool(settings.FORCE_PAPER_TRADE),
        "emergency_stop": bool(settings.EMERGENCY_STOP),
        "blockers": blockers,
        "execution_config": live_execution_config(bot.risk_config or {}),
        "live_gate_status": bot.live_gate_status.value if hasattr(bot.live_gate_status, "value") else bot.live_gate_status,
    }


@router.put("/{bot_id}/execution-config")
async def update_bot_execution_config(bot_id: str, payload: ExecutionConfigPayload):
    bot = await _get_bot_or_404(bot_id)
    mode = bot.mode.value if hasattr(bot.mode, "value") else bot.mode
    if mode != BotMode.LIVE.value:
        raise HTTPException(status_code=400, detail="Execution adapters can only be bound to LIVE bots.")
    adapter = await ExchangeAdapter.get_or_none(id=payload.exchange_adapter_id) if payload.exchange_adapter_id else None
    if payload.exchange_adapter_id and not adapter:
        raise HTTPException(status_code=404, detail="Exchange adapter not found.")
    bot.exchange_adapter = adapter
    bot.live_gate_status = LiveGateStatus.BACKTEST_PENDING if adapter else LiveGateStatus.UNCONFIGURED
    bot.armed_at = None
    bot.armed_by = None
    await bot.save()
    await ExecutionAuditEvent.create(
        id=uuid.uuid4(),
        bot=bot,
        event_type="execution_adapter_bound",
        environment=ExecutionEnvironment.LIVE,
        payload={"exchange_adapter_id": str(adapter.id) if adapter else None},
    )
    return {"status": "success", "data": await _live_readiness_data(bot)}


@router.get("/{bot_id}/live-readiness")
async def get_live_readiness(bot_id: str):
    bot = await _get_bot_or_404(bot_id)
    return {"status": "success", "data": await _live_readiness_data(bot)}


@router.post("/{bot_id}/arm-live")
async def arm_live_bot(bot_id: str, payload: LiveArmPayload):
    bot = await _get_bot_or_404(bot_id)
    mode = bot.mode.value if hasattr(bot.mode, "value") else bot.mode
    if mode != BotMode.LIVE.value:
        raise HTTPException(status_code=400, detail="Only LIVE bots can be armed.")
    if not payload.confirmed:
        raise HTTPException(status_code=400, detail="Explicit live-risk confirmation is required.")
    readiness = await _live_readiness_data(bot)
    if readiness["blockers"]:
        bot.live_gate_status = LiveGateStatus.BLOCKED
        await bot.save()
        raise HTTPException(status_code=409, detail={"message": "LIVE readiness gates are not met.", "blockers": readiness["blockers"]})
    bot.live_gate_status = LiveGateStatus.ARMED
    bot.armed_at = datetime.now(timezone.utc).replace(tzinfo=None)
    bot.armed_by = payload.armed_by
    await bot.save()
    await ExecutionAuditEvent.create(
        id=uuid.uuid4(),
        bot=bot,
        event_type="live_armed",
        environment=ExecutionEnvironment.LIVE,
        payload={"armed_by": payload.armed_by, "execution_config": readiness["execution_config"]},
    )
    return {"status": "success", "data": await _live_readiness_data(bot)}


@router.get("/{bot_id}/orders")
async def list_bot_orders(bot_id: str):
    bot = await _get_bot_or_404(bot_id)
    intents = await LiveOrderIntent.filter(bot=bot).order_by("-created_at").limit(100)
    rows = []
    for intent in intents:
        orders = await LiveOrder.filter(intent=intent).order_by("created_at")
        rows.append(
            {
                "id": str(intent.id),
                "environment": intent.environment.value if hasattr(intent.environment, "value") else intent.environment,
                "symbol": intent.symbol,
                "direction": intent.direction,
                "leverage": intent.leverage,
                "position_size": float(intent.position_size),
                "stop_loss": float(intent.stop_loss),
                "take_profit": float(intent.take_profit),
                "status": intent.status,
                "rejection_reason": intent.rejection_reason,
                "orders": [
                    {
                        "id": str(order.id),
                        "exchange_order_id": order.exchange_order_id,
                        "role": order.order_role,
                        "side": order.side,
                        "type": order.order_type,
                        "amount": float(order.amount),
                        "price": float(order.price) if order.price is not None else None,
                        "reduce_only": order.reduce_only,
                        "status": order.status,
                    }
                    for order in orders
                ],
                "created_at": intent.created_at.isoformat() if intent.created_at else None,
            }
        )
    return {"status": "success", "data": rows}


@router.get("/{bot_id}/fills")
async def list_bot_fills(bot_id: str):
    bot = await _get_bot_or_404(bot_id)
    fills = await LiveFill.filter(order__intent__bot=bot).order_by("-created_at").limit(200)
    return {
        "status": "success",
        "data": [
            {
                "id": str(fill.id),
                "order_id": str(fill.order_id),
                "price": float(fill.price),
                "amount": float(fill.amount),
                "fee": float(fill.fee) if fill.fee is not None else None,
                "created_at": fill.created_at.isoformat() if fill.created_at else None,
            }
            for fill in fills
        ],
    }


@router.delete("/{bot_id}")
async def delete_bot(bot_id: str):
    return await _with_locked_bot(bot_id, _delete_locked_bot)


async def _delete_locked_bot(bot: BotInstance):
    if await AgentGroupBinding.filter(bot_id=bot.id).exists():
        raise HTTPException(409, "Unbind the group Bot before deleting it.")
    status = bot.status.value if hasattr(bot.status, "value") else bot.status
    if status == BotStatus.RUNNING.value:
        bot_manager.stop_bot(str(bot.id))
    await bot.delete()
    return {"status": "success", "message": "Bot deleted"}


@router.post("/{bot_id}/start")
async def start_bot(bot_id: str):
    return await _with_locked_bot(bot_id, _start_locked_bot)


async def _start_locked_bot(bot: BotInstance):
    mode = bot.mode.value if hasattr(bot.mode, "value") else bot.mode
    if mode == BotMode.LIVE.value:
        raise HTTPException(
            status_code=400,
            detail="LIVE Bot startup remains locked until the isolated perpetual execution adapter and protective-order reconciliation service are deployed and verified. Configure readiness now; do not route real funds yet.",
        )
    status = bot.status.value if hasattr(bot.status, "value") else bot.status
    if status == BotStatus.RUNNING.value:
        return {"status": "success", "message": "Bot is already running", "data": await _serialize_bot_async(bot)}

    binding = await AgentGroupBinding.get_or_none(bot_id=bot.id).prefetch_related("group")
    if binding:
        if bot.mode != BotMode.SIMULATION:
            raise HTTPException(409, "Group Bots can run only in simulation.")
        try:
            await group_configuration(bot)
            await resolve_roles(binding.group.roles)
            if not await AgentGroupRun.filter(bot_ref=bot.id, status="OPEN").exists():
                await assert_flat(bot.id)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        bot.status = BotStatus.RUNNING
        await bot.save(update_fields=["status", "updated_at"])
        await _record_event(bot, "agent_group_bot_started", {"group_id": str(binding.group_id)})
        return {"status": "success", "data": await _serialize_bot_async(bot)}

    redis_url = BasicEnvSettings().REDIS_URL
    active_strategy = await _active_strategy_summary(bot)
    model_routing = await resolve_model_routing(str(bot.model_group_id) if bot.model_group_id else None)
    model_fallbacks = await openai_compatible_fallback_env(str(bot.model_group_id) if bot.model_group_id else None)
    file_config = read_bot_file_config(str(bot.id))
    persona_config = normalize_persona_config(file_config.get("persona_config"))
    bot.system_prompt = compose_system_prompt(persona_config, bot.system_prompt)
    await bot.save()
    _sync_bot_workspace(bot, file_config)
    try:
        market_config = await resolve_bot_market_config_async(bot)
    except DataSourceResolutionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    bot_config = {
        "id": str(bot.id),
        "name": bot.name,
        "mode": mode,
        "system_prompt": bot.system_prompt,
        "persona_config": persona_config,
        "allowed_symbols": bot.allowed_symbols or [],
        "market_config": market_config,
        "news_config": normalize_news_config(getattr(bot, "news_config", None)),
        "paper_config": serialize_paper_config(paper_account_config_for_bot(bot)),
        "risk_config": bot.risk_config or {},
        "model_group_id": str(bot.model_group_id) if bot.model_group_id else None,
        "exchange_adapter_id": str(bot.exchange_adapter_id) if getattr(bot, "exchange_adapter_id", None) else None,
        "runtime_config": normalize_bot_runtime_config(file_config.get("runtime_config")),
        "model_routing": model_routing,
        "model_fallbacks_configured": model_fallbacks != "{}",
        "active_strategy": active_strategy,
    }
    success, message = bot_manager.start_bot(
        bot_id=str(bot.id),
        bot_config=bot_config,
        openclaw_config=_get_openclaw_config(),
        redis_url=redis_url,
        model_fallbacks=model_fallbacks,
    )
    if not success:
        bot.status = BotStatus.ERROR
        await bot.save()
        await _record_event(bot, "error", {"message": message, "stage": "start"})
        raise HTTPException(status_code=500, detail=message)

    bot.status = BotStatus.RUNNING
    await bot.save()
    await _record_event(
        bot,
        "start_requested",
        {
            "message": message,
            "runtime_config": bot_config["runtime_config"],
            "openclaw_enabled": bool((bot_config["runtime_config"] or {}).get("openclaw_enabled")),
        },
    )
    await _enqueue_latest_backtest_result(bot)
    logger.info("Bot %s started in %s mode.", bot.id, mode)
    return {"status": "success", "message": message, "data": await _serialize_bot_async(bot)}


@router.post("/{bot_id}/stop")
async def stop_bot(bot_id: str):
    return await _with_locked_bot(bot_id, _stop_locked_bot)


async def _stop_locked_bot(bot: BotInstance):
    if await AgentGroupBinding.filter(bot_id=bot.id).exists():
        bot.status = BotStatus.STOPPED
        await bot.save(update_fields=["status", "updated_at"])
        await AgentGroupRun.filter(bot_ref=bot.id, status__in=["QUEUED", "ANALYZING", "READY"]).update(
            status="BLOCKED", reason="BOT_STOPPED"
        )
        await _record_event(bot, "agent_group_bot_stopped", {"protection_remains_active": True})
        return {"status": "success", "data": await _serialize_bot_async(bot)}
    success, message = bot_manager.stop_bot(str(bot.id))
    if not success:
        raise HTTPException(status_code=500, detail=message)

    bot.status = BotStatus.STOPPED
    await bot.save()
    await _record_event(bot, "stop_requested", {"message": message})
    logger.info("Bot %s stopped.", bot.id)
    return {"status": "success", "message": message, "data": await _serialize_bot_async(bot)}


@router.post("/{bot_id}/action")
async def control_bot(bot_id: str, payload: BotAction):
    if payload.action == "start":
        return await start_bot(bot_id)
    if payload.action == "stop":
        return await stop_bot(bot_id)
    raise HTTPException(status_code=400, detail="Unknown bot action")


@router.post("/{bot_id}/tick")
async def enqueue_tick(bot_id: str, payload: TickPayload):
    bot = await _get_bot_or_404(bot_id)
    if await AgentGroupBinding.filter(bot_id=bot.id).exists():
        raise HTTPException(409, "Group Bots use their own closed-bar feed, not manual ticks.")
    status = bot.status.value if hasattr(bot.status, "value") else bot.status
    if status != BotStatus.RUNNING.value:
        raise HTTPException(status_code=400, detail="Bot must be running before sending ticks")

    event = {
        "id": str(uuid.uuid4()),
        "type": "tick",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "payload": payload.model_dump(),
    }
    client = _redis_client()
    client.rpush(f"qa:tasks:{bot.id}", json.dumps(event, ensure_ascii=False))
    await _record_event(bot, "tick_enqueued", event)
    logger.info("Queued tick for bot %s: %s %s.", bot.id, payload.symbol, payload.price)
    return {"status": "success", "data": event}


@router.post("/{bot_id}/chat")
async def chat_with_bot(bot_id: str, payload: ChatPayload):
    bot = await _get_bot_or_404(bot_id)
    if await AgentGroupBinding.filter(bot_id=bot.id).exists():
        raise HTTPException(409, "Legacy sandbox chat is not available for a group Bot.")
    status = bot.status.value if hasattr(bot.status, "value") else bot.status
    if status != BotStatus.RUNNING.value:
        raise HTTPException(status_code=400, detail="Bot must be running before chat")
    if _looks_like_strategy_authoring_request(payload.message):
        parent_strategy_id = None
        if _looks_like_strategy_revision_request(payload.message):
            active_strategy = await BotStrategy.filter(bot=bot, is_active=True).order_by("-updated_at").first()
            revision_target = active_strategy or await BotStrategy.filter(bot=bot).exclude(status=StrategyStatus.ARCHIVED).order_by("-updated_at").first()
            if revision_target:
                parent_strategy_id = str(revision_target.id)
        await _record_event(
            bot,
            "chat_user_message",
            {
                "id": str(uuid.uuid4()),
                "type": "chat",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "payload": {"message": payload.message, "scene": payload.scene},
            },
        )
        event = await _enqueue_strategy_authoring(bot, payload.message, parent_strategy_id=parent_strategy_id)
        await _record_event(
            bot,
            "chat_status",
            {
                "message": "QuantAgent converted this chat message into a Python strategy authoring request.",
                "user_message": payload.message,
                "authoring_request_id": event["id"],
            },
        )
        return {"status": "success", "data": event}
    model_routing = await resolve_model_routing(str(bot.model_group_id) if bot.model_group_id else None)
    context_packet = await _bot_context_packet(bot)
    evidence_summary = summarize_context_evidence(context_packet)
    tool_evidence = []
    if is_market_analysis_intent(payload.message):
        request_id = str(uuid.uuid4())
        requested_timeframe = extract_requested_timeframe(payload.message)
        recent_user_events = (
            await BotEventLog.filter(bot=bot, event_type="chat_user_message")
            .order_by("-created_at")
            .limit(5)
        )
        recent_user_messages = [
            str(_event_inner_payload(event.payload or {}).get("message") or "")
            for event in recent_user_events
        ]
        requested_symbol = resolve_recent_requested_symbol(payload.message, recent_user_messages)
        base_market_context = context_packet.get("market_context", {})
        tool_timeframe = choose_market_tool_timeframe(payload.message, requested_timeframe, base_market_context.get("timeframe"))
        tool_limit = choose_market_tool_limit(payload.message, tool_timeframe)
        tool_symbol = requested_symbol or base_market_context.get("symbol")
        tool_input = {
            "limit": tool_limit,
            "symbol": tool_symbol,
            "timeframe": tool_timeframe,
            "strategy_id": None,
            "auto": True,
            "reason": "market_analysis_intent",
        }
        await _record_event(bot, "tool_requested", {"request_id": request_id, "tool_name": "market_get_snapshot", "input": tool_input})
        tool_result = await _market_context_for_bot(bot, tool_limit, timeframe_override=tool_timeframe, symbol_override=tool_symbol)
        tool_summary = summarize_tool_evidence("market_get_snapshot", tool_result)
        await _record_event(
            bot,
            "tool_result",
            {
                "request_id": request_id,
                "tool_name": "market_get_snapshot",
                "result": tool_result,
                "evidence_summary": tool_summary,
                "auto": True,
            },
        )
        tool_evidence.append(
            {
                "request_id": request_id,
                "tool_name": "market_get_snapshot",
                "requested_timeframe": requested_timeframe,
                "evidence_summary": tool_summary,
            }
        )
    event = {
        "id": str(uuid.uuid4()),
        "type": "chat",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "payload": {
            "message": payload.message,
            "scene": payload.scene,
            "bot": await _serialize_bot_async(bot),
            "model_routing": model_routing,
            "context": context_packet,
            "evidence": {
                "context_summary": evidence_summary,
                "tool_results": tool_evidence,
            },
            "honesty_guard": build_chat_honesty_guard(),
        },
    }
    client = _redis_client()
    client.rpush(f"qa:tasks:{bot.id}", json.dumps(event, ensure_ascii=False))
    await _record_event(bot, "chat_user_message", event)
    await _record_event(
        bot,
        "bot_context_prepared",
        {
            "chat_event_id": event["id"],
            "context": context_packet,
            "evidence_summary": evidence_summary,
            "tool_evidence": tool_evidence,
            "honesty_guard": build_chat_honesty_guard(),
        },
    )
    return {"status": "success", "data": event}


@router.post("/{bot_id}/research-tools/{tool_name}")
async def run_research_tool(bot_id: str, tool_name: str, payload: Optional[ResearchToolPayload] = None):
    bot = await _get_bot_or_404(bot_id)
    payload = payload or ResearchToolPayload()
    allowed = {
        "market_get_snapshot",
        "market_get_candles",
        "news_get_recent",
        "portfolio_get_paper_state",
        "strategy_validate_artifact",
        "strategy_backtest_artifact",
    }
    if tool_name not in allowed:
        raise HTTPException(status_code=404, detail="Unknown research tool.")
    request_id = str(uuid.uuid4())
    await _record_event(bot, "tool_requested", {"request_id": request_id, "tool_name": tool_name, "input": payload.model_dump()})
    if tool_name in {"market_get_snapshot", "market_get_candles"}:
        result = await _market_context_for_bot(
            bot,
            payload.limit if tool_name == "market_get_candles" else 30,
            timeframe_override=payload.timeframe,
            symbol_override=payload.symbol,
        )
    elif tool_name == "news_get_recent":
        result = await news_context_for_bot(bot, payload.symbol, payload.limit)
    elif tool_name == "portfolio_get_paper_state":
        result = await _paper_account_summary(bot)
    else:
        strategy = (
            await _get_strategy_or_404(bot, payload.strategy_id)
            if payload.strategy_id
            else await BotStrategy.filter(bot=bot).order_by("-updated_at").first()
        )
        if not strategy:
            raise HTTPException(status_code=400, detail="Bot has no strategy artifact to inspect.")
        if tool_name == "strategy_validate_artifact":
            response = await validate_bot_strategy(bot_id, str(strategy.id))
        else:
            response = await backtest_bot_strategy(
                bot_id,
                str(strategy.id),
                BacktestPayload(timeframe=payload.timeframe, limit=max(220, payload.limit)),
            )
        result = response.get("data")
    await _record_event(
        bot,
        "tool_result",
        {
            "request_id": request_id,
            "tool_name": tool_name,
            "result": result,
            "evidence_summary": summarize_tool_evidence(tool_name, result if isinstance(result, dict) else {"result": result}),
        },
    )
    return {"status": "success", "data": {"request_id": request_id, "tool_name": tool_name, "result": result}}


@router.get("/{bot_id}/events")
async def list_bot_events(bot_id: str):
    bot = await _get_bot_or_404(bot_id)
    events = await BotEventLog.filter(bot=bot).order_by("-created_at").limit(100)
    return {
        "status": "success",
        "data": [
            {
                "id": str(event.id),
                "event_type": event.event_type,
                "payload": event.payload,
                "created_at": event.created_at.isoformat() if event.created_at else None,
            }
            for event in events
        ],
    }


@router.get("/{bot_id}/conversation")
async def get_bot_conversation(bot_id: str, limit: int = 80):
    bot = await _get_bot_or_404(bot_id)
    safe_limit = max(20, min(int(limit or 80), 200))
    events = (
        await BotEventLog.filter(
            bot=bot,
            event_type__in=[
                "chat_user_message",
                "chat_status",
                "chat_response",
                "error",
                "strategy_authoring_requested",
                "strategy_artifact_written",
                "strategy_source_loaded",
                "strategy_validation_failed",
                "strategy_backtest_failed",
                "strategy_candidate_created",
                "strategy_sdk_contract_sent",
                "bot_context_prepared",
                "tool_requested",
                "tool_result",
                "strategy_auto_revision_requested",
                "strategy_auto_revision_exhausted",
            ],
        )
        .order_by("-created_at")
        .limit(safe_limit)
    )
    rows = []
    for event in reversed(events):
        payload = _event_inner_payload(event.payload or {})
        rows.append(
            {
                "id": str(event.id),
                "event_type": event.event_type,
                "role": _conversation_role(event.event_type),
                "text": _conversation_text(event.event_type, payload),
                "payload": _conversation_payload_summary(payload),
                "openclaw_meta": _conversation_openclaw_meta(payload),
                "created_at": event.created_at.isoformat() if event.created_at else None,
            }
        )
    transcripts = _read_openclaw_transcripts(str(bot.id), max_files=8, max_records=120)
    return {
        "status": "success",
        "data": {
            "bot": await _serialize_bot_async(bot),
            "messages": rows,
            "openclaw": transcripts,
        },
    }


@router.get("/{bot_id}/runtime-status")
async def get_bot_runtime_status(bot_id: str):
    bot = await _get_bot_or_404(bot_id)
    bot_id_str = str(bot.id)
    runtime_config = normalize_bot_runtime_config(read_bot_file_config(bot_id_str).get("runtime_config"))
    root = _openclaw_state_root(bot_id_str)
    session_dirs = _openclaw_session_dirs(root)
    try:
        sandbox = await asyncio.wait_for(
            asyncio.to_thread(bot_manager.get_status, bot_id_str),
            timeout=1.5,
        )
    except asyncio.TimeoutError:
        sandbox = {
            "container_name": f"qa-bot-{bot_id_str}",
            "exists": None,
            "status": "timeout",
            "error": "Inspecting sandbox status timed out after 1.5 seconds.",
        }
    return {
        "status": "success",
        "data": {
            "bot_id": bot_id_str,
            "bot_status": bot.status.value if hasattr(bot.status, "value") else bot.status,
            "runtime_config": runtime_config,
            "openclaw_enabled": bool(runtime_config.get("openclaw_enabled")),
            "openclaw_state": {
                "state_dir": str(root),
                "exists": root.exists(),
                "sessions_dir_exists": bool(session_dirs),
                "session_dirs": [str(path) for path in session_dirs],
            },
            "sandbox": sandbox,
        },
    }


@router.get("/{bot_id}/runtime-logs")
async def get_bot_runtime_logs(bot_id: str, tail: int = 80):
    bot = await _get_bot_or_404(bot_id)
    safe_tail = max(20, min(int(tail or 80), 500))
    bot_id_str = str(bot.id)

    try:
        sandbox_logs = await asyncio.wait_for(
            asyncio.to_thread(bot_manager.get_logs, bot_id_str, safe_tail),
            timeout=2.0,
        )
    except asyncio.TimeoutError:
        sandbox_logs = {
            "container_name": f"qa-bot-{bot_id_str}",
            "exists": True,
            "status": "timeout",
            "logs": [],
            "error": "Reading sandbox docker logs timed out after 2 seconds.",
        }
    except Exception as exc:
        logger.exception("Failed to read runtime sandbox logs for bot %s.", bot_id_str)
        sandbox_logs = {
            "container_name": f"qa-bot-{bot_id_str}",
            "exists": False,
            "status": "error",
            "logs": [],
            "error": str(exc),
        }
    return {
        "status": "success",
        "data": {
            "bot_id": bot_id_str,
            "sandbox": sandbox_logs,
        },
    }


@router.get("/{bot_id}/openclaw-transcripts")
async def get_bot_openclaw_transcripts(bot_id: str, limit: int = 5, max_records: int = 80):
    bot = await _get_bot_or_404(bot_id)
    bot_id_str = str(bot.id)
    runtime_config = normalize_bot_runtime_config(read_bot_file_config(bot_id_str).get("runtime_config"))
    safe_limit = max(1, min(int(limit or 5), 10))
    safe_records = max(20, min(int(max_records or 80), 300))
    try:
        openclaw_logs = await asyncio.wait_for(
            asyncio.to_thread(_read_openclaw_transcripts, bot_id_str, safe_limit, safe_records),
            timeout=2.0,
        )
    except asyncio.TimeoutError:
        openclaw_logs = {
            "state_dir": str(_openclaw_state_root(bot_id_str)),
            "exists": True,
            "sessions_dir_exists": False,
            "transcripts": [],
            "errors": [{"error": "Reading OpenClaw transcripts timed out after 2 seconds."}],
        }
    except Exception as exc:
        logger.exception("Failed to read OpenClaw transcripts for bot %s.", bot_id_str)
        openclaw_logs = {
            "state_dir": str(_openclaw_state_root(bot_id_str)),
            "exists": False,
            "sessions_dir_exists": False,
            "transcripts": [],
            "errors": [{"error": str(exc)}],
        }

    if not runtime_config.get("openclaw_enabled"):
        openclaw_logs["disabled_reason"] = (
            "OpenClaw is disabled in this Bot runtime config; no transcript will be written until it is enabled and the Bot is restarted."
        )
    elif not openclaw_logs.get("transcripts"):
        openclaw_logs["empty_reason"] = (
            "OpenClaw is enabled, but no transcript exists yet. The Bot must complete a real OpenClaw task before session files appear."
        )

    return {
        "status": "success",
        "data": {
            "bot_id": bot_id_str,
            "runtime_config": runtime_config,
            "openclaw": openclaw_logs,
        },
    }


@router.post("/{bot_id}/strategies/generate")
async def generate_bot_strategy(bot_id: str):
    return await generate_bot_python_strategy(bot_id)


@router.post("/{bot_id}/strategies/generate-python")
async def generate_bot_python_strategy(bot_id: str):
    bot = await _get_bot_or_404(bot_id)
    if await AgentGroupBinding.filter(bot_id=bot.id).exists():
        raise HTTPException(409, "Legacy sandbox authoring is not available for a group Bot.")
    status = bot.status.value if hasattr(bot.status, "value") else bot.status
    if status != BotStatus.RUNNING.value:
        raise HTTPException(status_code=400, detail="Start the bot first. Strategy generation now runs inside the OpenClaw sandbox.")
    event = await _enqueue_strategy_authoring(bot)
    return {
        "status": "success",
        "data": event,
    }


@router.get("/{bot_id}/strategies")
async def list_bot_strategies(bot_id: str):
    bot = await _get_bot_or_404(bot_id)
    strategies = await BotStrategy.filter(bot=bot).exclude(status=StrategyStatus.ARCHIVED).order_by("-updated_at")
    rows = []
    for strategy in strategies:
        version = await latest_strategy_version(strategy)
        backtest = await latest_backtest_for_version(version)
        rows.append(serialize_strategy(strategy, version, backtest))
    return {"status": "success", "data": rows}


@router.get("/{bot_id}/strategies/{strategy_id}/source")
async def get_bot_strategy_source(bot_id: str, strategy_id: str):
    bot = await _get_bot_or_404(bot_id)
    strategy = await _get_strategy_or_404(bot, strategy_id)
    version = await latest_strategy_version(strategy)
    if not version:
        raise HTTPException(status_code=404, detail="Strategy version not found")
    return {
        "status": "success",
        "data": {
            "strategy": serialize_strategy(strategy, version, await latest_backtest_for_version(version)),
            "source_language": getattr(version, "source_language", "json_dsl"),
            "source_code": getattr(version, "source_code", None),
            "artifact_path": getattr(version, "artifact_path", None),
            "artifact_hash": getattr(version, "artifact_hash", None),
            "sdk_version": getattr(version, "sdk_version", None),
        },
    }


@router.post("/{bot_id}/strategies/{strategy_id}/validate")
async def validate_bot_strategy(bot_id: str, strategy_id: str, version_id: str | None = None):
    bot = await _get_bot_or_404(bot_id)
    strategy = await _get_strategy_or_404(bot, strategy_id)
    version = (
        await BotStrategyVersion.get_or_none(id=version_id, strategy=strategy)
        if version_id
        else await latest_strategy_version(strategy)
    )
    if not version:
        raise HTTPException(status_code=404, detail="Strategy version not found")
    if getattr(version, "source_language", "json_dsl") != "python":
        errors = version.validation_errors or []
    else:
        from quantagent.services.python_strategy_runtime import validate_python_strategy

        result = await validate_python_strategy(version.source_code or "")
        errors = result.get("validation_errors") or []
        meta = result.get("meta") or {}
        version.validation_errors = errors
        version.sdk_version = str(result.get("sdk_version") or version.sdk_version or "")
        if not errors and meta:
            strategy.name = str(meta.get("name") or strategy.name)
            version.purpose = str(meta.get("description") or version.purpose)
            version.timeframe = str(meta.get("timeframe") or version.timeframe)
            version.symbols = meta.get("symbols") or version.symbols
            strategy_json = dict(version.strategy_json or {})
            strategy_json["meta"] = meta
            version.strategy_json = strategy_json
        await version.save()
        strategy.status = StrategyStatus.REJECTED if errors else StrategyStatus.VALIDATED
        await strategy.save()
    await _record_event(
        bot,
        "strategy_validation_failed" if errors else "strategy_validated",
        {"strategy_id": str(strategy.id), "version_id": str(version.id), "errors": errors},
    )
    return {"status": "success", "data": serialize_strategy(strategy, version, await latest_backtest_for_version(version))}


@router.post("/{bot_id}/strategies/{strategy_id}/backtest")
async def backtest_bot_strategy(bot_id: str, strategy_id: str, payload: Optional[BacktestPayload] = None):
    bot = await _get_bot_or_404(bot_id)
    strategy = await _get_strategy_or_404(bot, strategy_id)
    payload = payload or BacktestPayload()
    version = await latest_strategy_version(strategy)
    if version and getattr(version, "source_language", "json_dsl") == "python":
        validation_response = await validate_bot_strategy(bot_id, strategy_id, version_id=str(version.id))
        strategy = await _get_strategy_or_404(bot, strategy_id)
        version = await BotStrategyVersion.get_or_none(id=version.id, strategy=strategy)
        errors = (version.validation_errors or []) if version else ["Strategy version not found."]
        if errors:
            return {
                "status": "success",
                "data": {
                    "strategy": validation_response["data"],
                    "backtest": None,
                    "validation_errors": errors,
                    "message": "Backtest was not started because Python strategy validation failed.",
                },
            }
    backtest = await run_backtest_for_strategy(
        bot,
        strategy,
        version=version,
            options=BacktestOptions(
                data_source_id=payload.data_source_id,
                symbol=payload.symbol,
                timeframe=payload.timeframe,
                limit=payload.min_candles or payload.limit,
                min_candles=payload.min_candles,
                start_at=payload.start_at,
                end_at=payload.end_at,
                force_refresh=payload.force_refresh,
            walk_forward=payload.walk_forward,
        ),
    )
    await _enqueue_backtest_result(bot, strategy, version, backtest)
    status = backtest.status.value if hasattr(backtest.status, "value") else backtest.status
    if status == BacktestStatus.PASSED.value:
        await activate_strategy(bot, strategy)
        strategy = await _get_strategy_or_404(bot, strategy_id)
        version = await latest_strategy_version(strategy)
    return {
        "status": "success",
        "data": {
            "strategy": serialize_strategy(strategy, version, backtest),
            "backtest": serialize_backtest(backtest),
        },
    }


@router.post("/{bot_id}/strategies/{strategy_id}/activate")
async def activate_bot_strategy(bot_id: str, strategy_id: str):
    bot = await _get_bot_or_404(bot_id)
    strategy = await _get_strategy_or_404(bot, strategy_id)
    mode = bot.mode.value if hasattr(bot.mode, "value") else bot.mode
    if mode == BotMode.LIVE.value:
        raise HTTPException(status_code=400, detail="LIVE strategy activation is blocked until the contract research workflow is explicitly approved.")
    version = await latest_strategy_version(strategy)
    if version and (version.strategy_json or {}).get("execution_contract") == "frozen_ohlcv_v1":
        raise HTTPException(409, "Activate the exact strategy version and passing backtest in the strategy workbench.")
    backtest = await latest_backtest_for_bot_source(bot, version)
    if not backtest:
        backtest = await run_backtest_for_strategy(bot, strategy, version, BacktestOptions(limit=5000, walk_forward=True))
    status = backtest.status.value if backtest and hasattr(backtest.status, "value") else (backtest.status if backtest else None)
    if not backtest or status != BacktestStatus.PASSED.value:
        raise HTTPException(status_code=400, detail="Strategy must pass backtest before activation.")
    await activate_strategy(bot, strategy)
    strategy = await _get_strategy_or_404(bot, strategy_id)
    return {"status": "success", "data": serialize_strategy(strategy, version, backtest)}


@router.get("/{bot_id}/strategies/{strategy_id}/backtests")
async def list_strategy_backtests(bot_id: str, strategy_id: str):
    bot = await _get_bot_or_404(bot_id)
    strategy = await _get_strategy_or_404(bot, strategy_id)
    runs = await BacktestRun.filter(strategy=strategy).order_by("-created_at").limit(25)
    return {"status": "success", "data": [serialize_backtest(run) for run in runs]}


@router.get("/{bot_id}/performance")
async def get_bot_performance(bot_id: str):
    bot = await _get_bot_or_404(bot_id)
    trades = await TradeLog.filter(bot=bot).order_by("created_at")

    tick_events = await BotEventLog.filter(bot=bot, event_type="tick_enqueued").order_by("created_at")
    latest_prices: Dict[str, float] = {}
    for event in tick_events:
        payload = _event_inner_payload(event.payload)
        symbol = payload.get("symbol")
        price = payload.get("price")
        if symbol and price is not None:
            try:
                latest_prices[str(symbol).replace("/", "_")] = float(price)
            except (TypeError, ValueError):
                pass

    rows = []
    realized_pnl = 0.0
    estimated_total_pnl = 0.0
    wins = 0
    closed_trades = 0
    open_trades = 0

    equity_curve = [{"time": None, "value": 0.0, "label": "start"}]
    cumulative_estimated_pnl = 0.0
    for trade in trades:
        estimated_pnl = _estimate_trade_pnl(trade, latest_prices)
        if trade.result == TradeResult.PENDING:
            open_trades += 1
        else:
            closed_trades += 1
            if trade.pnl_percent is not None:
                realized_pnl += float(trade.pnl_percent)
            if trade.result == TradeResult.WIN:
                wins += 1

        if estimated_pnl is not None:
            cumulative_estimated_pnl += estimated_pnl
            estimated_total_pnl += estimated_pnl

        rows.append(
            {
                "id": str(trade.id),
                "symbol": trade.symbol.replace("_", "/"),
                "direction": trade.direction,
                "entry_price": _decimal_to_float(trade.entry_price),
                "exit_price": _decimal_to_float(trade.exit_price),
                "pnl_percent": trade.pnl_percent,
                "estimated_pnl_percent": estimated_pnl,
                "result": trade.result.value if hasattr(trade.result, "value") else trade.result,
                "reasoning": trade.reasoning,
                "market_context": trade.market_context,
                "indicators": trade.indicators,
                "created_at": trade.created_at.isoformat() if trade.created_at else None,
                "closed_at": trade.closed_at.isoformat() if trade.closed_at else None,
            }
        )
        equity_curve.append(
            {
                "time": trade.created_at.isoformat() if trade.created_at else None,
                "value": round(cumulative_estimated_pnl, 6),
                "label": trade.symbol.replace("_", "/"),
            }
        )

    win_rate = (wins / closed_trades) if closed_trades else None
    return {
        "status": "success",
        "data": {
            "summary": {
                "total_trades": len(rows),
                "open_trades": open_trades,
                "closed_trades": closed_trades,
                "realized_pnl_percent": round(realized_pnl, 6),
                "estimated_total_pnl_percent": round(estimated_total_pnl, 6),
                "win_rate": win_rate,
                "latest_prices": {key.replace("_", "/"): value for key, value in latest_prices.items()},
            },
            "equity_curve": equity_curve,
            "trades": list(reversed(rows)),
        },
    }


@router.get("/{bot_id}/token-usage")
async def get_bot_token_usage(bot_id: str):
    bot = await _get_bot_or_404(bot_id)
    chronological_rows = await BotTokenUsage.filter(bot=bot).order_by("created_at")
    recent_rows = await BotTokenUsage.filter(bot=bot).order_by("-created_at").limit(25)

    summary = {
        "total_tokens": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "cost_usd": None,
        "last_response_tokens": 0,
        "last_updated_at": None,
        "last_model": None,
        "openclaw_active": bool(chronological_rows),
    }
    cost_total = Decimal("0")
    has_cost = False
    by_model: Dict[str, Dict[str, Any]] = {}

    for row in chronological_rows:
        summary["total_tokens"] += row.total_tokens
        summary["input_tokens"] += row.input_tokens
        summary["output_tokens"] += row.output_tokens
        summary["cache_read_tokens"] += row.cache_read_tokens
        summary["cache_write_tokens"] += row.cache_write_tokens
        summary["last_response_tokens"] = row.total_tokens
        summary["last_updated_at"] = row.created_at.isoformat() if row.created_at else None
        summary["last_model"] = row.model or summary["last_model"]
        if row.cost_usd is not None:
            cost_total += row.cost_usd
            has_cost = True

        model_key = row.model or "unknown"
        model_stats = by_model.setdefault(
            model_key,
            {
                "model": model_key,
                "total_tokens": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
                "cost_usd": None,
                "responses": 0,
            },
        )
        model_stats["total_tokens"] += row.total_tokens
        model_stats["input_tokens"] += row.input_tokens
        model_stats["output_tokens"] += row.output_tokens
        model_stats["cache_read_tokens"] += row.cache_read_tokens
        model_stats["cache_write_tokens"] += row.cache_write_tokens
        model_stats["responses"] += 1
        if row.cost_usd is not None:
            model_stats["cost_usd"] = (model_stats["cost_usd"] or 0) + float(row.cost_usd)

    if has_cost:
        summary["cost_usd"] = float(cost_total)

    return {
        "status": "success",
        "data": {
            "summary": summary,
            "recent": [_serialize_token_usage(row) for row in recent_rows],
            "by_model": list(by_model.values()),
        },
    }
