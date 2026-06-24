from __future__ import annotations

from typing import Any


def _pta():
    try:
        import pandas_ta as pandas_ta
        return pandas_ta
    except Exception:
        pass
    try:
        import pandas_ta_classic as pandas_ta
    except Exception as exc:  # pragma: no cover - reported by runner when dependency is missing.
        raise RuntimeError("pandas-ta-classic is not available in this strategy sandbox.") from exc
    return pandas_ta


def ema(series: Any, length: int = 20, **kwargs: Any) -> Any:
    return _pta().ema(series, length=length, **kwargs)


def sma(series: Any, length: int = 20, **kwargs: Any) -> Any:
    return _pta().sma(series, length=length, **kwargs)


def rsi(series: Any, length: int = 14, **kwargs: Any) -> Any:
    return _pta().rsi(series, length=length, **kwargs)


def atr(high: Any, low: Any, close: Any, length: int = 14, **kwargs: Any) -> Any:
    return _pta().atr(high=high, low=low, close=close, length=length, **kwargs)


def macd(series: Any, fast: int = 12, slow: int = 26, signal: int = 9, **kwargs: Any) -> Any:
    return _pta().macd(series, fast=fast, slow=slow, signal=signal, **kwargs)


def bollinger(series: Any, length: int = 20, std: float = 2.0, **kwargs: Any) -> Any:
    return _pta().bbands(series, length=length, std=std, **kwargs)
