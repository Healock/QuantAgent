"""Verified subset of Gate market orders. This module does not send requests."""

from base64 import b32encode
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
from typing import Literal
from uuid import UUID

import ccxt
from ccxt.async_support import gate

VERIFIED_CCXT = "4.5.55"


class GateExecutionError(ValueError):
    pass


def quantity(value, *, positive=True):
    """Fail closed instead of letting the persisted amount round silently."""
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        raise GateExecutionError("INVALID_DECIMAL") from None
    if not result.is_finite() or (positive and result <= 0) or abs(result) >= Decimal("1e18"):
        raise GateExecutionError("INVALID_DECIMAL")
    with localcontext() as ctx:
        ctx.prec = 32
        if result != result.quantize(Decimal("1e-12")):
            raise GateExecutionError("UNSUPPORTED_DECIMAL_PRECISION")
    return result


@dataclass(frozen=True)
class Position:
    account_mode: Literal["single", "dual"]
    margin_mode: Literal["isolated", "cross"]
    # From QA's position read for the selected account and market; positive is long.
    signed_contracts: Decimal


@dataclass(frozen=True)
class MarketOrder:
    symbol: str
    product: Literal["spot", "usdt_swap"]
    amount_unit: Literal["quote_budget", "base_quantity", "contracts"]
    amount: Decimal
    side: Literal["buy", "sell"] | None = None
    direction: Literal["LONG", "SHORT"] | None = None
    action: Literal["OPEN", "REDUCE", "CLOSE"] | None = None


def client_order_id(order_id: UUID) -> str:
    return "t-" + b32encode(order_id.bytes).decode("ascii").rstrip("=").lower()


def _check_limits(value, limits):
    low, high = limits.get("min"), limits.get("max")
    if (low is not None and value < Decimal(str(low))) or (high is not None and value > Decimal(str(high))):
        raise GateExecutionError("OUTSIDE_MARKET_LIMITS")


def build_request(
    exchange: gate,
    order_id: UUID,
    spec: MarketOrder,
    *,
    position=None,
    reference_price=None,
):
    if not isinstance(exchange, gate) or ccxt.__version__ != VERIFIED_CCXT:
        raise GateExecutionError("UNVERIFIED_GATE_CCXT_VERSION")
    if spec.symbol not in (exchange.markets or {}):
        raise GateExecutionError("UNKNOWN_MARKET")
    market = exchange.markets[spec.symbol]
    if market.get("active") is not True:
        raise GateExecutionError("INACTIVE_MARKET")
    amount = quantity(spec.amount)
    params = {"clientOrderId": client_order_id(order_id), "timeInForce": "IOC"}
    if spec.product == "spot" and market.get("spot") and not market.get("contract"):
        if spec.side not in {"buy", "sell"} or position is not None or spec.direction or spec.action:
            raise GateExecutionError("INVALID_SPOT_ORDER")
        expected = "quote_budget" if spec.side == "buy" else "base_quantity"
        if spec.amount_unit != expected:
            raise GateExecutionError("ORDER_UNIT_MISMATCH")
        side = spec.side
        reduce_only = False
        params.update(
            account="spot",
            unifiedAccount=False,
            createMarketBuyOrderRequiresPrice=False,
        )
    elif (
        spec.product == "usdt_swap"
        and market.get("swap")
        and market.get("linear")
        and market.get("settle") == "USDT"
        and market.get("contract")
    ):
        if spec.amount_unit != "contracts" or spec.side is not None or spec.direction not in {"LONG", "SHORT"}:
            raise GateExecutionError("INVALID_CONTRACT_ORDER")
        if position is None or position.account_mode != "single" or position.margin_mode != "isolated":
            raise GateExecutionError("UNSUPPORTED_POSITION_MODE")
        signed = quantity(position.signed_contracts, positive=False)
        same_side = signed if spec.direction == "LONG" else -signed
        if spec.action == "OPEN":
            if same_side < 0:
                raise GateExecutionError("OPPOSITE_POSITION_MUST_BE_CLOSED")
        elif spec.action == "REDUCE":
            if not 0 < amount < same_side:
                raise GateExecutionError("INVALID_REDUCTION_SIZE")
        elif spec.action == "CLOSE":
            if same_side <= 0 or amount != same_side:
                raise GateExecutionError("CLOSE_REQUIRES_FULL_POSITION_SIZE")
        else:
            raise GateExecutionError("INVALID_CONTRACT_ACTION")
        if amount != amount.to_integral_value():
            raise GateExecutionError("WHOLE_CONTRACTS_REQUIRED")
        reduce_only = spec.action != "OPEN"
        side = "buy" if (spec.direction == "LONG") != reduce_only else "sell"
        params["reduceOnly"] = reduce_only
    else:
        raise GateExecutionError("UNSUPPORTED_GATE_PRODUCT")

    try:
        wire = exchange.create_order_request(spec.symbol, "market", side, str(amount), None, params)
    except (ccxt.InvalidOrder, ccxt.BadRequest) as exc:
        raise GateExecutionError("GATE_AMOUNT_OR_PRECISION_INVALID") from exc
    submitted = quantity(abs(Decimal(str(wire.get("size", wire.get("amount"))))))
    if submitted > amount or (spec.product == "usdt_swap" and submitted != amount):
        raise GateExecutionError("UNSAFE_PRECISION_ADJUSTMENT")

    limits = market.get("limits") or {}
    amount_limits, cost_limits = limits.get("amount") or {}, limits.get("cost") or {}
    if spec.amount_unit == "quote_budget":
        _check_limits(submitted, cost_limits)
    else:
        _check_limits(submitted, amount_limits)
    needs_price = (spec.amount_unit != "quote_budget" and any(v is not None for v in cost_limits.values())) or (
        spec.amount_unit == "quote_budget" and any(v is not None for v in amount_limits.values())
    )
    if needs_price:
        if reference_price is None:
            raise GateExecutionError("REFERENCE_PRICE_REQUIRED")
        price = quantity(reference_price)
        with localcontext() as ctx:
            ctx.prec = 80
            if spec.amount_unit == "quote_budget":
                _check_limits(submitted / price, amount_limits)
            else:
                multiplier = quantity(market["contractSize"]) if spec.product == "usdt_swap" else Decimal(1)
                _check_limits(submitted * multiplier * price, cost_limits)

    return {
        "symbol": spec.symbol,
        "product": spec.product,
        "amount_unit": spec.amount_unit,
        "amount_currency": {
            "quote_budget": market["quote"],
            "base_quantity": market["base"],
            "contracts": None,
        }[spec.amount_unit],
        "requested_amount": str(amount),
        "submitted_amount": str(submitted),
        "position_direction": spec.direction,
        "position_action": spec.action,
        "side": side,
        "reduce_only": reduce_only,
        "wire": wire,
    }
