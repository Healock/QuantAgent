from decimal import Decimal
from types import SimpleNamespace

from quantagent.services.paper_account import (
    DEFAULT_FEE_RATE,
    apply_paper_fill_to_position_state,
    normalize_paper_config,
    paper_account_config_for_bot,
)


def test_normalize_paper_config_supports_configured_account_terms():
    config = normalize_paper_config({"initial_cash": 25000, "currency": "USDC", "fee_rate": 0.0007})

    assert config["initial_cash"] == Decimal("25000")
    assert config["currency"] == "USDC"
    assert config["fee_rate"] == Decimal("0.0007")


def test_paper_account_config_prefers_bot_paper_config_over_risk_fee():
    bot = SimpleNamespace(
        paper_config={"initial_cash": "50000", "currency": "USD", "fee_rate": "0.0008"},
        risk_config={"fee_rate": 0.003},
    )

    config = paper_account_config_for_bot(bot)

    assert config["initial_cash"] == Decimal("50000")
    assert config["currency"] == "USD"
    assert config["fee_rate"] == Decimal("0.0008")


def test_paper_account_config_uses_risk_fee_only_when_paper_fee_missing():
    bot = SimpleNamespace(paper_config={"initial_cash": "12000"}, risk_config={"fee_rate": 0.002})

    config = paper_account_config_for_bot(bot)

    assert config["initial_cash"] == Decimal("12000")
    assert config["currency"] == "USDT"
    assert config["fee_rate"] == Decimal("0.002")


def test_paper_account_config_defaults_invalid_values():
    bot = SimpleNamespace(paper_config={"initial_cash": "-1", "currency": "", "fee_rate": "bad"}, risk_config={})

    config = paper_account_config_for_bot(bot)

    assert config["initial_cash"] == Decimal("10000")
    assert config["currency"] == "USDT"
    assert config["fee_rate"] == DEFAULT_FEE_RATE


def test_apply_paper_fill_updates_long_average_and_realized_pnl():
    state = apply_paper_fill_to_position_state(None, "BUY", Decimal("2"), Decimal("100"), allow_short=False)

    assert state["side"] == "LONG"
    assert state["quantity"] == Decimal("2")
    assert state["average_price"] == Decimal("100")

    state = apply_paper_fill_to_position_state(state, "SELL", Decimal("1"), Decimal("110"), allow_short=False)

    assert state["side"] == "LONG"
    assert state["quantity"] == Decimal("1")
    assert state["average_price"] == Decimal("100")
    assert state["realized_pnl"] == Decimal("10")


def test_apply_paper_fill_rejects_naked_short_when_short_not_allowed():
    state = apply_paper_fill_to_position_state(None, "SELL", Decimal("1"), Decimal("100"), allow_short=False)

    assert state["rejected"] is True
    assert state["reason"] == "Naked paper short is not enabled for this Bot."


def test_apply_paper_fill_allows_short_when_configured():
    state = apply_paper_fill_to_position_state(None, "SELL", Decimal("3"), Decimal("100"), allow_short=True)

    assert state["side"] == "SHORT"
    assert state["quantity"] == Decimal("3")
    assert state["average_price"] == Decimal("100")

    state = apply_paper_fill_to_position_state(state, "BUY", Decimal("1"), Decimal("90"), allow_short=True)

    assert state["side"] == "SHORT"
    assert state["quantity"] == Decimal("2")
    assert state["realized_pnl"] == Decimal("10")
