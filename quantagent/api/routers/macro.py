from fastapi import APIRouter, HTTPException

from quantagent.services.agent_group_tool_errors import ToolRejection
from quantagent.services.macro_research import MacroQuery, query_macro, source_catalog
from quantagent.services.macro_sources import moment

router = APIRouter()


@router.get('/sources')
async def list_sources():
    return {'sources': source_catalog(), 'modes': ['research', 'as_of']}


@router.post('/query')
async def query(payload: MacroQuery):
    try:
        return await query_macro(payload, moment())
    except ToolRejection as exc:
        raise HTTPException(status_code=422, detail=exc.response()) from exc
