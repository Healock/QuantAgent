from __future__ import annotations

import logging
import os
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

from quantagent.models.bot_instance import BotInstance
from quantagent.services.agent_tools import (
    AgentToolError,
    execute_agent_tool,
    run_agent_code_with_audit,
)

router = APIRouter()
logger = logging.getLogger(__name__)


class AgentToolRpcPayload(BaseModel):
    run_id: str
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class AgentCodeRunPayload(BaseModel):
    code: str = Field(min_length=1, max_length=20000)
    bot_id: str | None = None
    executor: Literal["docker"] = "docker"
    timeout_seconds: int = Field(default=45, ge=1, le=120)
    scene: str = Field(default="conversation", max_length=80)


def require_agent_code_admin(x_quantagent_admin_token: str = Header("")) -> bool:
    expected = os.getenv("QUANTAGENT_AGENT_CODE_ADMIN_TOKEN", "")
    if expected and x_quantagent_admin_token != expected:
        raise HTTPException(status_code=401, detail="Agent code execution requires an admin token.")
    return True


@router.post("/rpc")
async def agent_tool_rpc(payload: AgentToolRpcPayload, x_agent_tool_token: str = Header("")):
    try:
        result = await execute_agent_tool(
            run_id=payload.run_id,
            token=x_agent_tool_token,
            tool_name=payload.tool_name,
            arguments=payload.arguments,
        )
    except AgentToolError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception(
            "Agent tool RPC failed: run_id=%s tool=%s arguments=%s",
            payload.run_id,
            payload.tool_name,
            payload.arguments,
        )
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"status": "success", "data": result}


@router.post("/run-code")
async def run_agent_code(payload: AgentCodeRunPayload, request: Request, x_quantagent_admin_token: str = Header("")):
    if not getattr(request.state, "operator_authenticated", False):
        require_agent_code_admin(x_quantagent_admin_token)
    bot = await BotInstance.get_or_none(id=payload.bot_id) if payload.bot_id else None
    result = await run_agent_code_with_audit(
        code=payload.code,
        bot=bot,
        executor=payload.executor,
        timeout_seconds=payload.timeout_seconds,
        scene=payload.scene,
    )
    return {
        "status": "success" if result.get("status") == "COMPLETED" else "error",
        "data": result,
    }
