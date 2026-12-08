from uuid import UUID

from fastapi import APIRouter, HTTPException, Query

from quantagent.models.execution import SignalExecutionEvent, TradingSignal
from quantagent.services.execution_signals import signal_data

router = APIRouter(prefix="/api/signals", tags=["Signals"])


@router.get("")
async def list_signals(
    group_id: UUID | None = None,
    status: str | None = None,
    limit: int = Query(50, ge=1, le=200),
):
    query = TradingSignal.all()
    if group_id is not None:
        query = query.filter(group_id=group_id)
    if status:
        query = query.filter(status=status.upper())
    return {
        "items": [
            signal_data(row)
            for row in await query.order_by("-created_at", "-id").limit(limit)
        ]
    }


@router.get("/{signal_id}")
async def get_signal(signal_id: UUID):
    signal = await TradingSignal.get_or_none(id=signal_id)
    if not signal:
        raise HTTPException(404, "SIGNAL_NOT_FOUND")
    events = await SignalExecutionEvent.filter(signal_id=signal.id).order_by("id")
    return {
        **signal_data(signal),
        "events": [
            {
                "id": row.id,
                "kind": row.kind,
                "payload": row.payload,
                "created_at": row.created_at.isoformat(),
                "delivered_at": row.delivered_at.isoformat()
                if row.delivered_at
                else None,
            }
            for row in events
        ],
    }
