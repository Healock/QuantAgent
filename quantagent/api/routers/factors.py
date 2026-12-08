from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from quantagent.services import factor_registry as registry
from quantagent_strategy.factors import FactorError

router = APIRouter()


class FactorPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str = ""


async def _call(operation):
    try:
        return await operation
    except registry.FactorNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except registry.FactorConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except FactorError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("")
async def list_factors():
    return {"items": await registry.list_factors()}


@router.post("", status_code=201)
async def create_factor(payload: FactorPayload):
    return await _call(registry.create_factor(payload.name, payload.description))


@router.get("/contract")
async def contract():
    return registry.factor_contract()


@router.get("/computations/{computation_id}")
async def computation(computation_id: str):
    return await _call(registry.get_factor_computation(computation_id, operator=True))


@router.get("/{factor_id}")
async def get_factor(factor_id: str):
    return await _call(registry.get_factor(factor_id))


@router.post("/{factor_id}/versions", status_code=201)
async def create_factor_version(factor_id: str, payload: dict):
    return await _call(registry.create_factor_version(factor_id, payload))


@router.get("/{factor_id}/versions/{version}")
async def factor_version(factor_id: str, version: str):
    return await _call(registry.get_factor_version(factor_id, version, published_only=False))


@router.post("/{factor_id}/versions/{version}/publish")
async def publish(factor_id: str, version: str):
    return await _call(registry.publish_factor_version(factor_id, version))


@router.get("/{factor_id}/computations")
async def computations(factor_id: str, version: str | None = None):
    return {"items": await _call(registry.list_factor_computations(factor_id, version))}
