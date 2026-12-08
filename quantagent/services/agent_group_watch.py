from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, StringConstraints, TypeAdapter

from quantagent.services.agent_group_contract import Contract


class PriceWatch(Contract):
    kind: Literal["price_cross"]
    direction: Literal["above", "below"]
    price: float = Field(gt=0, le=1e12, allow_inf_nan=False)


class RangeWatch(Contract):
    kind: Literal["range_break"]
    direction: Literal["above", "below"]
    bars: int = Field(ge=5, le=50)


class VolumeWatch(Contract):
    kind: Literal["volume_spike"]
    bars: int = Field(ge=5, le=50)
    multiple: float = Field(gt=1, le=20, allow_inf_nan=False)


class NewsWatch(Contract):
    kind: Literal["news_match"]
    keyword: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)]


WatchList = TypeAdapter(Annotated[list[Annotated[PriceWatch | RangeWatch | VolumeWatch | NewsWatch,
                                                  Field(discriminator="kind")]], Field(max_length=12)])


def _outside(rule, rows):
    latest = rows[-1]
    field = rule["kind"]
    if field == "price_cross":
        target = rule["price"]
    else:
        window = rows[-rule["bars"] - 1:-1]
        if field == "volume_spike":
            baseline = sum(bar[5] for bar in window) / len(window)
            return baseline > 0 and latest[5] > baseline * rule["multiple"]
        target = max(bar[2] for bar in window) if rule["direction"] == "above" else min(bar[3] for bar in window)
    return latest[4] > target if rule["direction"] == "above" else latest[4] < target


def market_matches(rules, candles):
    return [rule for rule in rules if rule["kind"] != "news_match" and len(candles) >= rule.get("bars", 0) + 2
            and not _outside(rule, candles[:-1]) and _outside(rule, candles)]


def news_matches(rules, item):
    text = f'{item.get("headline") or ""} {item.get("summary") or ""}'.casefold()
    return [rule for rule in rules if rule["kind"] == "news_match" and rule["keyword"].casefold() in text]
