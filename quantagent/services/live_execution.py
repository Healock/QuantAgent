from __future__ import annotations

from typing import Any


def paper_execution_verified(evidence: dict[str, Any] | None) -> bool:
    evidence = evidence or {}
    return (
        int(evidence.get("trade_count") or 0) > 0
        and int(evidence.get("ledger_count") or 0) > 0
        and int(evidence.get("position_count") or 0) > 0
        and bool(evidence.get("pnl_updated"))
    )


def testnet_execution_verified(evidence: dict[str, Any] | None) -> bool:
    evidence = evidence or {}
    return bool(
        evidence.get("verified_at")
        and evidence.get("exchange")
        and evidence.get("order_id")
        and evidence.get("cancelled_order_id")
        and evidence.get("reconciled") is True
    )


def live_arm_blockers(
    *,
    force_paper_trade: bool,
    emergency_stop: bool,
    adapter_eligible: bool,
    strategy_passed: bool,
    paper_verified: bool,
    testnet_verified: bool,
) -> list[str]:
    blockers: list[str] = []
    if force_paper_trade:
        blockers.append("FORCE_PAPER_TRADE is enabled.")
    if emergency_stop:
        blockers.append("Emergency stop is active.")
    if not adapter_eligible:
        blockers.append("Exchange adapter is not eligible for live trading.")
    if not strategy_passed:
        blockers.append("Strategy has not passed a real-data backtest.")
    if not paper_verified:
        blockers.append("Bot has no verified paper-trading execution history.")
    if not testnet_verified:
        blockers.append("Exchange adapter has not completed testnet verification.")
    return blockers


def live_execution_config(risk_config: dict[str, Any] | None) -> dict[str, Any]:
    config = risk_config or {}
    return {
        "margin_mode": "isolated",
        "default_leverage": float(config.get("default_leverage") or 1),
        "max_leverage": float(config.get("max_leverage") or 1),
        "max_position_pct": float(config.get("max_position_pct") or 0),
        "max_daily_loss_pct": float(config.get("max_daily_loss_pct") or 0),
        "requires_stop_loss": True,
        "requires_take_profit": True,
        "requires_reduce_only_protective_orders": True,
    }
