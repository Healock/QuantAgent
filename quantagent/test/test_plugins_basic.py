import pytest

from plugins.builtin import basic


@pytest.mark.asyncio
async def test_basic_balance_tool_is_explicit_demo(monkeypatch):
    monkeypatch.setattr(basic, "_is_controlled", True)

    message = await basic.demo_get_account_balance("USDT")

    assert "demo" in message.lower()
    assert "not a real account" in message.lower()


@pytest.mark.asyncio
async def test_basic_order_tool_does_not_claim_order_intent_recorded(monkeypatch):
    monkeypatch.setattr(basic, "_is_controlled", True)

    message = await basic.demo_place_market_order("ETH_USDT", "BUY", 1)

    assert "demo" in message.lower()
    assert "not recorded" in message.lower()
    assert "Order intent recorded" not in message
