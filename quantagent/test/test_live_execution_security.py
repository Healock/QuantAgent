from quantagent.services.live_execution import live_arm_blockers, paper_execution_verified, testnet_execution_verified


def test_live_arm_blockers_require_safe_gates():
    blockers = live_arm_blockers(
        force_paper_trade=True,
        emergency_stop=True,
        adapter_eligible=False,
        strategy_passed=False,
        paper_verified=False,
        testnet_verified=False,
    )

    assert "FORCE_PAPER_TRADE is enabled." in blockers
    assert "Emergency stop is active." in blockers
    assert "Exchange adapter is not eligible for live trading." in blockers
    assert "Strategy has not passed a real-data backtest." in blockers


def test_live_arm_has_no_blockers_only_after_all_gates():
    assert live_arm_blockers(
        force_paper_trade=False,
        emergency_stop=False,
        adapter_eligible=True,
        strategy_passed=True,
        paper_verified=True,
        testnet_verified=True,
    ) == []


def test_paper_execution_requires_full_ledger_evidence():
    assert paper_execution_verified({"trade_count": 1, "ledger_count": 0, "position_count": 0}) is False
    assert paper_execution_verified({"trade_count": 1, "ledger_count": 1, "position_count": 1, "pnl_updated": True}) is True


def test_testnet_execution_requires_order_lifecycle_evidence():
    assert testnet_execution_verified({"verified_at": "2026-06-09T00:00:00"}) is False
    assert testnet_execution_verified(
        {
            "verified_at": "2026-06-09T00:00:00",
            "exchange": "gate",
            "order_id": "open-1",
            "cancelled_order_id": "stop-1",
            "reconciled": True,
        }
    ) is True
