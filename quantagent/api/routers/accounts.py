from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from quantagent.models import AgentGroup
from quantagent.models.execution import TradingSignal
from quantagent.services.agent_group_contract import GroupError
from quantagent.services.execution_accounts import (
    account_rows,
    account_snapshot,
    resolve_account,
)
from quantagent.services.execution_signals import (
    account_snapshot_for_group,
    set_group_execution,
    signal_data,
)
from quantagent.models.execution import GroupExecutionConfig

router = APIRouter(prefix="/api", tags=["Accounts"])


class ExecutionSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["observe", "paper"]
    account_id: UUID | None = None


@router.get("/accounts")
async def list_accounts():
    return {"items": await account_rows()}


@router.get("/accounts/{account_id}")
async def get_account(account_id: UUID):
    account, kind = await resolve_account(account_id)
    if not account:
        raise HTTPException(404, "ACCOUNT_NOT_FOUND")
    return await account_snapshot(account, kind)


@router.get("/agent-groups/{group_id}/execution")
async def get_execution(group_id: UUID):
    if not await AgentGroup.filter(id=group_id).exists():
        raise HTTPException(404, "GROUP_NOT_FOUND")
    cfg = await GroupExecutionConfig.get_or_none(group_id=group_id)
    recent = (
        await TradingSignal.filter(group_id=group_id)
        .order_by("-created_at", "-id")
        .limit(10)
    )
    return {
        "group_id": str(group_id),
        "mode": cfg.mode if cfg else "observe",
        "account_id": str(cfg.account_id) if cfg and cfg.account_id else None,
        "account": await account_snapshot_for_group(group_id, operator=True),
        "recent_signals": [signal_data(signal) for signal in recent],
    }


@router.put("/agent-groups/{group_id}/execution")
async def put_execution(group_id: UUID, payload: ExecutionSettings):
    if not await AgentGroup.filter(id=group_id).exists():
        raise HTTPException(404, "GROUP_NOT_FOUND")
    try:
        await set_group_execution(group_id, payload.mode, payload.account_id)
    except GroupError as exc:
        raise HTTPException(409, str(exc)) from exc
    return await get_execution(group_id)
