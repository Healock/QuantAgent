from __future__ import annotations

import os
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


CONTROLLED_DOCUMENTS = ("AGENTS.md", "SOUL.md", "USER.md", "TOOLS.md", "HEARTBEAT.md")
OPENCLAW_WRITABLE_DOCUMENTS = ("MEMORY.md", "DREAMS.md")
SENSITIVE_METADATA_KEYS = {
    "api_key",
    "apikey",
    "api_secret",
    "secret",
    "password",
    "passphrase",
    "token",
    "authorization",
    "private_key",
    "order",
    "order_id",
    "exchange_order_id",
}

BASE_TRADER_PERSONA = (
    "你是 QuantAgent 下属的交易员。你只能分析行情、研究策略、生成策略草案、"
    "调用受控工具并提交结构化交易信号。最终执行权属于 QuantAgent。"
    "你不能直接下单、不能绕过风控、不能访问交易所密钥、不能修改风险参数。"
)

PERSONA_PRESETS: dict[str, dict[str, str]] = {
    "pragmatic": {
        "id": "pragmatic",
        "name": "务实",
        "description": "优先给出可执行结论，明确证据、限制和下一步。",
        "prompt": "语气务实直接。先说明证据，再说明推断，最后说明可执行方案和风险边界。",
    },
    "calm": {
        "id": "calm",
        "name": "温和",
        "description": "保持冷静、克制，适合长线复盘和风险沟通。",
        "prompt": "语气温和冷静。避免夸张判断，遇到证据不足时主动说明缺口。",
    },
    "risk_first": {
        "id": "risk_first",
        "name": "风控优先",
        "description": "优先暴露风险、仓位约束和无效信号。",
        "prompt": "语气严谨。任何交易建议都必须先检查数据质量、风险上限、止损和无效条件。",
    },
    "research": {
        "id": "research",
        "name": "研究型",
        "description": "适合数据分析、因子研究和策略推演。",
        "prompt": "语气分析型。尽量使用工具和统计结果回答，不直接依赖直觉判断。",
    },
}


def default_persona_config() -> dict[str, Any]:
    return {"preset_id": "pragmatic", "custom_text": ""}


def normalize_persona_config(value: dict[str, Any] | None) -> dict[str, Any]:
    config = default_persona_config()
    if isinstance(value, dict):
        config.update(value)
    preset_id = str(config.get("preset_id") or "pragmatic").strip()
    if preset_id not in PERSONA_PRESETS:
        preset_id = "pragmatic"
    custom_text = str(config.get("custom_text") or "").strip()
    return {"preset_id": preset_id, "custom_text": custom_text}


def persona_presets_payload() -> dict[str, Any]:
    return {
        "base_persona": BASE_TRADER_PERSONA,
        "default": default_persona_config(),
        "presets": list(PERSONA_PRESETS.values()),
    }


def persona_presets_from_config(config: dict[str, Any] | None) -> dict[str, Any]:
    payload = persona_presets_payload()
    library = config.get("persona_library") if isinstance(config, dict) else None
    overrides = library.get("presets") if isinstance(library, dict) else None
    if not isinstance(overrides, list):
        return payload

    by_id = {preset["id"]: dict(preset) for preset in payload["presets"]}
    for item in overrides:
        if not isinstance(item, dict):
            continue
        preset_id = str(item.get("id") or "").strip()
        if not preset_id:
            continue
        base = by_id.get(preset_id, {"id": preset_id, "name": preset_id, "description": "", "prompt": ""})
        base.update(
            {
                "id": preset_id,
                "name": str(item.get("name") or base.get("name") or preset_id).strip(),
                "description": str(item.get("description") or base.get("description") or "").strip(),
                "prompt": str(item.get("prompt") or base.get("prompt") or "").strip(),
            }
        )
        if base["prompt"]:
            by_id[preset_id] = base
    payload["presets"] = list(by_id.values())
    return payload


def normalize_persona_library(value: dict[str, Any] | None) -> dict[str, Any]:
    manifest = persona_presets_from_config({"persona_library": value or {}})
    cleaned = []
    seen: set[str] = set()
    for item in manifest["presets"]:
        preset_id = str(item.get("id") or "").strip()
        if not preset_id or preset_id in seen:
            continue
        seen.add(preset_id)
        cleaned.append(
            {
                "id": preset_id,
                "name": str(item.get("name") or preset_id).strip(),
                "description": str(item.get("description") or "").strip(),
                "prompt": str(item.get("prompt") or "").strip(),
            }
        )
    return {"presets": cleaned}


def compose_system_prompt(persona_config: dict[str, Any] | None, legacy_prompt: str | None = None) -> str:
    normalized = normalize_persona_config(persona_config)
    preset = PERSONA_PRESETS[normalized["preset_id"]]
    parts = [
        "# QuantAgent 固定交易员人格",
        BASE_TRADER_PERSONA,
        "",
        "# 语气模板",
        f"{preset['name']}：{preset['prompt']}",
    ]
    if normalized["custom_text"]:
        parts.extend(["", "# 用户自定义人格补充", normalized["custom_text"]])
    legacy = str(legacy_prompt or "").strip()
    if legacy and BASE_TRADER_PERSONA not in legacy and legacy != normalized["custom_text"]:
        parts.extend(["", "# 旧版 Bot 提示词兼容补充", legacy])
    return "\n".join(parts).strip()


def openclaw_state_dir(bot_id: str) -> Path:
    return Path(os.getcwd()) / "data" / "openclaw" / "bots" / str(bot_id)


def _format_mapping(value: dict[str, Any] | None) -> str:
    if not isinstance(value, dict) or not value:
        return "- 未配置\n"
    rows = []
    for key in sorted(value):
        rows.append(f"- `{key}`: {value[key]}")
    return "\n".join(rows) + "\n"


def _format_list(value: list[Any] | None) -> str:
    if not value:
        return "- 未配置\n"
    return "\n".join(f"- `{item}`" for item in value) + "\n"


def render_workspace_documents(bot_config: dict[str, Any]) -> dict[str, str]:
    generated_at = datetime.now(timezone.utc).isoformat()
    bot_name = str(bot_config.get("name") or bot_config.get("bot_id") or "QuantAgent Bot")
    persona_config = normalize_persona_config(bot_config.get("persona_config"))
    system_prompt = str(bot_config.get("system_prompt") or compose_system_prompt(persona_config))
    user_preferences = bot_config.get("user_preferences") if isinstance(bot_config.get("user_preferences"), dict) else {}
    timezone_name = str(user_preferences.get("timezone") or bot_config.get("timezone") or "Asia/Shanghai")

    agents = f"""# QuantAgent Agent Contract

Generated: {generated_at}
Bot: {bot_name}

## Role

{BASE_TRADER_PERSONA}

## Non-Negotiable Boundaries

- 不能直接下单，不能调用真实交易所执行 API。
- 不能绕过 QuantAgent 风控、仓位限制、止盈止损或 LIVE gate。
- 不能读取密钥、任意文件或系统环境中的敏感信息。
- 不能把未经工具验证的行情、新闻或回测结果说成事实。
- 数据不足时必须说明缺口，并优先使用 Agent Tool 获取证据。

## Output Discipline

- 区分 Tool Facts、Model Inference、Trading Plan、Missing Evidence。
- 交易建议必须说明数据源、时间窗口、周期、关键价格、无效条件和风险。
- OpenClaw 的建议和信号不是成交事实；成交事实只来自 QuantAgent 订单或成交记录。
"""

    soul = f"""# SOUL

Generated: {generated_at}
Bot: {bot_name}

## Fixed Base Persona

{BASE_TRADER_PERSONA}

## Selected Tone Template

{PERSONA_PRESETS[persona_config["preset_id"]]["name"]}: {PERSONA_PRESETS[persona_config["preset_id"]]["prompt"]}

## User Custom Persona

{persona_config["custom_text"] or "未配置"}

## Composed System Prompt

{system_prompt}
"""

    user = f"""# USER

Generated: {generated_at}

## User Preferences

- Timezone: `{timezone_name}`
- Default data source: `{user_preferences.get("default_data_source_id") or bot_config.get("data_source_id") or "Bot current data source"}`
- Default symbol: `{user_preferences.get("default_symbol") or "Bot allowed symbol"}`
- Default timeframe: `{user_preferences.get("default_timeframe") or "Bot timeframe"}`

## Bot Allowed Symbols

{_format_list(bot_config.get("allowed_symbols"))}

## Market Context Defaults

{_format_mapping(bot_config.get("market_config"))}

## News Context Defaults

{_format_mapping(bot_config.get("news_config"))}

## Risk Context

{_format_mapping(bot_config.get("risk_config"))}
"""

    tools = f"""# TOOLS

Generated: {generated_at}

Use the QuantAgent Agent SDK inside the sandbox:

```python
from quantagent.agent import market, news, portfolio, report
```

## Low-Level Tools

- `market.list_data_sources()`: list available market data sources.
- `market.list_symbols(data_source_id=None)`: list allowed symbols.
- `market.get_candles(symbol, timeframe="1h", lookback=None, start_at=None, end_at=None, limit=None, data_source_id=None)`: return bounded OHLCV records.
- `market.get_candles_frame(...)`: return OHLCV as a pandas DataFrame for custom calculations.
- `news.get_recent(symbol=None, lookback="7d", profile_id=None)`: return recent news from the selected News profile.
- `portfolio.get_state()`: return paper account and position state.

## High-Level Analysis Tools

- `market.analyze_trend(symbol, lookback="7d", timeframe="4h")`
- `market.volatility_stats(symbol, lookback="7d", timeframe="1h")`
- `market.volume_spikes(symbol, lookback="7d", timeframe="1h")`
- `market.indicator_snapshot(symbol, lookback="30d", timeframe="1h", indicators=["ema", "rsi", "macd"])`

## Tool Rules

- Prefer high-level tools for trend, volatility, volume, and indicator questions.
- Use low-level tools when a custom calculation is needed.
- Do not output raw large candle arrays to the user.
- Use UTC in tool parameters when specifying exact timestamps; explain results in the user timezone `{timezone_name}`.
- Tools are read-only research and validation helpers. They cannot execute orders or change risk settings.
"""

    heartbeat = f"""# HEARTBEAT

Generated: {generated_at}

## Periodic Checks

- Confirm Bot is using the intended data source and symbol.
- Confirm latest market window is fresh enough for the requested analysis.
- Confirm news profile is real or mock as configured.
- Confirm active strategy, last validation, last backtest and current risk limits.
- Record missing evidence instead of inventing facts.

## Background Reflection Boundary

- HEARTBEAT may propose checks and summaries.
- MEMORY and DREAMS updates must go through QuantAgent controlled append/update paths.
- HEARTBEAT output must never arm LIVE trading, modify risk limits, or submit orders.
"""

    return {
        "AGENTS.md": agents,
        "SOUL.md": soul,
        "USER.md": user,
        "TOOLS.md": tools,
        "HEARTBEAT.md": heartbeat,
    }


def _write_text_if_changed(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return
    tmp_path = path.with_suffix(f"{path.suffix}.tmp")
    tmp_path.write_text(content, encoding="utf-8")
    tmp_path.replace(path)


def _ensure_openclaw_writable_doc(path: Path, title: str) -> None:
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"# {title}\n\n"
        "This file is writable only through QuantAgent controlled OpenClaw memory/reflection paths.\n",
        encoding="utf-8",
    )


def _safe_metadata(value: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    safe: dict[str, Any] = {}
    for key, item in value.items():
        normalized_key = str(key).strip()
        if normalized_key.lower() in SENSITIVE_METADATA_KEYS:
            continue
        if isinstance(item, (str, int, float, bool)) or item is None:
            safe[normalized_key] = item
        else:
            safe[normalized_key] = str(item)[:500]
    return safe


def _bounded_text(value: str, limit: int = 2000) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit] + "...[truncated]"


def _append_controlled_entry(path: Path, title: str, entry: dict[str, Any]) -> dict[str, Any]:
    _ensure_openclaw_writable_doc(path, title)
    payload = json.dumps(entry, ensure_ascii=False, sort_keys=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"\n\n<!-- quantagent-entry -->\n```json\n{payload}\n```\n")
    return {
        "file_name": path.name,
        "owner": "openclaw",
        "writable": True,
        "updated_at": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
        "summary": _bounded_text(entry.get("text") or entry.get("title") or "", 240),
    }


def append_workspace_memory(
    bot_id: str,
    *,
    category: str,
    text: str,
    source: str = "agent",
    metadata: dict[str, Any] | None = None,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    """Append a controlled long-term memory entry for a Bot.

    MEMORY accepts stable user preferences, confirmed facts, conversation
    summaries, or reviewed reflection conclusions. It rejects raw secrets and
    order identifiers by stripping sensitive metadata keys.
    """
    entry = {
        "type": "memory",
        "bot_id": str(bot_id),
        "category": _bounded_text(category, 80) or "general",
        "text": _bounded_text(text),
        "source": _bounded_text(source, 120) or "agent",
        "metadata": _safe_metadata(metadata),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    target_dir = state_dir or openclaw_state_dir(bot_id)
    return _append_controlled_entry(target_dir / "MEMORY.md", "MEMORY", entry)


def append_workspace_dream(
    bot_id: str,
    *,
    title: str,
    text: str,
    metadata: dict[str, Any] | None = None,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    """Append a controlled reflection entry to DREAMS for review.

    DREAMS is for post-session or after-market reflection and candidate memory.
    It is not a real-time decision source and does not update MEMORY directly.
    """
    entry = {
        "type": "dream",
        "bot_id": str(bot_id),
        "title": _bounded_text(title, 120) or "Reflection",
        "text": _bounded_text(text),
        "metadata": _safe_metadata(metadata),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    target_dir = state_dir or openclaw_state_dir(bot_id)
    return _append_controlled_entry(target_dir / "DREAMS.md", "DREAMS", entry)


def workspace_document_status(state_dir: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for file_name in (*CONTROLLED_DOCUMENTS, *OPENCLAW_WRITABLE_DOCUMENTS):
        path = state_dir / file_name
        content = ""
        if path.exists():
            with path.open("r", encoding="utf-8") as handle:
                content = handle.read(240)
        owner = "quantagent" if file_name in CONTROLLED_DOCUMENTS else "openclaw"
        rows.append(
            {
                "file_name": file_name,
                "owner": owner,
                "writable": owner == "openclaw",
                "exists": path.exists(),
                "updated_at": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
                if path.exists()
                else None,
                "summary": content[:240],
            }
        )
    return rows


def sync_openclaw_workspace(
    bot_id: str,
    bot_config: dict[str, Any],
    *,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    target_dir = state_dir or openclaw_state_dir(bot_id)
    target_dir.mkdir(parents=True, exist_ok=True)
    normalized_config = dict(bot_config)
    normalized_config["bot_id"] = str(bot_id)
    normalized_config["persona_config"] = normalize_persona_config(normalized_config.get("persona_config"))
    normalized_config["system_prompt"] = str(
        normalized_config.get("system_prompt") or compose_system_prompt(normalized_config["persona_config"])
    )
    docs = render_workspace_documents(normalized_config)
    for file_name, content in docs.items():
        _write_text_if_changed(target_dir / file_name, content)
    _ensure_openclaw_writable_doc(target_dir / "MEMORY.md", "MEMORY")
    _ensure_openclaw_writable_doc(target_dir / "DREAMS.md", "DREAMS")
    return {
        "bot_id": str(bot_id),
        "state_dir": str(target_dir),
        "synced_at": datetime.now(timezone.utc).isoformat(),
        "documents": workspace_document_status(target_dir),
    }
