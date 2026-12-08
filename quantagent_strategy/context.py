from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal


Action = Literal["BUY", "SELL", "HOLD"]
Direction = Literal["LONG", "SHORT"]


class SignalDirection(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"
    NEUTRAL = "NEUTRAL"


@dataclass(frozen=True)
class StrategyMeta:
    name: str
    version: str = "1.0.0"
    timeframe: str = "1h"
    symbols: list[str] = field(default_factory=list)
    description: str = ""
    warmup_bars: int = 80
    author: str = ""
    indicators: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    parameters: dict[str, Any] = field(default_factory=dict)
    factor_dependencies: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RiskProfile:
    leverage: float = 1.0
    max_position_pct: float = 0.1
    stop_loss_pct: float = 0.02
    take_profit_pct: float = 0.04
    allowed_directions: list[Direction] = field(default_factory=lambda: ["LONG", "SHORT"])
    invalid_market_conditions: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Signal:
    action: Action = "HOLD"
    direction: Direction | SignalDirection | None = None
    confidence: float = 0.0
    reason: str = ""
    leverage: float | None = None
    position_pct: float | None = None
    stop_loss_pct: float | None = None
    take_profit_pct: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    invalid_market: bool = False
    indicators: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class StrategyContext:
    candles: Any
    symbol: str
    timeframe: str
    index: int
    risk: RiskProfile
    ta: Any
    factors: Any = field(default_factory=dict)
    parameters: Any = field(default_factory=dict)

    def factor(self, alias: str, output: str = "value") -> float | bool | None:
        return self.factors[alias][output]

    @property
    def current(self) -> Any:
        return self.candles.iloc[self.index]

    @property
    def previous(self) -> Any:
        return self.candles.iloc[max(0, self.index - 1)]

    @property
    def history(self) -> Any:
        return self.candles.iloc[: self.index + 1]

    @property
    def data(self) -> Any:
        return self.history

    @property
    def close(self) -> float:
        return float(self.current["close"])
