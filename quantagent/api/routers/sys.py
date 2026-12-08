import asyncio
import os
import uuid
from shutil import which

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from quantagent import __version__
from quantagent.services.agent_activity import snapshot as activity_snapshot
from quantagent.api.routers.auth import same_origin
from quantagent.api.routers.config import _set_env_value
from quantagent.core.logger import log_manager
from quantagent.core.token_auth import COOKIE
from quantagent.models.live_execution import ExecutionAuditEvent, ExecutionEnvironment
from quantagent.models.market_candle import MarketCandle
from quantagent.services.model_runtime import gemini_api_key

router = APIRouter()


class EmergencyStopPayload(BaseModel):
    active: bool
    mode: str = "block_new_orders"
    reason: str = "Operator request"


@router.get("/version")
async def get_version():
    return {"status": "success", "data": {"version": __version__}}


@router.get("/activities")
async def get_activities():
    return {"status": "success", "data": activity_snapshot()}


@router.get("/logs")
async def get_logs(limit: int = Query(default=200, ge=1, le=500)):
    return {"status": "success", "data": log_manager.history(limit)}


@router.get("/logs/live")
async def get_live_logs(after: str | None = Query(default=None, pattern=r"^[0-9a-f]{32}$")):
    return {"status": "success", "data": log_manager.live_batch(after)}


@router.get("/market-data")
async def get_market_data_status():
    rows = await MarketCandle.all().order_by("-timestamp").limit(200)
    by_symbol = {}
    for row in rows:
        key = f"{row.exchange}:{row.symbol}:{row.timeframe}"
        current = by_symbol.get(key)
        if current:
            current["sample_count"] += 1
            continue
        by_symbol[key] = {
            "exchange": row.exchange,
            "symbol": row.symbol,
            "timeframe": row.timeframe,
            "latest_timestamp": row.timestamp.isoformat() if row.timestamp else None,
            "latest_close": float(row.close),
            "sample_count": 1,
        }
    return {"status": "success", "data": list(by_symbol.values())}


@router.get("/runtime")
async def get_runtime_status():
    openclaw_command = os.getenv("OPENCLAW_COMMAND", "openclaw")
    openclaw_enabled = os.getenv("QUANTAGENT_USE_OPENCLAW", "false").lower() == "true"
    recent_logs = log_manager.history(100)
    error_count = len([row for row in recent_logs if str(row.get("level", "")).upper() in {"ERROR", "EXCEPTION", "CRITICAL"}])
    return {
        "status": "success",
        "data": {
            "engine": "online",
            "openclaw_enabled": openclaw_enabled,
            "openclaw_command": openclaw_command,
            "openclaw_command_available_in_engine": bool(which(openclaw_command)),
            "gemini_key_present": bool(gemini_api_key()),
            "recent_error_count": error_count,
            "log_buffer_size": len(recent_logs),
            "emergency_stop": os.getenv("EMERGENCY_STOP", "true").lower() == "true",
        },
    }


@router.post("/emergency-stop")
async def update_emergency_stop(payload: EmergencyStopPayload):
    if payload.mode not in {"block_new_orders", "cancel_open_orders"}:
        return {"status": "error", "message": "Unsupported emergency stop mode."}
    value = "True" if payload.active else "False"
    _set_env_value("EMERGENCY_STOP", value)
    os.environ["EMERGENCY_STOP"] = value
    await ExecutionAuditEvent.create(
        id=uuid.uuid4(),
        bot=None,
        event_type="emergency_stop_enabled" if payload.active else "emergency_stop_released",
        environment=ExecutionEnvironment.LIVE,
        payload={"mode": payload.mode, "reason": payload.reason},
    )
    return {
        "status": "success",
        "data": {"active": payload.active, "mode": payload.mode},
        "message": "Emergency stop state recorded. Live order execution remains blocked while active." if payload.active else "Emergency stop released; LIVE gates still apply.",
    }


@router.websocket("/ws/logs")
async def websocket_logs(websocket: WebSocket):
    store = websocket.app.state.token_store
    session = websocket.cookies.get(COOKIE, "")
    def authorized():
        return store is None or store.valid(session)

    if store and (not authorized() or not same_origin(websocket)):
        await websocket.close(code=1008)
        return
    await log_manager.connect(websocket, authorized)
    try:
        while authorized():
            try:
                await asyncio.wait_for(websocket.receive_text(), timeout=1 if store else None)
            except TimeoutError:
                pass
        await websocket.close(code=1008)
    except WebSocketDisconnect:
        pass
    finally:
        log_manager.disconnect(websocket)
