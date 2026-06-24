import json
import os
import re
import signal
import subprocess
import threading
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import redis


BOT_ID = os.environ.get("BOT_ID", "unknown")
REDIS_URL = os.environ.get("REDIS_URL", "redis://redis:6379/0")
BOT_CONFIG = json.loads(os.environ.get("BOT_CONFIG", "{}") or "{}")
OPENCLAW_STATE_DIR = Path(os.environ.get("OPENCLAW_STATE_DIR", f"/data/openclaw/bots/{BOT_ID}"))
USE_OPENCLAW = os.environ.get("USE_OPENCLAW", "false").lower() == "true"
OPENCLAW_COMMAND = os.environ.get("OPENCLAW_COMMAND", "openclaw")
OPENCLAW_AGENT_ID = os.environ.get("OPENCLAW_AGENT_ID", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
MODEL_FALLBACKS = os.environ.get("QUANTAGENT_MODEL_FALLBACKS", "")

TASK_QUEUE = f"qc:tasks:{BOT_ID}"
RESULT_QUEUE = f"qc:results:{BOT_ID}"
ASYNC_TASK_TYPES = {"backtest_result", "strategy_generation_request", "strategy_authoring_request", "strategy_revision_request"}

_running = True
_price_history: list[float] = []
_seen_usage_keys: set[str] = set()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sandbox_log(message: str, **fields):
    parts = []
    for key, value in fields.items():
        if value is None:
            continue
        text = str(value)
        if len(text) > 240:
            text = text[:237] + "..."
        parts.append(f"{key}={text}")
    suffix = f" {' '.join(parts)}" if parts else ""
    print(f"{utc_now()} [Sandbox {BOT_ID}] {message}{suffix}", flush=True)


def make_event(event_type: str, payload: dict) -> dict:
    return {
        "id": str(uuid.uuid4()),
        "bot_id": BOT_ID,
        "type": event_type,
        "created_at": utc_now(),
        "payload": payload,
    }


def publish(client: redis.Redis, event_type: str, payload: dict):
    client.rpush(RESULT_QUEUE, json.dumps(make_event(event_type, payload), ensure_ascii=False))
    sandbox_log("event published", event=event_type)


def compact_openclaw_event_payload(payload: dict) -> dict:
    if not isinstance(payload, dict) or not isinstance(payload.get("_openclaw_meta"), dict):
        return payload
    compact = {key: value for key, value in payload.items() if key != "_openclaw_meta"}
    meta = payload["_openclaw_meta"]
    agent_meta = meta.get("agentMeta") if isinstance(meta.get("agentMeta"), dict) else {}
    compact["_openclaw_meta_summary"] = {
        "model": agent_meta.get("model") or meta.get("model"),
        "provider": agent_meta.get("provider") or meta.get("provider"),
        "model_ref": meta.get("model_ref"),
        "fallback_used": bool(meta.get("fallback_used")),
        "provider_path": meta.get("provider_path"),
        "session_id": agent_meta.get("sessionId"),
        "session_file": agent_meta.get("sessionFile"),
        "duration_ms": meta.get("durationMs"),
        "usage": agent_meta.get("lastCallUsage") or agent_meta.get("usage"),
        "stop_reason": meta.get("stopReason"),
    }
    return compact


def _agent_tool_manifest_text() -> str:
    try:
        from quantagent.services.agent_tools import build_agent_tool_manifest

        return json.dumps(build_agent_tool_manifest(), ensure_ascii=False, indent=2)
    except Exception as exc:
        return json.dumps(
            {
                "import": "from quantagent.agent import market, data, news, portfolio, report",
                "note": f"engine manifest import unavailable: {exc}; using sandbox static fallback",
                "tool_layers": {
                    "analysis": "Compressed calculations that usually answer market questions directly.",
                    "fact": "Raw facts or snapshots for custom research and verification.",
                    "report": "Helpers for returning structured metrics, tables, and conclusions.",
                },
                "tool_selection": [
                    "Infer the user's analysis intent first, then choose the most semantically specific tool.",
                    "Prefer analysis tools for common market questions; use raw data tools when no analysis tool fits.",
                    "For YTD, year-to-date, or 今年以来 trend questions, use market.analyze_trend.",
                ],
                "predefined_methods": "These tools are predefined methods available in Agent code.",
                "tools": [
                    {
                        "name": "market.analyze_trend",
                        "signature": "analyze_trend(symbol='ETH_USDT', lookback='7d', timeframe='4h', start_at=None, end_at=None, limit=None, data_source_id=None, force_refresh=True)",
                        "docstring": "Analyze market trend with compressed metrics. Use for weekly or YTD trend questions. Pass lookback='7d', lookback='ytd', start_at/end_at UTC strings, or a fixed candle limit.",
                        "layer": "analysis",
                        "capability": "trend, direction, high/low range, average amplitude, and volume evidence",
                        "preferred_when": "Use before raw candle access for trend, YTD, year-to-date, and long-term market questions.",
                        "avoid_when": "Avoid for single-candle statistics or fully custom research.",
                        "intent_examples": ["Analyze BTC this week", "SOL year-to-date market trend"],
                    },
                    {
                        "name": "market.volatility_stats",
                        "signature": "volatility_stats(symbol='ETH_USDT', lookback=None, timeframe='1h', limit=200, data_source_id=None, force_refresh=True)",
                        "docstring": "Calculate max candle gain/loss, average amplitude, and highest-volume candle.",
                        "layer": "analysis",
                        "capability": "volatility statistics and largest single-candle moves",
                        "preferred_when": "Use for volatility, amplitude, and largest single-candle gain/loss questions.",
                        "avoid_when": "Avoid for broad directional trend unless paired with market.analyze_trend.",
                        "intent_examples": ["largest single-candle move", "average amplitude over 200 candles"],
                    },
                    {
                        "name": "market.get_candles_frame",
                        "signature": "get_candles_frame(symbol='ETH_USDT', timeframe='1h', lookback=None, start_at=None, end_at=None, limit=None, data_source_id=None, force_refresh=True)",
                        "docstring": "Return raw OHLCV candles as a pandas DataFrame for custom calculations.",
                        "layer": "fact",
                        "capability": "raw candle DataFrame for custom pandas calculations",
                        "preferred_when": "Use after analysis tools when the user needs a custom calculation.",
                        "avoid_when": "Prefer analysis tools first for ordinary trend, volatility, volume, or indicator questions.",
                        "intent_examples": ["custom pandas calculation", "bespoke candle pattern study"],
                    },
                    {
                        "name": "market.get_candles",
                        "signature": "get_candles(symbol='ETH_USDT', timeframe='1h', lookback=None, start_at=None, end_at=None, limit=None, data_source_id=None, force_refresh=True)",
                        "docstring": "Return raw OHLCV candles as structured data.",
                        "layer": "fact",
                        "capability": "raw OHLCV candle rows",
                        "preferred_when": "Use after analysis tools when raw candles are required.",
                        "avoid_when": "Prefer analysis tools first for trend, volatility, volume, or indicator questions.",
                        "intent_examples": ["inspect exact OHLCV rows"],
                    },
                    {
                        "name": "news.get_recent",
                        "signature": "get_recent(symbol=None, lookback='7d', profile_id=None)",
                        "docstring": "Return recent news events from the Bot/default news profile.",
                    },
                    {
                        "name": "portfolio.get_state",
                        "signature": "get_state()",
                        "docstring": "Return the current Bot paper portfolio state.",
                    },
                ],
            },
            ensure_ascii=False,
            indent=2,
        )


def build_chat_instruction() -> str:
    display_timezone = os.environ.get("QUANTAGENT_DISPLAY_TIMEZONE", "Asia/Shanghai")
    tool_manifest = _agent_tool_manifest_text()
    return (
        "You are a QuantAgent Bot. Reply as JSON only.\n"
        "You may return either:\n"
        "1) type `chat_response` with message, observations, and next_actions; or\n"
        "2) type `agent_tool_code_request` with reason and code when you need fresh data or calculations.\n"
        "Agent tool code must be Python and should import tools like:\n"
        "`from quantagent.agent import market`.\n"
        "For report helpers, you may also import `from quantagent.agent import data, news, portfolio, report`.\n"
        "Tool selection guide: infer the user's analysis intent, then prefer the most semantically specific analysis tool. "
        "Use `market.analyze_trend(...)` for trend, direction, weekly, long-term, YTD, or 今年以来 questions. "
        "Use `market.volatility_stats(...)`, `market.volume_spikes(...)`, and `market.indicator_snapshot(...)` for matching statistical, volume, or indicator questions. "
        "For YTD, 今年以来, or year-to-date questions, use `lookback=\"ytd\"` or `start_at=\"<year>-01-01T00:00:00Z\"` with `timeframe=\"1d\"`. "
        "For custom research, use low-level tools such as `market.get_candles_frame(...)`; if raw tool results include suggested_next_tools, consider them before final interpretation.\n"
        "For data analysis, prefer `from quantagent.agent import market, data, news, portfolio, report`; use `market.get_candles_frame(...)` "
        "when you want a pandas DataFrame. If you use `market.get_candles(...)`, read `result['candles']` before "
        "building a DataFrame. Do not paste raw candle arrays into the final response. Return metrics, small tables, "
        "observations, and conclusions through `report`; `report.log(...)` records an observation.\n"
        f"Tool manifest:\n{tool_manifest}\n"
        "Evidence response structure: when answering market or strategy questions, separate Tool facts, Model inference, "
        "Trading plan, and Missing evidence. Tool facts are exact values returned by QuantAgent tools. Model inference is "
        "your interpretation from those facts. Trading plan must be conditional and risk-bounded, not a guaranteed outcome. "
        "Missing evidence lists data needed before stronger conclusions.\n"
        "Raw candles may be loaded inside Agent tool code for exact pandas-style computation; final answers must cite only "
        "compressed evidence and do not paste raw candle arrays.\n"
        "Use agent_tool_code_request instead of guessing when the user asks for a timeframe, symbol, "
        "dataset, account, or calculation not already present in payload.context, payload.evidence, or tool results.\n"
        f"QuantAgent current user display timezone is {display_timezone}. Tool timestamps ending with `Z` are UTC; convert them "
        "before comparing with user-stated local times. For a specific minute such as 22:20, prefer 5m or 15m candles "
        "over 1h candles, and query the symbol named by the user instead of defaulting to ETH_USDT.\n"
        "If you return structured JSON with a time from the user, include both the original user_time/timezone and a UTC ISO 8601 field ending in `Z`.\n"
        "Do not request direct order execution. Do not write exchange, order, trade, secret, key, password, "
        "database, Docker, or filesystem access code.\n"
        "Evidence rules are mandatory: do not invent prices, indicators, news, account state, backtests, or PnL. "
        "Use only values present in payload.context, payload.evidence, or tool results. If evidence is missing or "
        "insufficient, request an agent tool code run or say so clearly. When answering market or trade questions, "
        "cite provider/exchange or mock scenario, symbol, timeframe, candle window, latest close, and relevant risk assumptions."
    )


def build_agent_tool_feedback_instruction() -> str:
    return (
        "You are a QuantAgent Bot receiving an Agent tool result. Reply as JSON only with type `chat_response`, "
        "message, observations, and next_actions. Prefer payload.agent_tool_result.analysis_report and analysis_summary "
        "over raw stdout. Use the tool result as evidence, but do not copy raw candle arrays into your response. "
        "For market or strategy answers, explicitly separate Tool facts, Model inference, Trading plan, and Missing evidence. "
        "Check analysis_status: if it is FAILED, say that clearly, do not infer missing metrics, and propose a corrected tool call if needed. "
        "Do not invent prices, indicators, "
        "news, account state, backtests, or PnL beyond the tool result and payload context. If the tool failed or "
        "timed out, say that clearly and explain what data is still missing. Do not request direct order execution."
    )


def extract_agent_tool_code_request(result: dict) -> dict | None:
    if not isinstance(result, dict) or result.get("type") != "agent_tool_code_request":
        return None
    code = str(result.get("code") or "").strip()
    if not code:
        return None
    return {
        "type": "agent_tool_code_request",
        "reason": str(result.get("reason") or "OpenClaw requested Agent tool execution.").strip(),
        "code": code,
    }


def openclaw_error_chat_response(result: dict) -> dict:
    stderr = str(result.get("stderr") or "")
    stdout = str(result.get("stdout") or "")
    detail = (stderr or stdout or str(result.get("error") or "Unknown OpenClaw error.")).strip()
    lowered = detail.lower()
    error_type = "openclaw_error"
    if "429" in lowered or "rate limit" in lowered or "resource_exhausted" in lowered or "spending cap" in lowered:
        error_type = "rate_limit"
    elif "timeout" in lowered:
        error_type = "timeout"
    elif "auth" in lowered or "api key" in lowered:
        error_type = "auth"
    visible_detail = detail[-1200:]
    return {
        "type": "chat_response",
        "message": (
            "OpenClaw 调用失败，QuantAgent 没有拿到可用的模型回复。\n"
            f"错误类型: {error_type}\n"
            f"模型: {result.get('model_ref') or 'unknown'}\n"
            f"原因: {visible_detail}"
        ),
        "observations": {
            "error_type": error_type,
            "model_ref": result.get("model_ref"),
            "returncode": result.get("returncode"),
        },
        "next_actions": [
            "检查 AI 模型管理中的 Key、额度、模型组和备用模型配置。",
            "如果是额度或速率限制，切换到可用模型或提高供应商额度后重试。",
        ],
        "raw": result,
    }


def should_try_model_fallback(result: dict) -> bool:
    text = " ".join(
        str(result.get(key) or "")
        for key in ("error", "stderr", "stdout", "returncode")
    ).lower()
    retryable_markers = (
        "429",
        "rate limit",
        "resource_exhausted",
        "spending cap",
        "quota",
        "timeout",
        "timed out",
        "503",
        "502",
        "500",
        "service unavailable",
        "temporarily unavailable",
        "connection reset",
        "model selection failed",
        "model not found",
    )
    return any(marker in text for marker in retryable_markers)


def fallback_candidates_for_scene(scene: str) -> list[dict]:
    try:
        payload = json.loads(os.environ.get("QUANTAGENT_MODEL_FALLBACKS", MODEL_FALLBACKS) or "{}")
    except json.JSONDecodeError:
        return []
    if not isinstance(payload, dict):
        return []
    candidates = payload.get(scene) or payload.get("*") or []
    if not isinstance(candidates, list):
        return []
    result = []
    for item in candidates:
        if not isinstance(item, dict):
            continue
        base_url = str(item.get("base_url") or "").rstrip("/")
        model = str(item.get("model") or item.get("model_name") or "").strip()
        api_key = str(item.get("api_key") or "").strip()
        if base_url and model and api_key:
            result.append(
                {
                    "provider": str(item.get("provider") or "openai_compatible").strip(),
                    "base_url": base_url,
                    "model": model,
                    "api_key": api_key,
                }
            )
    return result


def parse_openai_compatible_response(body: dict) -> dict:
    choices = body.get("choices") if isinstance(body, dict) else None
    if not choices or not isinstance(choices, list):
        return {"error": "Fallback provider returned no choices.", "raw": body}
    first = choices[0] if isinstance(choices[0], dict) else {}
    message = first.get("message") if isinstance(first.get("message"), dict) else {}
    content = message.get("content") or first.get("text") or ""
    parsed = parse_json_object_text(str(content))
    if not parsed:
        return {"error": "Fallback provider did not return valid QuantAgent JSON.", "stdout": str(content)[-4000:]}
    parsed.setdefault("_openclaw_meta", {})
    parsed["_openclaw_meta"].update(
        {
            "provider_path": "openai_compatible_fallback",
            "usage": body.get("usage") if isinstance(body.get("usage"), dict) else None,
        }
    )
    return parsed


def run_openai_compatible_fallback(candidate: dict, prompt: str, timeout_seconds: int) -> dict:
    body = json.dumps(
        {
            "model": candidate["model"],
            "messages": [
                {
                    "role": "system",
                    "content": "Return QuantAgent JSON only. Do not include Markdown or raw candle arrays.",
                },
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.2,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        candidate["base_url"].rstrip("/") + "/chat/completions",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {candidate['api_key']}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=max(5, min(timeout_seconds, 120))) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")[-2000:]
        return {
            "error": "OpenAI-compatible fallback failed.",
            "provider": candidate.get("provider"),
            "model_ref": f"{candidate.get('provider')}/{candidate.get('model')}",
            "returncode": exc.code,
            "stderr": error_body,
        }
    except Exception as exc:
        return {
            "error": f"OpenAI-compatible fallback failed: {exc}",
            "provider": candidate.get("provider"),
            "model_ref": f"{candidate.get('provider')}/{candidate.get('model')}",
        }
    parsed = parse_openai_compatible_response(payload)
    if isinstance(parsed.get("_openclaw_meta"), dict):
        parsed["_openclaw_meta"].update(
            {
                "provider": candidate.get("provider"),
                "model": candidate.get("model"),
                "model_ref": f"{candidate.get('provider')}/{candidate.get('model')}",
            }
        )
    return parsed


def _safe_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, dict):
        for key in ("usd", "total", "amount", "cost"):
            parsed = _safe_float(value.get(key))
            if parsed is not None:
                return parsed
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _first_present(data: dict, keys: tuple[str, ...]) -> Any:
    for key in keys:
        if key in data and data[key] is not None:
            return data[key]
    return None


def normalize_usage(raw_usage: dict | None, source: str, raw_record: dict | None = None) -> dict | None:
    if not isinstance(raw_usage, dict):
        return None

    input_tokens = _safe_int(_first_present(raw_usage, ("input_tokens", "prompt_tokens", "input", "prompt")))
    output_tokens = _safe_int(
        _first_present(raw_usage, ("output_tokens", "completion_tokens", "output", "completion"))
    )
    cache_read_tokens = _safe_int(_first_present(raw_usage, ("cacheRead", "cache_read_tokens", "cached_tokens")))
    cache_write_tokens = _safe_int(_first_present(raw_usage, ("cacheWrite", "cache_write_tokens")))
    total_tokens = _safe_int(_first_present(raw_usage, ("total_tokens", "total")))
    if not total_tokens:
        total_tokens = input_tokens + output_tokens + cache_read_tokens + cache_write_tokens

    if not any((input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, total_tokens)):
        return None

    raw_record = raw_record or {}
    cost_usd = _safe_float(_first_present(raw_usage, ("cost", "cost_usd", "usd")))
    model = _first_present(raw_usage, ("model", "modelLabel", "runtimeModel")) or _first_present(
        raw_record, ("model", "modelLabel", "runtimeModel")
    )

    return {
        "session_key": _first_present(raw_record, ("key", "sessionKey", "session_key")),
        "session_id": _first_present(raw_record, ("id", "sessionId", "session_id")),
        "model": str(model) if model else None,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_tokens": cache_read_tokens,
        "cache_write_tokens": cache_write_tokens,
        "total_tokens": total_tokens,
        "cost_usd": cost_usd,
        "source": source,
        "raw": raw_record,
    }


def _usage_from_record(record: dict, source: str) -> dict | None:
    for key in ("usage", "responseUsage"):
        usage = normalize_usage(record.get(key), source, record)
        if usage:
            return usage
    if isinstance(record.get("message"), dict):
        usage = normalize_usage(record["message"].get("usage"), source, record)
        if usage:
            return usage
    return None


def collect_openclaw_usage_records() -> list[dict]:
    records: list[dict] = []
    sessions_path = OPENCLAW_STATE_DIR / "sessions" / "sessions.json"
    if sessions_path.exists():
        try:
            data = json.loads(sessions_path.read_text(encoding="utf-8"))
            session_rows = data.get("sessions") if isinstance(data, dict) else data
            if isinstance(session_rows, list):
                for row in session_rows:
                    if isinstance(row, dict):
                        usage = _usage_from_record(row, "session_response_usage")
                        if usage:
                            records.append(usage)
        except Exception as exc:
            records.append({"source": "token_usage_error", "error": str(exc), "path": str(sessions_path)})

    transcript_files = sorted((OPENCLAW_STATE_DIR / "sessions").glob("*.jsonl"))
    for transcript_path in transcript_files[-5:]:
        try:
            with transcript_path.open("r", encoding="utf-8") as handle:
                for line_no, line in enumerate(handle, start=1):
                    if not line.strip():
                        continue
                    record = json.loads(line)
                    if not isinstance(record, dict):
                        continue
                    usage = _usage_from_record(record, "transcript_usage")
                    if usage:
                        usage["session_id"] = usage.get("session_id") or transcript_path.stem
                        usage["raw"] = {"path": str(transcript_path), "line": line_no, **(usage.get("raw") or {})}
                        records.append(usage)
        except Exception as exc:
            records.append({"source": "token_usage_error", "error": str(exc), "path": str(transcript_path)})

    return records


def publish_new_openclaw_usage(client: redis.Redis):
    for usage in collect_openclaw_usage_records():
        dedupe_key = json.dumps(
            {
                "source": usage.get("source"),
                "session_id": usage.get("session_id"),
                "session_key": usage.get("session_key"),
                "total_tokens": usage.get("total_tokens"),
                "raw": usage.get("raw"),
            },
            sort_keys=True,
            default=str,
        )
        if dedupe_key in _seen_usage_keys:
            continue
        _seen_usage_keys.add(dedupe_key)
        event_type = "token_usage_error" if usage.get("source") == "token_usage_error" else "token_usage"
        publish(client, event_type, usage)


def publish_openclaw_result_usage(client: redis.Redis, result: dict):
    meta = result.get("_openclaw_meta")
    if not isinstance(meta, dict):
        return
    agent_meta = meta.get("agentMeta")
    if not isinstance(agent_meta, dict):
        return
    raw_usage = agent_meta.get("lastCallUsage") or agent_meta.get("usage")
    raw_record = {
        "model": agent_meta.get("model"),
        "session_id": agent_meta.get("sessionId"),
        "session_key": meta.get("sessionKey"),
        "provider": agent_meta.get("provider"),
        "duration_ms": meta.get("durationMs"),
    }
    usage = normalize_usage(raw_usage, "openclaw_cli_meta", raw_record)
    if not usage:
        return
    usage["model"] = usage.get("model") or agent_meta.get("model")
    usage["session_id"] = usage.get("session_id") or agent_meta.get("sessionId")
    usage["session_key"] = usage.get("session_key") or meta.get("sessionKey")
    publish(client, "token_usage", usage)


def first_symbol() -> str:
    symbols = BOT_CONFIG.get("allowed_symbols") or ["BTC/USDT"]
    symbol = symbols[0] if symbols else "BTC/USDT"
    return str(symbol).replace("_", "/")


def _extract_tick(message: dict) -> dict:
    payload = message.get("payload") or {}
    symbol = str(payload.get("symbol") or first_symbol()).replace("_", "/")
    price = payload.get("price")
    try:
        price = float(price) if price is not None else None
    except (TypeError, ValueError):
        price = None

    if price is not None:
        _price_history.append(price)
        del _price_history[:-12]

    return {
        "symbol": symbol,
        "price": price,
        "news": payload.get("news") or "",
        "context": payload.get("context") or {},
    }


def build_mock_analysis(message: dict) -> dict:
    tick = _extract_tick(message)
    context = tick["context"] if isinstance(tick.get("context"), dict) else {}
    trigger = context.get("trigger") if isinstance(context.get("trigger"), dict) else {}
    strategy_name = str(context.get("strategy_name") or "MACD Contract Trend Strategy")
    prices = list(_price_history)
    drift = 0.0
    if len(prices) >= 2 and prices[0]:
        drift = (prices[-1] - prices[0]) / prices[0]

    bias = "neutral"
    if drift > 0.002:
        bias = "mild_bullish"
    elif drift < -0.002:
        bias = "mild_bearish"

    return {
        "symbol": tick["symbol"],
        "market_summary": (
            f"Received {len(prices)} virtual ticks for {tick['symbol']}. "
            f"Short-window drift is {drift:.4%}; mock bias is {bias}."
        ),
        "strategy_draft": {
            "name": strategy_name,
            "entry_rule": str(
                trigger.get("reason") or "Consider simulated BUY only after a clear short-window upward drift."
            ),
            "exit_rule": "Prefer HOLD or simulated SELL when drift weakens or context is unclear.",
            "risk_rule": "No live orders until QuantAgent explicitly enables contract trading.",
        },
        "observations": {
            "latest_price": tick["price"],
            "tick_count": len(prices),
            "news": tick["news"],
            "bias": bias,
            "mode": BOT_CONFIG.get("mode", "SIMULATION"),
        },
    }


def build_mock_signal(message: dict, analysis: dict) -> dict:
    symbol = analysis.get("symbol") or first_symbol()
    bias = (analysis.get("observations") or {}).get("bias", "neutral")
    tick = _extract_tick(message)
    trigger = ((tick.get("context") or {}).get("trigger") or {}) if isinstance(tick.get("context"), dict) else {}
    action_hint = str(trigger.get("action_hint") or "").upper()

    action = "HOLD"
    amount = 0.0
    confidence = 0.35
    if action_hint == "BUY":
        action = "BUY"
        amount = 0.001
        confidence = 0.62
    elif action_hint == "SELL":
        action = "SELL"
        amount = 0.001
        confidence = 0.62
    elif len(_price_history) >= 3 and bias == "mild_bullish":
        action = "BUY"
        amount = 0.001
        confidence = 0.52
    elif len(_price_history) >= 3 and bias == "mild_bearish":
        action = "SELL"
        amount = 0.001
        confidence = 0.52

    trigger_reason = str(trigger.get("reason") or "").strip()
    return {
        "action": action,
        "symbol": symbol,
        "amount": amount,
        "price": (analysis.get("observations") or {}).get("latest_price"),
        "confidence": confidence,
        "mode": BOT_CONFIG.get("mode", "SIMULATION"),
        "strategy": analysis.get("strategy_draft", {}),
        "reasoning": (
            f"{trigger_reason} QuantAgent active strategy triggered this simulated signal; "
            "QuantAgent remains responsible for risk control and execution."
            if trigger_reason
            else (
                "Signal generated from QuantAgent active strategy trigger and sandbox market review. "
                "This is a sandbox signal only; QuantAgent decides execution."
            )
        ),
        "decision_source": "mock_runner",
        "mock_generated": True,
    }


def build_blocked_openclaw_tick_analysis(message: dict) -> dict:
    tick = _extract_tick(message)
    return {
        "symbol": tick["symbol"],
        "status": "BLOCKED",
        "decision_source": "system_blocked",
        "reason": "OpenClaw tick decision execution is not wired in this sandbox build.",
        "observations": {
            "latest_price": tick["price"],
            "news": tick["news"],
            "mode": BOT_CONFIG.get("mode", "SIMULATION"),
        },
    }


def build_blocked_openclaw_tick_signal(message: dict) -> dict:
    tick = _extract_tick(message)
    return {
        "action": "HOLD",
        "symbol": tick["symbol"],
        "amount": 0.0,
        "price": tick["price"],
        "confidence": 0.0,
        "mode": BOT_CONFIG.get("mode", "SIMULATION"),
        "reasoning": "OpenClaw tick decision execution is unavailable; QuantAgent blocked trading instead of using a mock signal.",
        "decision_source": "system_blocked",
        "blocked_reason": "OPENCLAW_TICK_DECISION_UNAVAILABLE",
    }


def handle_feedback(message: dict) -> dict:
    payload = message.get("payload") or {}
    return {
        "summary": "Feedback received by sandbox mock trader.",
        "outcome": payload.get("outcome", "UNKNOWN"),
        "lesson": "Mock mode does not update persistent strategy memory.",
    }


def handle_backtest_result(message: dict) -> dict:
    payload = message.get("payload") or {}
    backtest = payload.get("backtest") or {}
    strategy = payload.get("strategy") or {}
    metrics = backtest.get("metrics") or {}
    total_return = _safe_float(metrics.get("net_return", backtest.get("total_return"))) or 0.0
    trade_count = _safe_int(metrics.get("trade_count"))
    max_drawdown = _safe_float(metrics.get("max_drawdown")) or 0.0
    status = str(backtest.get("status") or "UNKNOWN")

    weak_reasons = []
    if status != "PASSED":
        weak_reasons.append(f"gate status is {status}")
    if total_return < 0:
        weak_reasons.append(f"net return is negative ({total_return:.4%})")
    if trade_count < 5:
        weak_reasons.append(f"trade count is low ({trade_count})")
    if abs(max_drawdown) > 0.05:
        weak_reasons.append(f"drawdown is high ({max_drawdown:.4%})")

    reflection = {
        "summary": "Backtest result reviewed by sandbox trader.",
        "strategy_id": strategy.get("id"),
        "backtest_id": backtest.get("id"),
        "status": status,
        "metrics": metrics,
        "weak_reasons": weak_reasons,
        "lesson": (
            "Prefer smaller leverage, clearer trend confirmation, and explicit short-side exits when backtest quality is weak."
            if weak_reasons
            else "Current backtest is acceptable for simulation review; no automatic active-strategy change is requested."
        ),
    }

    reflection["revision_policy"] = "No automatic revision is emitted. OpenClaw must explicitly write a new candidate."
    return reflection


def handle_strategy_generation_request(message: dict) -> dict:
    payload = message.get("payload") or {}
    if not USE_OPENCLAW:
        return {
            "type": "strategy_authoring_blocked",
            "reason": "OPENCLAW_DISABLED",
            "message": "OpenClaw is disabled in this sandbox, so QuantAgent will not synthesize a strategy artifact.",
            "request_id": payload.get("request_id"),
            "source": "sandbox_openclaw_guard",
        }
    return run_openclaw_json_task(
        payload=payload,
        scene="strategy_research",
        task_name="strategy writer",
        instruction=(
            "You are the QuantAgent Python strategy writer. You must write a real Python file, not Markdown.\n"
            "Read payload.sdk_contract before writing code. Use only documented fields and copy a supplied template when practical.\n"
            "Write the strategy artifact to OPENCLAW_STATE_DIR/strategies/{request_id}/strategy.py.\n"
            "The file must import from quantagent_strategy and define STRATEGY = StrategyMeta(...) plus "
            "generate_signal(ctx) -> Signal. Use pandas-ta-classic through ctx.ta or quantagent_strategy.ta.\n"
            "The SDK also exposes SignalDirection; ctx.data contains candles through the current candle close. "
            "Signal supports leverage plus absolute stop_loss/take_profit or percentage stop_loss_pct/take_profit_pct.\n"
            "Use 1h timeframe by default for medium-term contract trading. Include leverage, stop loss, "
            "take profit, and invalid market conditions in the StrategyMeta description or signal logic.\n"
            "After writing the file, return JSON only: "
            "{\"type\":\"strategy_artifact_written\",\"artifact_path\":\"/data/openclaw/bots/<bot_id>/strategies/<request_id>/strategy.py\","
            "\"source\":\"openclaw_python_strategy_writer\",\"user_request\":\"...\",\"parent_strategy_id\":null,\"revision_attempt\":0}."
        ),
        timeout_seconds=240,
    )


def _strategy_family_from_request(payload: dict) -> str:
    text = " ".join(
        str(value or "")
        for value in (
            payload.get("user_request"),
            payload.get("objective"),
            (payload.get("bot") or {}).get("system_prompt"),
        )
    ).lower()
    if "ema" in text or "均线" in text:
        return "ema"
    return "macd"


def write_fallback_python_strategy(payload: dict) -> dict:
    raise RuntimeError("Fallback Python strategy writer is disabled; OpenClaw must write a verified artifact.")
    request_id = str(payload.get("request_id") or uuid.uuid4())
    bot = payload.get("bot") or BOT_CONFIG
    symbols = bot.get("allowed_symbols") or ["ETH_USDT"]
    symbol = str(symbols[0]).upper().replace("/", "_")
    risk = bot.get("risk_config") or {}
    leverage = max(1.0, min(float(risk.get("default_leverage") or 2), float(risk.get("max_leverage") or 5)))
    family = _strategy_family_from_request(payload)
    artifact_dir = OPENCLAW_STATE_DIR / "strategies" / request_id
    artifact_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = artifact_dir / "strategy.py"
    if family == "ema":
        source = f'''from quantagent_strategy import RiskProfile, Signal, StrategyMeta


STRATEGY = StrategyMeta(
    name="EMA Crossover Contract Strategy",
    version="1.0.0",
    timeframe="1h",
    symbols=["{symbol}"],
    description="Medium-term EMA crossover strategy generated for QuantAgent Python backtesting.",
    warmup_bars=80,
)


def generate_signal(ctx):
    close = ctx.history["close"]
    fast = ctx.ta.ema(close, length=12)
    slow = ctx.ta.ema(close, length=26)
    if fast is None or slow is None or len(close) < 80:
        return Signal(action="HOLD", reason="EMA warmup is incomplete.")
    prev_fast, now_fast = fast.iloc[-2], fast.iloc[-1]
    prev_slow, now_slow = slow.iloc[-2], slow.iloc[-1]
    if prev_fast <= prev_slow and now_fast > now_slow:
        return Signal(
            action="BUY",
            direction="LONG",
            confidence=0.66,
            reason="EMA 12 crossed above EMA 26 on a closed 1h candle.",
            leverage={leverage},
            position_pct=0.1,
            stop_loss_pct=0.02,
            take_profit_pct=0.045,
            indicators={{"ema_fast": float(now_fast), "ema_slow": float(now_slow)}},
        )
    if prev_fast >= prev_slow and now_fast < now_slow:
        return Signal(
            action="SELL",
            direction="SHORT",
            confidence=0.64,
            reason="EMA 12 crossed below EMA 26 on a closed 1h candle.",
            leverage={leverage},
            position_pct=0.1,
            stop_loss_pct=0.02,
            take_profit_pct=0.045,
            indicators={{"ema_fast": float(now_fast), "ema_slow": float(now_slow)}},
        )
    return Signal(action="HOLD", reason="No EMA crossover on the latest closed candle.")
'''
    else:
        source = f'''from quantagent_strategy import Signal, StrategyMeta


STRATEGY = StrategyMeta(
    name="MACD Contract Trend Strategy",
    version="1.0.0",
    timeframe="1h",
    symbols=["{symbol}"],
    description="Medium-term MACD strategy generated for QuantAgent Python backtesting.",
    warmup_bars=120,
)


def generate_signal(ctx):
    close = ctx.history["close"]
    macd = ctx.ta.macd(close, fast=12, slow=26, signal=9)
    ema200 = ctx.ta.ema(close, length=200)
    if macd is None or ema200 is None or len(close) < 220:
        return Signal(action="HOLD", reason="MACD/EMA warmup is incomplete.")
    hist_col = [col for col in macd.columns if "MACDh" in col][0]
    hist = macd[hist_col]
    prev_hist, now_hist = hist.iloc[-2], hist.iloc[-1]
    trend = ema200.iloc[-1]
    price = close.iloc[-1]
    if prev_hist <= 0 < now_hist and price > trend:
        return Signal(
            action="BUY",
            direction="LONG",
            confidence=0.68,
            reason="MACD histogram crossed above zero while price is above EMA 200.",
            leverage={leverage},
            position_pct=0.1,
            stop_loss_pct=0.02,
            take_profit_pct=0.045,
            indicators={{"macd_hist": float(now_hist), "ema_200": float(trend)}},
        )
    if prev_hist >= 0 > now_hist and price < trend:
        return Signal(
            action="SELL",
            direction="SHORT",
            confidence=0.66,
            reason="MACD histogram crossed below zero while price is below EMA 200.",
            leverage={leverage},
            position_pct=0.1,
            stop_loss_pct=0.02,
            take_profit_pct=0.045,
            indicators={{"macd_hist": float(now_hist), "ema_200": float(trend)}},
        )
    return Signal(action="HOLD", reason="No MACD trend trigger on the latest closed candle.")
'''
    artifact_path.write_text(source, encoding="utf-8")
    return {
        "type": "strategy_artifact_written",
        "artifact_path": str(artifact_path),
        "source": "disabled_system_template_writer",
        "user_request": payload.get("user_request"),
        "family": family,
    }


def build_fallback_macd_candidate(payload: dict) -> dict:
    bot = payload.get("bot") or BOT_CONFIG
    symbols = bot.get("allowed_symbols") or ["ETH_USDT"]
    symbol = str(symbols[0]).upper().replace("/", "_")
    risk = bot.get("risk_config") or {}
    leverage = max(1.0, min(float(risk.get("default_leverage") or 2), float(risk.get("max_leverage") or 5)))
    directions = risk.get("allowed_directions") or ["LONG", "SHORT"]
    return {
        "name": "Mock-Proven MACD Contract Strategy",
        "version": "1.0.0",
        "purpose": "Research a MACD-first perpetual contract strategy against deterministic Mock market scenarios before simulation.",
        "symbols": [symbol],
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
            {"all": [{"crosses_above": ["macd.histogram", 0]}, {"gt": ["close", "ema_200"]}, {"gt": ["momentum_drift", 0]}, {"lt": ["rsi_14", 70]}]}
        ],
        "exit_rules": [
            {"any": [{"crosses_below": ["macd.histogram", 0]}, {"lt": ["momentum_drift", -0.002]}, {"gt": ["rsi_14", 78]}]}
        ],
        "short_entry_rules": [
            {"all": [{"crosses_below": ["macd.histogram", 0]}, {"lt": ["close", "ema_200"]}, {"lt": ["momentum_drift", 0]}, {"gt": ["rsi_14", 30]}]}
        ],
        "short_exit_rules": [
            {"any": [{"crosses_above": ["macd.histogram", 0]}, {"gt": ["momentum_drift", 0.002]}, {"lt": ["rsi_14", 22]}]}
        ],
        "risk_rules": {
            "max_position_pct": float(risk.get("max_position_pct") or 0.1),
            "max_daily_loss_pct": float(risk.get("max_daily_loss_pct") or 0.2),
            "stop_loss_pct": 0.02,
            "take_profit_pct": 0.045,
            "leverage": leverage,
            "directions": directions,
            "force_hold_when_insufficient_data": True,
            "force_hold_during_extreme_volatility": True,
        },
        "cooldown_rules": {"bars_after_exit": 2, "bars_after_loss": 5},
        "invalid_market_conditions": [
            "indicator warmup incomplete",
            "spread unavailable or abnormal",
            "unsummarized major news",
            "Mock scenario shifts into high-volatility whipsaw",
        ],
        "author_reasoning": (
            "The strategy uses MACD histogram crosses for timing, EMA 200 for regime filtering, RSI to avoid overheated entries, "
            "and explicit stop/take-profit rules so QuantAgent can backtest it deterministically on Mock and real candles."
        ),
    }


def handle_chat(message: dict) -> dict:
    payload = message.get("payload") or {}
    user_message = str(payload.get("message") or "").strip()
    has_agent_tool_result = isinstance(payload.get("agent_tool_result"), dict)
    sandbox_log(
        "chat received",
        scene=payload.get("scene") or "real_time_analysis",
        message_chars=len(user_message),
        use_openclaw=USE_OPENCLAW,
    )
    if USE_OPENCLAW:
        result = run_openclaw_json_task(
            payload=payload,
            scene=str(payload.get("scene") or "real_time_analysis"),
            task_name="chat",
            instruction=build_agent_tool_feedback_instruction() if has_agent_tool_result else build_chat_instruction(),
            timeout_seconds=120,
        )
        if result.get("type") == "chat_response":
            return result
        tool_request = extract_agent_tool_code_request(result)
        if tool_request:
            tool_request["request_id"] = payload.get("request_id") or message.get("id") or str(uuid.uuid4())
            tool_request["scene"] = payload.get("scene") or "real_time_analysis"
            tool_request["original_user_message"] = payload.get("original_user_message") or user_message
            tool_request["context"] = payload.get("context") or {}
            tool_request["evidence"] = payload.get("evidence") or {}
            tool_request["honesty_guard"] = payload.get("honesty_guard")
            return tool_request
        return openclaw_error_chat_response(result) if result.get("error") else {
            "type": "chat_response",
            "message": "OpenClaw returned JSON that is neither chat_response nor agent_tool_code_request.",
            "raw": result,
        }
    active_strategy = (BOT_CONFIG.get("active_strategy") or {}).get("name") or "no active strategy"
    return {
        "type": "chat_response",
        "message": (
            f"我已收到：{user_message}\n"
            f"当前我是 sandbox fallback Bot，OpenClaw 未启用。当前策略状态：{active_strategy}。"
            "我可以生成 MACD 结构化策略、接收回测结果、根据 Mock 行情触发信号，但不会直接下单。"
        ),
        "observations": {
            "openclaw_enabled": False,
            "bot_id": BOT_ID,
            "market_config": BOT_CONFIG.get("market_config") or {},
            "active_strategy": active_strategy,
        },
        "next_actions": [
            "Generate a MACD strategy candidate if no active strategy exists.",
            "Run Mock backtest with 1h candles.",
            "Advance Mock market after the strategy passes and Bot is running.",
        ],
    }


def selected_model_ref(payload: dict, scene: str) -> str:
    scenes = ((payload.get("model_routing") or {}).get("scenes") or {})
    route = scenes.get(scene) or {}
    return str(route.get("model_ref") or "")


def openclaw_env() -> dict:
    env = os.environ.copy()
    env["HOME"] = str(OPENCLAW_STATE_DIR)
    if GEMINI_API_KEY:
        env["GEMINI_API_KEY"] = GEMINI_API_KEY
    return env


def ensure_openclaw_ready(env: dict) -> dict | None:
    OPENCLAW_STATE_DIR.mkdir(parents=True, exist_ok=True)
    onboard_marker = OPENCLAW_STATE_DIR / ".quantagent_openclaw_onboarded"
    if GEMINI_API_KEY and not onboard_marker.exists():
        sandbox_log("openclaw onboarding start", state_dir=OPENCLAW_STATE_DIR)
        onboarded = subprocess.run(
            [
                OPENCLAW_COMMAND,
                "onboard",
                "--non-interactive",
                "--auth-choice",
                "gemini-api-key",
                "--gemini-api-key",
                "GEMINI_API_KEY",
                "--secret-input-mode",
                "ref",
                "--mode",
                "local",
                "--skip-health",
                "--skip-ui",
                "--accept-risk",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=300,
            env=env,
        )
        if onboarded.returncode != 0:
            sandbox_log("openclaw onboarding failed", returncode=onboarded.returncode)
            return {
                "error": "OpenClaw onboarding failed.",
                "returncode": onboarded.returncode,
                "stderr": onboarded.stderr[-4000:],
            }
        onboard_marker.write_text("ok", encoding="utf-8")
        sandbox_log("openclaw onboarding complete")
    return None


def set_openclaw_model(env: dict, model_ref: str) -> dict | None:
    if not model_ref:
        return None
    sandbox_log("openclaw model set start", model_ref=model_ref)
    completed = subprocess.run(
        [OPENCLAW_COMMAND, "models", "set", model_ref],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )
    if completed.returncode != 0:
        sandbox_log("openclaw model set failed", model_ref=model_ref, returncode=completed.returncode)
        return {
            "error": "OpenClaw model selection failed.",
            "model_ref": model_ref,
            "returncode": completed.returncode,
            "stderr": completed.stderr[-4000:],
            "stdout": completed.stdout[-4000:],
        }
    sandbox_log("openclaw model set complete", model_ref=model_ref)
    return None


def parse_json_object_text(text: str) -> dict | None:
    if not text:
        return None
    decoder = json.JSONDecoder()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL | re.IGNORECASE)
    candidates = [fenced.group(1)] if fenced else []
    candidates.append(text.strip())
    for candidate in candidates:
        for match in re.finditer(r"\{", candidate):
            try:
                parsed, _ = decoder.raw_decode(candidate[match.start() :])
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                return parsed
    return None


def unwrap_openclaw_json_output(parsed: dict) -> dict:
    if parsed.get("type"):
        return parsed

    texts: list[str] = []
    for key in ("finalAssistantRawText", "finalAssistantVisibleText", "text", "output", "message"):
        value = parsed.get(key)
        if isinstance(value, str):
            texts.append(value)

    payloads = parsed.get("payloads")
    if isinstance(payloads, list):
        for payload in payloads:
            if isinstance(payload, dict):
                for key in ("text", "content", "message"):
                    value = payload.get(key)
                    if isinstance(value, str):
                        texts.append(value)

    for text in texts:
        inner = parse_json_object_text(text)
        if inner:
            if isinstance(parsed.get("meta"), dict):
                inner.setdefault("_openclaw_meta", parsed["meta"])
            return inner
    return parsed


def run_openclaw_json_task(
    payload: dict,
    scene: str,
    task_name: str,
    instruction: str,
    timeout_seconds: int = 900,
) -> dict:
    if not USE_OPENCLAW:
        return {
            "error": "OpenClaw is not enabled for this sandbox.",
            "hint": "Set USE_OPENCLAW=true and provide OPENCLAW_COMMAND in the sandbox image/config.",
            "brief": payload,
        }

    sandbox_log("openclaw task start", task=task_name, scene=scene, timeout_seconds=timeout_seconds)
    prompt = (
        f"{instruction}\n\n"
        f"Scene: {scene}\n"
        f"Payload:\n{json.dumps(payload, ensure_ascii=False, indent=2)}"
    )
    env = openclaw_env()
    ready_error = ensure_openclaw_ready(env)
    if ready_error:
        sandbox_log("openclaw task readiness failed", task=task_name)
        return {**ready_error, "brief": payload}

    model_ref = selected_model_ref(payload, scene)
    model_error = set_openclaw_model(env, model_ref)
    if model_error:
        sandbox_log("openclaw task model failed", task=task_name)
        if should_try_model_fallback(model_error):
            for candidate in fallback_candidates_for_scene(scene):
                sandbox_log(
                    "openclaw fallback start",
                    task=task_name,
                    provider=candidate.get("provider"),
                    model=candidate.get("model"),
                )
                fallback_result = run_openai_compatible_fallback(candidate, prompt, timeout_seconds)
                if not fallback_result.get("error"):
                    sandbox_log(
                        "openclaw fallback complete",
                        task=task_name,
                        provider=candidate.get("provider"),
                        model=candidate.get("model"),
                    )
                    fallback_result.setdefault("_openclaw_meta", {})
                    fallback_result["_openclaw_meta"].update(
                        {
                            "fallback_used": True,
                            "primary_model_ref": model_ref,
                            "primary_error": {
                                "error": model_error.get("error"),
                                "returncode": model_error.get("returncode"),
                            },
                        }
                    )
                    return fallback_result
        return {**model_error, "brief": payload}

    command = [OPENCLAW_COMMAND, "agent"]
    if OPENCLAW_AGENT_ID:
        command.extend(["--agent", OPENCLAW_AGENT_ID])
    command.extend(
        [
            "--session-id",
            f"quantagent-{BOT_ID}-{scene}",
            "--message",
            prompt,
            "--local",
            "--json",
        ]
    )
    try:
        sandbox_log("openclaw command run", task=task_name, session=f"quantagent-{BOT_ID}-{scene}")
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            env=env,
        )
    except subprocess.TimeoutExpired:
        sandbox_log("openclaw task timeout", task=task_name, timeout_seconds=timeout_seconds)
        return {
            "error": f"OpenClaw {task_name} timed out after {timeout_seconds}s.",
            "brief": payload,
        }
    except Exception as exc:
        sandbox_log("openclaw task failed to start", task=task_name, error=exc)
        return {"error": f"OpenClaw {task_name} failed to start: {exc}", "brief": payload}

    if completed.returncode != 0:
        sandbox_log("openclaw task failed", task=task_name, returncode=completed.returncode)
        primary_error = {
            "error": f"OpenClaw {task_name} failed.",
            "model_ref": model_ref,
            "returncode": completed.returncode,
            "stderr": completed.stderr[-4000:],
            "stdout": completed.stdout[-4000:],
        }
        if should_try_model_fallback(primary_error):
            fallback_errors = []
            for candidate in fallback_candidates_for_scene(scene):
                sandbox_log(
                    "openclaw fallback start",
                    task=task_name,
                    provider=candidate.get("provider"),
                    model=candidate.get("model"),
                )
                fallback_result = run_openai_compatible_fallback(candidate, prompt, timeout_seconds)
                if not fallback_result.get("error"):
                    sandbox_log(
                        "openclaw fallback complete",
                        task=task_name,
                        provider=candidate.get("provider"),
                        model=candidate.get("model"),
                    )
                    fallback_result.setdefault("_openclaw_meta", {})
                    fallback_result["_openclaw_meta"].update(
                        {
                            "fallback_used": True,
                            "primary_model_ref": model_ref,
                            "primary_error": {
                                "error": primary_error.get("error"),
                                "returncode": primary_error.get("returncode"),
                            },
                        }
                    )
                    return fallback_result
                fallback_errors.append(
                    {
                        "provider": candidate.get("provider"),
                        "model": candidate.get("model"),
                        "error": fallback_result.get("error"),
                        "returncode": fallback_result.get("returncode"),
                    }
                )
                sandbox_log(
                    "openclaw fallback failed",
                    task=task_name,
                    provider=candidate.get("provider"),
                    model=candidate.get("model"),
                    error=fallback_result.get("error"),
                )
            if fallback_errors:
                primary_error["fallback_errors"] = fallback_errors
        return primary_error

    try:
        parsed = json.loads(completed.stdout.strip())
    except json.JSONDecodeError:
        sandbox_log("openclaw task invalid json", task=task_name, stdout_chars=len(completed.stdout or ""))
        return {
            "error": "OpenClaw did not return valid JSON.",
            "stdout": completed.stdout[-4000:],
        }
    sandbox_log("openclaw task complete", task=task_name)
    return unwrap_openclaw_json_output(parsed) if isinstance(parsed, dict) else {"error": "OpenClaw JSON output must be an object.", "raw": parsed}


def handle_openclaw_backtest_result(message: dict) -> dict:
    payload = message.get("payload") or {}
    return run_openclaw_json_task(
        payload=payload,
        scene="backtest_optimization",
        task_name="backtest reviewer",
        instruction=(
            "You are the QuantAgent backtest reviewer. Produce JSON only. "
            "Return type `backtest_reflection` with reflection details. "
            "If the result is weak and a revision is justified, write a revised Python strategy file under "
            "OPENCLAW_STATE_DIR/strategies/{request_id}/strategy.py using quantagent_strategy, then return type "
            "`strategy_artifact_written` with artifact_path and revision_reason. "
            "Do not emit casual text and do not request direct execution."
        ),
        timeout_seconds=180,
    )


def process_task(raw: str):
    worker_client = redis.from_url(REDIS_URL, decode_responses=True)
    try:
        message = json.loads(raw)
        task_type = message.get("type")
        sandbox_log("task received", task=task_type, raw_chars=len(raw))
        if task_type == "tick":
            if USE_OPENCLAW:
                publish(worker_client, "analysis", build_blocked_openclaw_tick_analysis(message))
                publish(worker_client, "signal", build_blocked_openclaw_tick_signal(message))
                publish_new_openclaw_usage(worker_client)
            else:
                analysis = build_mock_analysis(message)
                publish(worker_client, "analysis", analysis)
                publish(worker_client, "signal", build_mock_signal(message, analysis))
        elif task_type == "feedback":
            publish(worker_client, "reflection", handle_feedback(message))
            if USE_OPENCLAW:
                publish_new_openclaw_usage(worker_client)
        elif task_type == "backtest_result":
            reflection = handle_openclaw_backtest_result(message) if USE_OPENCLAW else handle_backtest_result(message)
            task_payload = message.get("payload") or {}
            backtest_status = str((((message.get("payload") or {}).get("backtest") or {}).get("status") or "")).upper()
            if backtest_status == "PASSED" and reflection.get("type") in {"strategy_artifact_written", "strategy_candidate_proposal"}:
                reflection = {
                    "type": "backtest_reflection",
                    "status": "PASSED",
                    "message": "Revision proposal ignored because this backtest passed its activation gate.",
                    "proposal_ignored": True,
                }
            event_payload = compact_openclaw_event_payload(reflection)
            if reflection.get("type") == "strategy_artifact_written":
                event_payload["parent_strategy_id"] = (
                    reflection.get("parent_strategy_id") or task_payload.get("parent_strategy_id")
                )
                event_payload["change_origin"] = task_payload.get("change_origin", "auto_revision")
                event_payload["revision_reason"] = (
                    reflection.get("revision_reason") or "Automatic revision requested after backtest feedback."
                )
                publish(worker_client, "strategy_artifact_written", event_payload)
            elif reflection.get("type") == "strategy_candidate_proposal":
                publish(worker_client, "strategy_candidate_proposal", event_payload)
            else:
                publish(worker_client, "backtest_reflection", event_payload)
            if USE_OPENCLAW:
                publish_openclaw_result_usage(worker_client, reflection)
                publish_new_openclaw_usage(worker_client)
        elif task_type in {"strategy_generation_request", "strategy_authoring_request", "strategy_revision_request"}:
            result = handle_strategy_generation_request(message)
            task_payload = message.get("payload") or {}
            if result.get("type") == "strategy_artifact_written":
                result["parent_strategy_id"] = result.get("parent_strategy_id") or task_payload.get("parent_strategy_id")
                result["revision_attempt"] = result.get("revision_attempt") or task_payload.get("revision_attempt", 0)
                result["change_origin"] = task_payload.get("change_origin", "openclaw")
                result["revision_reason"] = result.get("revision_reason") or (
                    "Automatic correction after validation failure."
                    if task_type == "strategy_revision_request"
                    else task_payload.get("user_request")
                )
            event_payload = compact_openclaw_event_payload(result)
            if result.get("type") == "strategy_artifact_written":
                publish(worker_client, "strategy_artifact_written", event_payload)
            elif result.get("type") == "strategy_candidate_proposal":
                publish(worker_client, "strategy_candidate_proposal", event_payload)
            elif result.get("type") == "strategy_backtest_tool_request":
                publish(worker_client, "strategy_backtest_tool_request", event_payload)
            else:
                publish(worker_client, "error", {"message": "Strategy generation did not produce a proposal.", "raw": event_payload})
            if USE_OPENCLAW:
                publish_openclaw_result_usage(worker_client, result)
                publish_new_openclaw_usage(worker_client)
        elif task_type == "chat":
            publish(
                worker_client,
                "chat_status",
                {
                    "message": "Sandbox received chat task.",
                    "openclaw_enabled": USE_OPENCLAW,
                    "scene": (message.get("payload") or {}).get("scene") or "real_time_analysis",
                },
            )
            result = handle_chat(message)
            if result.get("type") == "agent_tool_code_request":
                publish(worker_client, "agent_tool_code_request", compact_openclaw_event_payload(result))
            else:
                publish(worker_client, "chat_response", compact_openclaw_event_payload(result))
            if USE_OPENCLAW:
                publish_openclaw_result_usage(worker_client, result)
                publish_new_openclaw_usage(worker_client)
        elif task_type == "strategy_backtest_tool_result":
            publish(worker_client, "openclaw_tool_feedback", message.get("payload") or {})
            if USE_OPENCLAW:
                publish_new_openclaw_usage(worker_client)
        else:
            publish(worker_client, "error", {"message": f"Unknown task type: {task_type}", "raw": message})
    except Exception as exc:
        sandbox_log("task failed", error=exc)
        try:
            publish(worker_client, "error", {"message": str(exc), "raw": raw})
        except Exception:
            pass
    finally:
        worker_client.close()


def request_stop(_signum, _frame):
    global _running
    _running = False


def main():
    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    client = redis.from_url(REDIS_URL, decode_responses=True)
    client.ping()
    publish(
        client,
        "ready",
        {
            "message": "Sandbox mock trader is ready.",
            "bot_config": {
                "id": BOT_CONFIG.get("id", BOT_ID),
                "name": BOT_CONFIG.get("name", BOT_ID),
                "mode": BOT_CONFIG.get("mode", "SIMULATION"),
            },
        },
    )
    sandbox_log("ready and listening", queue=TASK_QUEUE, use_openclaw=USE_OPENCLAW)

    while _running:
        task = client.blpop(TASK_QUEUE, timeout=2)
        if task is None:
            continue

        _, raw = task
        try:
            message = json.loads(raw)
            task_type = message.get("type")
            if task_type == "stop":
                publish(client, "stopped", {"message": "Stop task received."})
                break
            if task_type in ASYNC_TASK_TYPES:
                sandbox_log("task dispatched", task=task_type, mode="async")
                threading.Thread(target=process_task, args=(raw,), daemon=True).start()
            else:
                process_task(raw)
        except Exception as exc:
            sandbox_log("task failed", error=exc)
            publish(client, "error", {"message": str(exc), "raw": raw})

    client.close()
    sandbox_log("stopped")


if __name__ == "__main__":
    main()
