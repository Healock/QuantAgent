from __future__ import annotations

import ast
import importlib
import json
import math
import sys
import traceback
from pathlib import Path
from typing import Any
from types import MappingProxyType

import pandas as pd

from quantagent_strategy import SDK_VERSION, ta
from quantagent_strategy.context import RiskProfile, Signal, SignalDirection, StrategyContext, StrategyMeta


from quantagent_strategy.factors import FactorError, FactorEvaluator, run_factor_job
from quantagent_strategy.strategy_dsl import load_dsl_strategy


class InvalidSignalReturn(TypeError):
    pass


ALLOWED_IMPORT_ROOTS = {
    "math",
    "statistics",
    "pandas",
    "pandas_ta",
    "pandas_ta_classic",
    "quantagent_strategy",
}
FORBIDDEN_IMPORT_ROOTS = {
    "asyncio",
    "builtins",
    "ctypes",
    "docker",
    "httpx",
    "importlib",
    "multiprocessing",
    "os",
    "pathlib",
    "requests",
    "shutil",
    "socket",
    "subprocess",
    "sys",
    "threading",
    "urllib",
}
FORBIDDEN_CALLS = {
    "__import__",
    "breakpoint",
    "compile",
    "eval",
    "exec",
    "globals",
    "input",
    "locals",
    "open",
    "vars",
}


class CachedIndicators:
    def __init__(self, frame: pd.DataFrame):
        self.frame = frame
        self.cache: dict[tuple[Any, ...], Any] = {}

    def _series(self, series: Any, function: Any, name: str, *params: Any, **kwargs: Any) -> Any:
        column = getattr(series, "name", None)
        if column in self.frame.columns:
            key = (name, column, *params, *sorted(kwargs.items()))
            if key not in self.cache:
                self.cache[key] = function(self.frame[column], *params, **kwargs)
            result = self.cache[key]
            return result.iloc[: len(series)] if result is not None else result
        return function(series, *params, **kwargs)

    def ema(self, series: Any, length: int = 20, **kwargs: Any) -> Any:
        return self._series(series, ta.ema, "ema", length, **kwargs)

    def sma(self, series: Any, length: int = 20, **kwargs: Any) -> Any:
        return self._series(series, ta.sma, "sma", length, **kwargs)

    def rsi(self, series: Any, length: int = 14, **kwargs: Any) -> Any:
        return self._series(series, ta.rsi, "rsi", length, **kwargs)

    def macd(self, series: Any, fast: int = 12, slow: int = 26, signal: int = 9, **kwargs: Any) -> Any:
        column = getattr(series, "name", None)
        if column in self.frame.columns:
            key = ("macd", column, fast, slow, signal, *sorted(kwargs.items()))
            if key not in self.cache:
                self.cache[key] = ta.macd(self.frame[column], fast=fast, slow=slow, signal=signal, **kwargs)
            result = self.cache[key]
            return result.iloc[: len(series)] if result is not None else result
        return ta.macd(series, fast=fast, slow=slow, signal=signal, **kwargs)

    def atr(self, high: Any, low: Any, close: Any, length: int = 14, **kwargs: Any) -> Any:
        key = ("atr", length, *sorted(kwargs.items()))
        if key not in self.cache:
            self.cache[key] = ta.atr(self.frame["high"], self.frame["low"], self.frame["close"], length=length, **kwargs)
        result = self.cache[key]
        return result.iloc[: len(close)] if result is not None else result

    def bollinger(self, series: Any, length: int = 20, std: float = 2.0, **kwargs: Any) -> Any:
        column = getattr(series, "name", None)
        if column in self.frame.columns:
            key = ("bollinger", column, length, std, *sorted(kwargs.items()))
            if key not in self.cache:
                self.cache[key] = ta.bollinger(self.frame[column], length=length, std=std, **kwargs)
            result = self.cache[key]
            return result.iloc[: len(series)] if result is not None else result
        return ta.bollinger(series, length=length, std=std, **kwargs)


def validate_source(source: str) -> list[str]:
    errors: list[str] = []
    try:
        tree = ast.parse(source, filename="<quantagent_strategy>")
    except SyntaxError as exc:
        return [f"SyntaxError: {exc.msg} at line {exc.lineno}"]

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and (
            node.attr.startswith("_") or node.attr.startswith("read_")
            or node.attr in {"eval", "query", "load", "save", "to_csv", "to_json", "to_pickle", "to_excel", "to_sql"}
        ):
            errors.append(f"Attribute '{node.attr}' is not allowed.")
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in FORBIDDEN_IMPORT_ROOTS or alias.name not in ALLOWED_IMPORT_ROOTS:
                    errors.append(f"Import '{alias.name}' is not allowed.")
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if node.level or not root or root in FORBIDDEN_IMPORT_ROOTS or node.module not in ALLOWED_IMPORT_ROOTS:
                errors.append(f"Import from '{node.module}' is not allowed.")
            elif any(alias.name.startswith(("_", "read_")) or alias.name == "*" for alias in node.names):
                errors.append("Wildcard, private and data-reading imports are not allowed.")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALLS:
                errors.append(f"Call '{node.func.id}()' is not allowed.")
            if isinstance(node.func, ast.Attribute) and node.func.attr in {"system", "popen", "run", "Popen"}:
                errors.append(f"Call '*.{node.func.attr}()' is not allowed.")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            errors.append("global/nonlocal state mutation is not allowed.")
    has_strategy = any(
        isinstance(node, (ast.Assign, ast.AnnAssign))
        and any(
            isinstance(target, ast.Name) and target.id == "STRATEGY"
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        )
        for node in tree.body
    )
    has_generate_signal = any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "generate_signal"
        for node in tree.body
    )
    if not has_strategy:
        errors.append("Strategy file must define STRATEGY = StrategyMeta(...).")
    if not has_generate_signal:
        errors.append("Strategy file must define generate_signal(ctx: StrategyContext) -> Signal.")
    return sorted(set(errors))


def _safe_import(name: str, globals_: Any = None, locals_: Any = None, fromlist: tuple = (), level: int = 0) -> Any:
    root = name.split(".")[0]
    if root not in ALLOWED_IMPORT_ROOTS or root in FORBIDDEN_IMPORT_ROOTS:
        raise ImportError(f"Import '{name}' is not allowed in QuantAgent strategies.")
    return importlib.import_module(name)


def load_strategy(source: str) -> tuple[dict[str, Any] | None, list[str]]:
    if source.lstrip().startswith("{"):
        try:
            return load_dsl_strategy(source), []
        except (FactorError, KeyError, TypeError, ValueError) as exc:
            return None, [f"Invalid strategy DSL: {exc}"]
    errors = validate_source(source)
    if errors:
        if "STRATEGY" not in source:
            errors.append("Strategy file must define STRATEGY = StrategyMeta(...).")
        if "generate_signal" not in source:
            errors.append("Strategy file must define generate_signal(ctx: StrategyContext) -> Signal.")
        return None, errors

    namespace: dict[str, Any] = {
        "__name__": "quantagent_user_strategy",
        "__builtins__": {
            "__import__": _safe_import,
            "abs": abs,
            "all": all,
            "any": any,
            "bool": bool,
            "dict": dict,
            "enumerate": enumerate,
            "float": float,
            "int": int,
            "len": len,
            "list": list,
            "max": max,
            "min": min,
            "pow": pow,
            "range": range,
            "round": round,
            "set": set,
            "str": str,
            "sum": sum,
            "tuple": tuple,
        },
        "math": math,
        "pd": pd,
        "ta": ta,
        "RiskProfile": RiskProfile,
        "Signal": Signal,
        "StrategyContext": StrategyContext,
        "StrategyMeta": StrategyMeta,
    }
    try:
        exec(compile(source, "<quantagent_strategy>", "exec"), namespace, namespace)
    except Exception:
        return None, [traceback.format_exc(limit=6)]

    meta = namespace.get("STRATEGY")
    generate_signal = namespace.get("generate_signal")
    if not isinstance(meta, StrategyMeta):
        return None, ["Strategy file must define STRATEGY = StrategyMeta(...)."]
    if not callable(generate_signal):
        return None, ["Strategy file must define generate_signal(ctx: StrategyContext) -> Signal."]
    return {"meta": meta, "generate_signal": generate_signal}, []


def _clamp_float(value: Any, default: float, minimum: float, maximum: float) -> float:
    try:
        parsed = float(value)
    except Exception:
        parsed = default
    return max(minimum, min(maximum, parsed))


def _risk_from_dict(raw: dict[str, Any]) -> RiskProfile:
    directions = raw.get("allowed_directions") or ["LONG", "SHORT"]
    if isinstance(directions, str):
        directions = [item.strip().upper() for item in directions.split(",")]
    directions = [item for item in directions if item in {"LONG", "SHORT"}] or ["LONG"]
    return RiskProfile(
        leverage=_clamp_float(raw.get("default_leverage") or raw.get("leverage"), 1.0, 1.0, 125.0),
        max_position_pct=_clamp_float(raw.get("max_position_pct"), 0.1, 0.001, 1.0),
        stop_loss_pct=_clamp_float(raw.get("stop_loss_pct"), 0.02, 0.001, 1.0),
        take_profit_pct=_clamp_float(raw.get("take_profit_pct"), 0.04, 0.001, 2.0),
        allowed_directions=directions,
        invalid_market_conditions=list(raw.get("invalid_market_conditions") or []),
    )


def _normalize_signal(value: Any) -> Signal:
    if isinstance(value, Signal):
        return value
    if isinstance(value, dict):
        return Signal(**{key: value for key, value in value.items() if key in Signal.__dataclass_fields__})
    raise InvalidSignalReturn(f"Strategy returned a non-Signal value: {type(value).__name__}.")


def _serialize_meta(meta: StrategyMeta) -> dict[str, Any]:
    return {
        "name": meta.name,
        "version": meta.version,
        "timeframe": meta.timeframe,
        "symbols": meta.symbols,
        "description": meta.description,
        "warmup_bars": meta.warmup_bars,
        "author": meta.author,
        "indicators": meta.indicators,
        "tags": meta.tags,
        "parameters": meta.parameters,
        "factor_dependencies": meta.factor_dependencies,
    }


def _factor_evaluators(meta, payload, frame):
    specs = payload.get("factor_specs") or {}
    if set(meta.factor_dependencies) != set(specs):
        raise FactorError("Every declared strategy factor must have a resolved, exact version.")
    for alias, ref in meta.factor_dependencies.items():
        if any(str(ref[key]) != specs[alias][key] for key in ("factor_id", "version")):
            raise FactorError(f"Mismatched pin for strategy factor {alias}.")
    if not specs:
        return {}
    candles = frame.to_dict("records")
    return {alias: FactorEvaluator(spec, candles) for alias, spec in specs.items()}


def _factor_values(evaluators, index):
    return MappingProxyType({alias: MappingProxyType(evaluator.at(index)) for alias, evaluator in evaluators.items()})


def run_backtest(source: str, payload: dict[str, Any]) -> dict[str, Any]:
    loaded, errors = load_strategy(source)
    if errors or not loaded:
        return {"status": "REJECTED", "validation_errors": errors, "sdk_version": SDK_VERSION}

    meta: StrategyMeta = loaded["meta"]
    generate_signal = loaded["generate_signal"]
    candles = payload.get("candles") or []
    if not candles:
        return {
            "status": "INSUFFICIENT_DATA",
            "validation_errors": [],
            "meta": _serialize_meta(meta),
            "metrics": {"candles": 0},
            "trades": [],
            "sdk_version": SDK_VERSION,
        }

    frame = pd.DataFrame(candles)
    frame["time"] = pd.to_datetime(frame["time"], utc=True).dt.tz_convert(None)
    for column in ("open", "high", "low", "close", "volume"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)

    risk_raw = dict(payload.get("risk_config") or {})
    strategy_risk = getattr(loaded["meta"], "risk", None)
    risk = _risk_from_dict(risk_raw)
    fee_rate = _clamp_float(risk_raw.get("fee_rate"), 0.0005, 0.0, 0.05)
    max_leverage = _clamp_float(risk_raw.get("max_leverage"), max(risk.leverage, 1.0), 1.0, 125.0)
    symbol = str((meta.symbols or payload.get("symbols") or ["ETH_USDT"])[0]).replace("/", "_")
    warmup = max(1, int(meta.warmup_bars or 80))
    evaluation_start_raw = payload.get("evaluation_start_at")
    evaluation_start_at = pd.to_datetime(evaluation_start_raw, utc=True).tz_convert(None) if evaluation_start_raw else None
    evaluation_start_index = warmup
    if evaluation_start_at is not None:
        matching_indexes = frame.index[frame["time"] >= evaluation_start_at].tolist()
        evaluation_start_index = max(warmup, int(matching_indexes[0])) if matching_indexes else len(frame)
    group_policy = payload.get("paper_group") is True
    evaluators = _factor_evaluators(meta, payload, frame)
    causal = group_policy or bool(payload.get("causal")) or bool(evaluators)
    cached_ta = ta if causal else CachedIndicators(frame)
    pending = None
    daily_losses = {}
    daily_streaks = {}

    position: dict[str, Any] | None = None
    equity = 0.0
    gross_equity = 0.0
    peak = 0.0
    max_drawdown = 0.0
    trades: list[dict[str, Any]] = []
    signal_points: list[dict[str, Any]] = []

    def close_position(index: int, reason: str, fill_price: float | None = None) -> None:
        nonlocal position, equity, gross_equity, peak, max_drawdown
        if not position:
            return
        price = float(frame.iloc[index]["close"]) if fill_price is None else fill_price
        raw_return = (price - position["entry_price"]) / position["entry_price"]
        price_return = raw_return if position["direction"] == "LONG" else -raw_return
        gross_return = price_return * position["leverage"] * position["position_pct"]
        fee_factor = (1 + price / position["entry_price"]) if group_policy else 2
        fee_cost = fee_rate * position["leverage"] * position["position_pct"] * fee_factor
        net_return = gross_return - fee_cost
        if group_policy:
            day = (frame.iloc[index]["time"] + pd.Timedelta(hours=1)).date()
            daily_losses[day] = daily_losses.get(day, 0.0) + max(0.0, -net_return)
            daily_streaks[day] = daily_streaks.get(day, 0) + 1 if net_return < 0 else 0
        gross_equity += gross_return
        equity += net_return
        peak = max(peak, equity)
        max_drawdown = min(max_drawdown, equity - peak)
        trade = {
            "symbol": symbol,
            "direction": position["direction"],
            "leverage": position["leverage"],
            "position_pct": position["position_pct"],
            "entry_price": round(position["entry_price"], 8),
            "exit_price": round(price, 8),
            "stop_loss_price": round(position["stop_loss_price"], 8),
            "take_profit_price": round(position["take_profit_price"], 8),
            "pnl_percent": net_return * 100,
            "reason": reason,
            "opened_at": position["opened_at"],
            "closed_at": frame.iloc[index]["time"].isoformat(),
        }
        trades.append(trade)
        signal_points.append(
            {
                "time": trade["closed_at"],
                "side": "SELL" if position["direction"] == "LONG" else "BUY",
                "phase": "EXIT",
                "price": price,
                "reason": reason,
            }
        )
        position = None

    for index in range(evaluation_start_index, len(frame)):
        row = frame.iloc[index]
        price = float(row["close"])
        if group_policy:
            if position:
                stop, target = position["stop_loss_price"], position["take_profit_price"]
                if float(row["open"]) < stop:
                    close_position(index, "stop gap", float(row["open"]))
                elif float(row["low"]) <= stop:
                    close_position(index, "stop loss", stop)
                elif float(row["high"]) >= target:
                    close_position(index, "take profit", target)
                if position:
                    marked = equity + (price / position["entry_price"] - 1) * position["position_pct"]
                    peak = max(peak, marked)
                    max_drawdown = min(max_drawdown, marked - peak)
                continue
            if pending:
                stop, target = pending["stop_loss_price"], pending["take_profit_price"]
                day = (row["time"] + pd.Timedelta(hours=1)).date()
                daily_limit = float(risk_raw.get("max_daily_loss_pct", 0.2))
                available = daily_limit - daily_losses.get(day, 0.0)
                if (0 < stop < price < target and available > 0
                        and daily_streaks.get(day, 0) < int(risk_raw.get("max_consecutive_losses", 3))):
                    relative_loss = (price - stop + fee_rate * (price + stop)) / price
                    pending["position_pct"] = min(pending["position_pct"] / (1 + fee_rate), available / relative_loss)
                    position = {**pending, "entry_price": price, "opened_at": row["time"].isoformat()}
                pending = None
                if position:
                    continue
        if position:
            if position["direction"] == "LONG":
                if price <= position["stop_loss_price"]:
                    close_position(index, "stop loss")
                    continue
                if price >= position["take_profit_price"]:
                    close_position(index, "take profit")
                    continue
            else:
                if price >= position["stop_loss_price"]:
                    close_position(index, "stop loss")
                    continue
                if price <= position["take_profit_price"]:
                    close_position(index, "take profit")
                    continue

        visible = frame.iloc[max(0, index + 1 - 360) : index + 1].reset_index(drop=True) if group_policy else (
            frame.iloc[:index + 1].copy(deep=True) if causal else frame
        )
        ctx = StrategyContext(candles=visible, symbol=symbol, timeframe=meta.timeframe,
                              index=len(visible)-1 if causal else index, risk=risk, ta=cached_ta,
                              factors=_factor_values(evaluators, index), parameters=dict(meta.parameters))
        try:
            signal = _normalize_signal(generate_signal(ctx))
        except InvalidSignalReturn as exc:
            return {
                "status": "INVALID_SIGNAL_RETURN",
                "validation_errors": [str(exc)],
                "meta": _serialize_meta(meta),
                "sdk_version": SDK_VERSION,
                "metrics": {"candles": len(frame), "invalid_signal_returns": 1},
                "trades": trades,
            }
        except Exception:
            return {
                "status": "ERROR",
                "validation_errors": [traceback.format_exc(limit=6)],
                "meta": _serialize_meta(meta),
                "sdk_version": SDK_VERSION,
            }

        raw_direction = signal.direction.value if isinstance(signal.direction, SignalDirection) else signal.direction
        direction = str(raw_direction or "").upper()
        action = str(signal.action or "HOLD").upper()
        if action == "HOLD" and direction == "LONG":
            action = "BUY"
        elif action == "HOLD" and direction == "SHORT":
            action = "SELL"
        elif direction in {"", "NEUTRAL"}:
            direction = "LONG" if action == "BUY" else "SHORT" if action == "SELL" else ""
        if position and ((position["direction"] == "LONG" and action == "SELL") or (position["direction"] == "SHORT" and action == "BUY")):
            close_position(index, signal.reason or "strategy exit")
            continue
        if position or action not in {"BUY", "SELL"} or (loaded.get("source_language") == "factor_dsl" and action == "SELL"):
            continue
        if group_policy and (direction != "LONG" or action != "BUY" or signal.invalid_market):
            continue
        if direction not in risk.allowed_directions:
            continue
        leverage = _clamp_float(signal.leverage, risk.leverage, 1.0, max_leverage)
        position_pct = _clamp_float(signal.position_pct, risk.max_position_pct, 0.001, risk.max_position_pct)
        stop_loss = _clamp_float(signal.stop_loss_pct, risk.stop_loss_pct, 0.001, 1.0)
        take_profit = _clamp_float(signal.take_profit_pct, risk.take_profit_pct, 0.001, 2.0)
        stop_move = stop_loss / max(leverage, 1e-9)
        take_move = take_profit / max(leverage, 1e-9)
        stop_loss_price = price * (1 - stop_move) if direction == "LONG" else price * (1 + stop_move)
        take_profit_price = price * (1 + take_move) if direction == "LONG" else price * (1 - take_move)
        if signal.stop_loss is not None:
            stop_loss_price = float(signal.stop_loss)
        if signal.take_profit is not None:
            take_profit_price = float(signal.take_profit)
        position = {
            "direction": direction,
            "entry_price": price,
            "opened_at": frame.iloc[index]["time"].isoformat(),
            "leverage": leverage,
            "position_pct": position_pct,
            "stop_loss_price": stop_loss_price,
            "take_profit_price": take_profit_price,
        }
        if group_policy:
            pending, position = position, None
            continue
        signal_points.append(
            {
                "time": position["opened_at"],
                "side": action,
                "phase": "ENTRY",
                "direction": direction,
                "price": price,
                "reason": signal.reason,
                "indicators": signal.indicators,
            }
        )

    if position:
        # Mark an unfinished paper position for return/drawdown, but do not count it as a completed trade.
        close_position(len(frame) - 1, "end of backtest")

    wins = len([trade for trade in trades if trade["pnl_percent"] > 0])
    trade_count = len(trades)
    long_trades = len([trade for trade in trades if trade["direction"] == "LONG"])
    short_trades = len([trade for trade in trades if trade["direction"] == "SHORT"])
    used_leverages = [float(trade["leverage"]) for trade in trades]
    metrics = {
        "total_return": round(equity, 6),
        "total_return_pct": round(equity * 100, 4),
        "gross_return": round(gross_equity, 6),
        "gross_return_pct": round(gross_equity * 100, 4),
        "net_return": round(equity, 6),
        "net_return_pct": round(equity * 100, 4),
        "max_drawdown": round(max_drawdown, 6),
        "max_drawdown_pct": round(max_drawdown * 100, 4),
        "win_rate": round(wins / trade_count, 6) if trade_count else None,
        "trade_count": trade_count,
        "long_trades": long_trades,
        "short_trades": short_trades,
        "candles": len(frame),
        "evaluation_candles": max(0, len(frame) - evaluation_start_index),
        "warmup_candles": min(evaluation_start_index, len(frame)),
        "evaluation_start": frame.iloc[evaluation_start_index]["time"].isoformat() if evaluation_start_index < len(frame) else None,
        "data_start": frame.iloc[0]["time"].isoformat() if len(frame) else None,
        "data_end": frame.iloc[-1]["time"].isoformat() if len(frame) else None,
        "leverage": round(max(used_leverages), 6) if used_leverages else risk.leverage,
        "min_used_leverage": round(min(used_leverages), 6) if used_leverages else None,
        "max_used_leverage": round(max(used_leverages), 6) if used_leverages else None,
        "max_leverage": max_leverage,
        "position_pct": risk.max_position_pct,
        "fee_rate": fee_rate,
        "funding_cost": None,
        "strategy_family": "python_quantagent_strategy",
        "sdk_version": SDK_VERSION,
    }
    if causal:
        metrics["execution_contract"] = "frozen_ohlcv_v1"
    if group_policy:
        metrics["paper_policy"] = "agent_group_v1"
    return {
        "status": "COMPLETED",
        "validation_errors": [],
        "meta": _serialize_meta(meta),
        "metrics": metrics,
        "trades": trades,
        "signals": signal_points,
        "sdk_version": SDK_VERSION,
    }


def run_latest_signal(source: str, payload: dict[str, Any]) -> dict[str, Any]:
    loaded, errors = load_strategy(source)
    if errors or not loaded:
        return {"status": "REJECTED", "validation_errors": errors, "sdk_version": SDK_VERSION}
    meta: StrategyMeta = loaded["meta"]
    candles = payload.get("candles") or []
    if len(candles) < max(1, int(meta.warmup_bars or 1)):
        return {
            "status": "COMPLETED",
            "signal": {"action": "HOLD", "reason": "Strategy warmup is incomplete."},
            "meta": _serialize_meta(meta),
            "sdk_version": SDK_VERSION,
        }
    frame = pd.DataFrame(candles)
    frame["time"] = pd.to_datetime(frame["time"], utc=True).dt.tz_convert(None)
    for column in ("open", "high", "low", "close", "volume"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
    risk = _risk_from_dict(dict(payload.get("risk_config") or {}))
    symbol = str((meta.symbols or payload.get("symbols") or ["ETH_USDT"])[0]).replace("/", "_")
    ctx = StrategyContext(
        candles=frame,
        symbol=symbol,
        timeframe=meta.timeframe,
        index=len(frame) - 1,
        risk=risk,
        ta=ta,
        factors=_factor_values(_factor_evaluators(meta, payload, frame), len(frame) - 1),
        parameters=dict(meta.parameters),
    )
    try:
        signal = _normalize_signal(loaded["generate_signal"](ctx))
    except InvalidSignalReturn as exc:
        return {
            "status": "INVALID_SIGNAL_RETURN",
            "validation_errors": [str(exc)],
            "meta": _serialize_meta(meta),
            "sdk_version": SDK_VERSION,
        }
    except Exception:
        return {"status": "ERROR", "validation_errors": [traceback.format_exc(limit=6)], "sdk_version": SDK_VERSION}
    raw_direction = signal.direction.value if isinstance(signal.direction, SignalDirection) else signal.direction
    direction = str(raw_direction or "").upper()
    action = str(signal.action or "HOLD").upper()
    if action == "HOLD" and direction == "LONG":
        action = "BUY"
    elif action == "HOLD" and direction == "SHORT":
        action = "SELL"
    return {
        "status": "COMPLETED",
        "meta": _serialize_meta(meta),
        "signal": {
            "action": action,
            "direction": direction or None,
            "reason": signal.reason,
            "confidence": signal.confidence,
            "leverage": signal.leverage,
            "position_pct": signal.position_pct,
            "stop_loss_pct": signal.stop_loss_pct,
            "take_profit_pct": signal.take_profit_pct,
            "stop_loss": signal.stop_loss,
            "take_profit": signal.take_profit,
            "invalid_market": signal.invalid_market,
            "indicators": signal.indicators,
            "price": float(frame.iloc[-1]["close"]),
            "time": frame.iloc[-1]["time"].isoformat(),
        },
        "sdk_version": SDK_VERSION,
    }


def run_signal_window(source: str, payload: dict[str, Any]) -> dict[str, Any]:
    loaded, errors = load_strategy(source)
    if errors or not loaded:
        return {"status": "REJECTED", "validation_errors": errors, "sdk_version": SDK_VERSION}
    meta: StrategyMeta = loaded["meta"]
    candles = payload.get("candles") or []
    frame = pd.DataFrame(candles)
    if frame.empty:
        return {"status": "COMPLETED", "signals": [], "meta": _serialize_meta(meta), "sdk_version": SDK_VERSION}
    frame["time"] = pd.to_datetime(frame["time"], utc=True).dt.tz_convert(None)
    for column in ("open", "high", "low", "close", "volume"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
    risk = _risk_from_dict(dict(payload.get("risk_config") or {}))
    symbol = str((meta.symbols or payload.get("symbols") or ["ETH_USDT"])[0]).replace("/", "_")
    start_index = max(int(meta.warmup_bars or 1), int(payload.get("start_index") or 0))
    evaluators = _factor_evaluators(meta, payload, frame)
    signals: list[dict[str, Any]] = []
    for index in range(start_index, len(frame)):
        ctx = StrategyContext(candles=frame.iloc[:index + 1].copy(deep=True), symbol=symbol, timeframe=meta.timeframe,
                              index=index, risk=risk, ta=ta, factors=_factor_values(evaluators, index),
                              parameters=dict(meta.parameters))
        try:
            signal = _normalize_signal(loaded["generate_signal"](ctx))
        except InvalidSignalReturn as exc:
            return {
                "status": "INVALID_SIGNAL_RETURN",
                "validation_errors": [str(exc)],
                "meta": _serialize_meta(meta),
                "signals": signals,
                "sdk_version": SDK_VERSION,
            }
        except Exception:
            return {"status": "ERROR", "validation_errors": [traceback.format_exc(limit=6)], "sdk_version": SDK_VERSION}
        raw_direction = signal.direction.value if isinstance(signal.direction, SignalDirection) else signal.direction
        direction = str(raw_direction or "").upper()
        action = str(signal.action or "HOLD").upper()
        if action == "HOLD" and direction == "LONG":
            action = "BUY"
        elif action == "HOLD" and direction == "SHORT":
            action = "SELL"
        if action not in {"BUY", "SELL"}:
            continue
        signals.append(
            {
                "action": action,
                "direction": direction or ("LONG" if action == "BUY" else "SHORT"),
                "reason": signal.reason,
                "confidence": signal.confidence,
                "leverage": signal.leverage,
                "position_pct": signal.position_pct,
                "stop_loss_pct": signal.stop_loss_pct,
                "take_profit_pct": signal.take_profit_pct,
                "indicators": signal.indicators,
                "price": float(frame.iloc[index]["close"]),
                "time": frame.iloc[index]["time"].isoformat(),
            }
        )
    return {"status": "COMPLETED", "meta": _serialize_meta(meta), "signals": signals, "sdk_version": SDK_VERSION}


def main() -> int:
    if len(sys.argv) != 3:
        print("Usage: python -m quantagent_strategy.runner <input.json> <output.json>", file=sys.stderr)
        return 2
    input_path = Path(sys.argv[1])
    output_path = Path(sys.argv[2])
    payload = json.loads(input_path.read_text(encoding="utf-8"))
    source = str(payload.get("source_code") or "")
    mode = str(payload.get("mode") or "backtest")
    if mode == "factor":
        result = run_factor_job(payload)
    elif mode == "validate":
        loaded, errors = load_strategy(source)
        result = {
            "status": "REJECTED" if errors or not loaded else "VALIDATED",
            "validation_errors": errors,
            "meta": _serialize_meta(loaded["meta"]) if loaded else None,
            "source_language": loaded.get("source_language", "python") if loaded else None,
            "factor_outputs": loaded.get("factor_outputs", []) if loaded else [],
            "sdk_version": SDK_VERSION,
        }
    else:
        handlers = {"signal": run_latest_signal, "signal_window": run_signal_window, "backtest": run_backtest}
        try:
            result = handlers[mode](source, payload)
        except (FactorError, KeyError, TypeError, ValueError) as exc:
            result = {"status": "ERROR", "validation_errors": [f"{type(exc).__name__}: {exc}"[:800]]}
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
