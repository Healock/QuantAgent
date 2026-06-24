"""Pump virtual market ticks through a SIMULATION bot.

Run inside the engine container:
    docker exec -it quantagent-engine python /app/quantagent/test/test_pump.py

Set PUMP_STOP_AFTER=1 to stop the bot when the smoke test completes.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


BASE_URL = os.getenv("QUANTAGENT_BASE_URL", "http://127.0.0.1:7800").rstrip("/")
BOT_NAME = os.getenv("PUMP_BOT_NAME", "QuantAgent Pump Test")
STOP_AFTER = os.getenv("PUMP_STOP_AFTER", "0") == "1"


def request_json(method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = Request(f"{BASE_URL}{path}", data=body, headers=headers, method=method)
    try:
        with urlopen(request, timeout=10) as response:
            raw = response.read().decode("utf-8")
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {path} failed: HTTP {exc.code} {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"{method} {path} failed: {exc}") from exc

    return json.loads(raw) if raw else {}


def get_or_create_bot() -> dict[str, Any]:
    bots = request_json("GET", "/api/bots/").get("data", [])
    for bot in bots:
        if bot.get("name") == BOT_NAME:
            if bot.get("mode") != "SIMULATION":
                raise RuntimeError(f"Existing bot {BOT_NAME!r} is not SIMULATION mode.")
            return bot

    payload = {
        "name": BOT_NAME,
        "description": "Manual virtual market pump smoke test bot.",
        "system_prompt": (
            "You are a cautious QuantAgent simulation trader. Analyze virtual market ticks, "
            "draft a simple strategy, and emit structured BUY/SELL/HOLD signals only."
        ),
        "mode": "SIMULATION",
        "allowed_symbols": ["BTC_USDT"],
        "risk_config": {
            "max_position_pct": 0.05,
            "max_daily_loss_pct": 0.02,
            "max_consecutive_losses": 2,
        },
    }
    return request_json("POST", "/api/bots/", payload)["data"]


def start_bot(bot_id: str) -> dict[str, Any]:
    return request_json("POST", f"/api/bots/{bot_id}/start")["data"]


def stop_bot(bot_id: str) -> None:
    request_json("POST", f"/api/bots/{bot_id}/stop")


def send_virtual_ticks(bot_id: str) -> None:
    prices = [65000.0, 65120.0, 65280.0, 65420.0, 65390.0]
    for idx, price in enumerate(prices, start=1):
        request_json(
            "POST",
            f"/api/bots/{bot_id}/tick",
            {
                "symbol": "BTC_USDT",
                "price": price,
                "news": "Virtual pump test: liquidity is stable and risk appetite is mild.",
                "context": {
                    "source": "quantagent.test.test_pump",
                    "sequence": idx,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
            },
        )
        print(f"tick {idx}: BTC_USDT {price}", flush=True)
        time.sleep(0.4)


def latest_events(bot_id: str) -> list[dict[str, Any]]:
    return request_json("GET", f"/api/bots/{bot_id}/events").get("data", [])


def wait_for_analysis_and_signal(
    bot_id: str,
    ignored_event_ids: set[str],
    timeout_seconds: int = 25,
) -> tuple[dict[str, Any], dict[str, Any]]:
    deadline = time.time() + timeout_seconds
    last_analysis: dict[str, Any] | None = None
    last_signal: dict[str, Any] | None = None

    while time.time() < deadline:
        current_analysis = None
        current_signal = None
        for event in latest_events(bot_id):
            if event.get("id") in ignored_event_ids:
                continue
            if event.get("event_type") == "analysis" and current_analysis is None:
                current_analysis = event
            elif event.get("event_type") == "signal" and current_signal is None:
                current_signal = event
        last_analysis = current_analysis or last_analysis
        last_signal = current_signal or last_signal
        signal_payload = ((last_signal or {}).get("payload") or {}).get("payload") or {}
        if last_analysis and last_signal and signal_payload.get("action") in {"BUY", "SELL"}:
            return last_analysis, last_signal
        time.sleep(1)

    if last_analysis and last_signal:
        return last_analysis, last_signal
    raise RuntimeError("Timed out waiting for analysis and signal events.")


def summarize(analysis_event: dict[str, Any], signal_event: dict[str, Any]) -> None:
    analysis = (analysis_event.get("payload") or {}).get("payload") or {}
    signal = (signal_event.get("payload") or {}).get("payload") or {}
    strategy = signal.get("strategy") or analysis.get("strategy_draft") or {}

    print("\nanalysis:")
    print(f"  {analysis.get('market_summary', 'missing market summary')}")
    print("\nstrategy:")
    print(f"  name: {strategy.get('name', 'missing')}")
    print(f"  entry: {strategy.get('entry_rule', 'missing')}")
    print(f"  exit: {strategy.get('exit_rule', 'missing')}")
    print(f"  risk: {strategy.get('risk_rule', 'missing')}")
    print("\nsignal:")
    print(f"  action: {signal.get('action')}")
    print(f"  symbol: {signal.get('symbol')}")
    print(f"  amount: {signal.get('amount')}")
    print(f"  confidence: {signal.get('confidence')}")
    print(f"  reasoning: {signal.get('reasoning')}")


def main() -> int:
    bot = get_or_create_bot()
    bot_id = bot["id"]
    print(f"bot: {bot['name']} ({bot_id}) mode={bot['mode']} status={bot['status']}")

    if bot.get("status") == "RUNNING":
        stop_bot(bot_id)
        print("existing bot instance stopped before fresh pump run")

    ignored_event_ids = {event.get("id", "") for event in latest_events(bot_id)}

    start_bot(bot_id)
    print("bot started")
    time.sleep(2)

    send_virtual_ticks(bot_id)
    analysis_event, signal_event = wait_for_analysis_and_signal(bot_id, ignored_event_ids)
    summarize(analysis_event, signal_event)

    if STOP_AFTER:
        stop_bot(bot_id)
        print("\nbot stopped because PUMP_STOP_AFTER=1")
    else:
        print("\nbot left running for WebUI inspection. Stop it from the UI or /api/bots/{id}/stop.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"test_pump failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
