from fastapi import APIRouter

from quantagent.services.strategy_sdk_contract import strategy_sdk_contract

router = APIRouter()


@router.get("/contract")
async def get_strategy_sdk_contract():
    return {"status": "success", "data": strategy_sdk_contract()}
