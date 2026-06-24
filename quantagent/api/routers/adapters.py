from datetime import datetime
from typing import Optional
from uuid import UUID

import ccxt.async_support as ccxt
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from quantagent.models.exchange import ExchangeAdapter
from quantagent.services.secret_box import decrypt_secret, encrypt_secret, mask_secret

router = APIRouter()


class AdapterCreate(BaseModel):
    name: str
    exchange_code: str
    api_key: str
    api_secret: str
    passphrase: Optional[str] = None
    is_testnet: bool = False


class TestnetVerificationPayload(BaseModel):
    testnet_adapter_id: Optional[str] = None
    confirm_order_cycle_completed: bool = False
    order_id: Optional[str] = None
    cancelled_order_id: Optional[str] = None
    reconciled: bool = False


def _secret(adapter: ExchangeAdapter, encrypted_field: str, legacy_field: str) -> str:
    return decrypt_secret(getattr(adapter, encrypted_field, None) or getattr(adapter, legacy_field, None))


def serialize_adapter(adapter: ExchangeAdapter) -> dict:
    api_key = _secret(adapter, "api_key_encrypted", "api_key")
    api_secret = _secret(adapter, "api_secret_encrypted", "api_secret")
    return {
        "id": str(adapter.id),
        "name": adapter.name,
        "exchange_code": adapter.exchange_code,
        "api_key": mask_secret(api_key),
        "api_secret": mask_secret(api_secret),
        "has_passphrase": bool(adapter.passphrase_encrypted or adapter.passphrase),
        "is_testnet": adapter.is_testnet,
        "supports_perpetual": adapter.supports_perpetual,
        "supports_isolated_margin": adapter.supports_isolated_margin,
        "supports_protective_orders": adapter.supports_protective_orders,
        "tested_at": adapter.tested_at.isoformat() if adapter.tested_at else None,
        "testnet_verified_at": adapter.testnet_verified_at.isoformat() if adapter.testnet_verified_at else None,
        "testnet_verification_evidence": adapter.testnet_verification_evidence or {},
        "verified_by_testnet_adapter_id": str(adapter.verified_by_testnet_adapter_id) if adapter.verified_by_testnet_adapter_id else None,
        "eligible_for_live": adapter.eligible_for_live,
    }


async def _open_exchange(adapter: ExchangeAdapter):
    exchange_class = getattr(ccxt, adapter.exchange_code, None)
    if not exchange_class:
        raise HTTPException(status_code=400, detail="Unsupported CCXT exchange id.")
    exchange = exchange_class(
        {
            "apiKey": _secret(adapter, "api_key_encrypted", "api_key"),
            "secret": _secret(adapter, "api_secret_encrypted", "api_secret"),
            "password": _secret(adapter, "passphrase_encrypted", "passphrase"),
            "enableRateLimit": True,
            "options": {"defaultType": "swap"},
        }
    )
    if adapter.is_testnet:
        exchange.set_sandbox_mode(True)
    return exchange


@router.get("/")
async def list_adapters():
    return {"status": "success", "data": [serialize_adapter(adapter) for adapter in await ExchangeAdapter.all()]}


@router.get("/eligible-live")
async def list_live_eligible_adapters():
    rows = await ExchangeAdapter.filter(eligible_for_live=True, is_testnet=False).order_by("name")
    return {"status": "success", "data": [serialize_adapter(adapter) for adapter in rows]}


@router.post("/")
async def create_adapter(payload: AdapterCreate):
    adapter = await ExchangeAdapter.create(
        name=payload.name,
        exchange_code=payload.exchange_code,
        api_key=None,
        api_secret=None,
        passphrase=None,
        api_key_encrypted=encrypt_secret(payload.api_key),
        api_secret_encrypted=encrypt_secret(payload.api_secret),
        passphrase_encrypted=encrypt_secret(payload.passphrase),
        is_testnet=payload.is_testnet,
        eligible_for_live=False,
    )
    return {"status": "success", "message": "Exchange credentials saved with encryption.", "data": serialize_adapter(adapter)}


@router.delete("/{adapter_id}")
async def delete_adapter(adapter_id: UUID):
    adapter = await ExchangeAdapter.get_or_none(id=adapter_id)
    if adapter:
        await adapter.delete()
    return {"status": "success", "message": "Exchange adapter deleted."}


@router.post("/{adapter_id}/test")
async def test_adapter_connection(adapter_id: UUID):
    adapter = await ExchangeAdapter.get_or_none(id=adapter_id)
    if not adapter:
        raise HTTPException(status_code=404, detail="Exchange adapter not found.")
    exchange = await _open_exchange(adapter)
    try:
        markets = await exchange.load_markets()
        balance = await exchange.fetch_balance()
        has = getattr(exchange, "has", {}) or {}
        swap_markets = [market for market in markets.values() if market.get("swap") or market.get("future")]
        adapter.supports_perpetual = bool(swap_markets)
        adapter.supports_isolated_margin = bool(has.get("setMarginMode") or has.get("setLeverage"))
        adapter.supports_protective_orders = bool(has.get("createStopLossOrder") or has.get("createOrder"))
        adapter.tested_at = datetime.utcnow()
        adapter.eligible_for_live = False
        await adapter.save()
        usdt_free = (balance.get("USDT") or {}).get("free", 0.0)
        return {
            "status": "success",
            "message": f"Connection succeeded. USDT free: {usdt_free}. Run testnet order-cycle verification before LIVE binding.",
            "data": serialize_adapter(adapter),
        }
    except ccxt.AuthenticationError as exc:
        raise HTTPException(status_code=401, detail="Authentication failed for this exchange credential.") from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Exchange connection failed: {exc}") from exc
    finally:
        await exchange.close()


@router.post("/{adapter_id}/verify-testnet")
async def verify_testnet_adapter(adapter_id: UUID, payload: TestnetVerificationPayload):
    adapter = await ExchangeAdapter.get_or_none(id=adapter_id)
    if not adapter:
        raise HTTPException(status_code=404, detail="Exchange adapter not found.")
    if adapter.is_testnet:
        raise HTTPException(status_code=400, detail="Select a production adapter to unlock; provide its matching testnet adapter as evidence.")
    testnet = await ExchangeAdapter.get_or_none(id=payload.testnet_adapter_id) if payload.testnet_adapter_id else None
    if not testnet or not testnet.is_testnet or testnet.exchange_code != adapter.exchange_code:
        raise HTTPException(status_code=400, detail="A tested matching-exchange testnet adapter is required.")
    if not (adapter.supports_perpetual and adapter.supports_isolated_margin and adapter.supports_protective_orders):
        raise HTTPException(status_code=400, detail="Run production adapter capability testing before binding it for LIVE.")
    if not (testnet.supports_perpetual and testnet.supports_isolated_margin and testnet.supports_protective_orders):
        raise HTTPException(status_code=400, detail="Run capability testing on the matching testnet adapter first.")
    if not payload.confirm_order_cycle_completed:
        return {
            "status": "success",
            "data": serialize_adapter(adapter),
            "message": "Capabilities matched. Execute and confirm the testnet open/protective-close/cancel/reconcile cycle to unlock the production adapter.",
        }
    if not (payload.order_id and payload.cancelled_order_id and payload.reconciled):
        raise HTTPException(status_code=400, detail="Testnet order id, cancelled/protective order id, and reconciliation evidence are required.")
    adapter.testnet_verified_at = datetime.utcnow()
    adapter.verified_by_testnet_adapter_id = testnet.id
    adapter.testnet_verification_evidence = {
        "verified_at": adapter.testnet_verified_at.isoformat(),
        "exchange": adapter.exchange_code,
        "testnet_adapter_id": str(testnet.id),
        "order_id": payload.order_id,
        "cancelled_order_id": payload.cancelled_order_id,
        "reconciled": payload.reconciled,
    }
    adapter.eligible_for_live = True
    await adapter.save()
    return {"status": "success", "data": serialize_adapter(adapter), "message": "Testnet execution cycle recorded. Adapter is eligible for LIVE Bot binding."}
