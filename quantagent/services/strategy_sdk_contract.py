from __future__ import annotations

from typing import Any

from quantagent_strategy import SDK_VERSION


EMA_TEMPLATE = """from quantagent_strategy import Signal, SignalDirection, StrategyMeta

STRATEGY = StrategyMeta(
    name="EMA Crossover Contract Strategy",
    version="1.0.0",
    timeframe="1h",
    symbols=["ETH_USDT"],
    description="EMA trend strategy evaluated on closed candles.",
    warmup_bars=80,
    indicators=["ema"],
    tags=["ema", "trend"],
    parameters={"fast": 12, "slow": 26, "leverage": 2.0},
)

def generate_signal(ctx):
    fast = ctx.ta.ema(ctx.data["close"], length=STRATEGY.parameters["fast"])
    slow = ctx.ta.ema(ctx.data["close"], length=STRATEGY.parameters["slow"])
    if len(ctx.data) < STRATEGY.warmup_bars:
        return Signal(action="HOLD", direction=SignalDirection.NEUTRAL, reason="warmup")
    if fast.iloc[-2] <= slow.iloc[-2] and fast.iloc[-1] > slow.iloc[-1]:
        return Signal(direction=SignalDirection.LONG, leverage=STRATEGY.parameters["leverage"],
                      position_pct=0.1, stop_loss_pct=0.02, take_profit_pct=0.04,
                      reason="EMA bullish crossover")
    return Signal(action="HOLD", direction=SignalDirection.NEUTRAL, reason="no closed-candle trigger")
"""


MACD_TEMPLATE = """from quantagent_strategy import Signal, SignalDirection, StrategyMeta

STRATEGY = StrategyMeta(
    name="MACD Contract Strategy",
    version="1.0.0",
    timeframe="1h",
    symbols=["ETH_USDT"],
    description="MACD trend strategy evaluated on closed candles.",
    warmup_bars=120,
    indicators=["macd", "ema"],
    tags=["macd", "trend"],
    parameters={"fast": 12, "slow": 26, "signal": 9, "leverage": 2.0},
)

def generate_signal(ctx):
    macd = ctx.ta.macd(ctx.data["close"], fast=12, slow=26, signal=9)
    if len(ctx.data) < STRATEGY.warmup_bars or macd is None:
        return Signal(action="HOLD", direction=SignalDirection.NEUTRAL, reason="warmup")
    histogram = macd.iloc[:, 1]
    if histogram.iloc[-2] <= 0 < histogram.iloc[-1]:
        return Signal(direction=SignalDirection.LONG, leverage=STRATEGY.parameters["leverage"],
                      position_pct=0.1, stop_loss_pct=0.02, take_profit_pct=0.04,
                      reason="MACD histogram crossed above zero")
    return Signal(action="HOLD", direction=SignalDirection.NEUTRAL, reason="no closed-candle trigger")
"""


def strategy_sdk_contract(risk_config: dict[str, Any] | None = None) -> dict[str, Any]:
    risk = risk_config or {}
    return {
        "sdk": "quantagent_strategy",
        "sdk_version": SDK_VERSION,
        "required_exports": ["STRATEGY = StrategyMeta(...)", "generate_signal(ctx) -> Signal"],
        "objects": {
            "StrategyMeta": {
                "fields": {
                    "name": "str (required)",
                    "version": "str",
                    "timeframe": "str; default 1h",
                    "symbols": "list[str]",
                    "description": "str",
                    "warmup_bars": "int",
                    "author": "str",
                    "indicators": "list[str]",
                    "tags": "list[str]",
                    "parameters": "dict[str, JSON-safe value]",
                    "factor_dependencies": "alias -> {factor_id, version, parameters?}; require an exact published version",
                }
            },
            "Signal": {
                "fields": [
                    "action",
                    "direction",
                    "confidence",
                    "reason",
                    "leverage",
                    "position_pct",
                    "stop_loss_pct",
                    "take_profit_pct",
                    "stop_loss",
                    "take_profit",
                    "invalid_market",
                    "indicators",
                ]
            },
            "SignalDirection": ["LONG", "SHORT", "NEUTRAL"],
            "StrategyContext": {
                "fields": ["ctx.data", "ctx.history", "ctx.current", "ctx.previous", "ctx.close", "ctx.risk", "ctx.ta", "ctx.parameters", "ctx.factor(alias, output)"],
                "candle_columns": ["open", "high", "low", "close", "volume", "time"],
            },
        },
        "indicators": ["ctx.ta.ema", "ctx.ta.sma", "ctx.ta.macd", "ctx.ta.rsi", "ctx.ta.atr", "ctx.ta.bollinger"],
        "risk_limits": {
            "max_leverage": risk.get("max_leverage"),
            "default_leverage": risk.get("default_leverage"),
            "allowed_directions": risk.get("allowed_directions", ["LONG", "SHORT"]),
            "max_position_pct": risk.get("max_position_pct"),
            "fee_rate": risk.get("fee_rate"),
        },
        "constraints": [
            "Use only the documented fields; never guess new SDK constructor arguments.",
            "Evaluate strategy signals on closed candles and return HOLD during warmup or insufficient data.",
            "Do not use open, file access, network clients, subprocess, dynamic imports, or system commands.",
            "Do not submit orders or bypass QuantAgent risk control.",
        ],
        "templates": {"ema": EMA_TEMPLATE, "macd": MACD_TEMPLATE},
    }
