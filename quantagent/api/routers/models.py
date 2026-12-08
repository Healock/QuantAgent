from __future__ import annotations

import uuid
import os
from typing import Any, Optional

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from tortoise.exceptions import IntegrityError

from quantagent.models.ai_model import ModelGroup, ModelProvider, ModelScene, SceneModelBinding, SceneModelFallback
from quantagent.services.model_runtime import gemini_api_key
from quantagent.services.secret_box import decrypt_secret, encrypt_secret, mask_secret

router = APIRouter()

ENV_FILE_PATH = os.path.join(os.getcwd(), ".env")


BUILTIN_SCENES = [
    ("strategy_research", "策略研发、策略生成和复杂推理。"),
    ("real_time_analysis", "实时行情、新闻摘要和高频轻量判断。"),
    ("risk_management", "风控、仓位和异常状态决策。"),
    ("data_processing", "盘后复盘、数据清洗和摘要。"),
    ("backtest_optimization", "回测诊断、参数分析和修订建议。"),
    ("compliance", "合规检查、实盘约束和审计提示。"),
]

PROVIDER_PRESETS = [
    {"name": "google", "base_url": "https://generativelanguage.googleapis.com/v1beta", "description": "Google Gemini API"},
    {"name": "openai", "base_url": "https://api.openai.com/v1", "description": "OpenAI compatible API"},
    {"name": "deepseek", "base_url": "https://api.deepseek.com/v1", "description": "DeepSeek compatible API"},
    {"name": "anthropic", "base_url": "https://api.anthropic.com/v1", "description": "Anthropic API"},
    {"name": "openrouter", "base_url": "https://openrouter.ai/api/v1", "description": "OpenRouter compatible API"},
]


class ProviderPayload(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    base_url: str = Field(min_length=1, max_length=300)
    api_key: Optional[str] = None
    description: Optional[str] = None


class ProviderKeyPayload(BaseModel):
    api_key: str = Field(min_length=1)


class ScenePayload(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    description: Optional[str] = None


class BindingPayload(BaseModel):
    scene_id: str
    provider_id: str
    model_name: str = Field(min_length=1, max_length=160)


class FallbackPayload(BaseModel):
    scene_id: str
    provider_id: str
    model_name: str = Field(min_length=1, max_length=160)
    priority: int = Field(default=1, ge=1, le=20)
    enabled: bool = True


class GroupPayload(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: Optional[str] = None
    is_default: bool = False
    bindings: list[BindingPayload] = Field(default_factory=list)
    fallbacks: list[FallbackPayload] = Field(default_factory=list)


async def ensure_builtin_model_data() -> None:
    scene_rows: dict[str, ModelScene] = {}
    for name, description in BUILTIN_SCENES:
        scene, _ = await ModelScene.get_or_create(
            name=name,
            defaults={"id": uuid.uuid4(), "description": description, "is_builtin": True},
        )
        scene_rows[name] = scene
    provider_rows: dict[str, ModelProvider] = {}
    gemini_key = gemini_api_key()
    for item in PROVIDER_PRESETS:
        provider, _ = await ModelProvider.get_or_create(
            name=item["name"],
            defaults={
                "id": uuid.uuid4(),
                "base_url": item["base_url"],
                "description": item["description"],
                "api_key_encrypted": encrypt_secret(gemini_key) if item["name"] == "google" and gemini_key else None,
            },
        )
        provider_rows[item["name"]] = provider

    if not await ModelGroup.exists():
        group = await ModelGroup.create(
            id=uuid.uuid4(),
            name="Default Gemini Hybrid",
            description="[unverified_builtin] Pro handles strategy research and backtest optimization; Flash handles real-time/high-volume scenes. Test provider keys and model lists before live use.",
            is_default=True,
        )
        google = provider_rows.get("google")
        if google:
            pro_scenes = {"strategy_research", "backtest_optimization"}
            for scene_name, scene in scene_rows.items():
                model_name = "gemini-2.5-pro" if scene_name in pro_scenes else "gemini-2.5-flash"
                await SceneModelBinding.create(
                    id=uuid.uuid4(),
                    group=group,
                    scene=scene,
                    provider=google,
                    model_name=model_name,
                )


def _provider_data(provider: ModelProvider, include_models: bool = True) -> dict[str, Any]:
    key = ""
    try:
        key = decrypt_secret(provider.api_key_encrypted)
    except Exception:
        key = ""
    return {
        "id": str(provider.id),
        "name": provider.name,
        "base_url": provider.base_url,
        "api_key_masked": mask_secret(key),
        "has_api_key": bool(key),
        "description": provider.description,
        "last_models": provider.last_models if include_models else [],
        "created_at": provider.created_at.isoformat() if provider.created_at else None,
        "updated_at": provider.updated_at.isoformat() if provider.updated_at else None,
    }


def _ensure_env_file() -> None:
    if not os.path.exists(ENV_FILE_PATH):
        open(ENV_FILE_PATH, "w", encoding="utf-8").close()


def _set_env_value(key: str, value: str) -> None:
    _ensure_env_file()
    lines: list[str] = []
    found = False
    with open(ENV_FILE_PATH, "r", encoding="utf-8") as file:
        for raw_line in file.readlines():
            if raw_line.startswith(f"{key}="):
                lines.append(f"{key}={value}\n")
                found = True
            else:
                lines.append(raw_line)
    if not found:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] = f"{lines[-1]}\n"
        lines.append(f"{key}={value}\n")
    with open(ENV_FILE_PATH, "w", encoding="utf-8") as file:
        file.writelines(lines)


def _sync_provider_env_key(provider_name: str, api_key: str | None) -> None:
    if not api_key or api_key == "********":
        return
    env_key_by_provider = {
        "google": "GEMINI_API_KEY",
        "gemini": "GEMINI_API_KEY",
        "openai": "OPENAI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "deepseek": "DEEPSEEK_API_KEY",
        "alibaba-cloud": "ALIBABA_CLOUD_API_KEY",
    }
    env_key = env_key_by_provider.get(provider_name.strip().lower())
    if not env_key:
        return
    _set_env_value(env_key, api_key)
    os.environ[env_key] = api_key


def _scene_data(scene: ModelScene) -> dict[str, Any]:
    return {
        "id": str(scene.id),
        "name": scene.name,
        "description": scene.description,
        "is_builtin": scene.is_builtin,
        "created_at": scene.created_at.isoformat() if scene.created_at else None,
    }


async def _group_data(group: ModelGroup) -> dict[str, Any]:
    bindings = await SceneModelBinding.filter(group=group).prefetch_related("scene", "provider")
    fallbacks = await SceneModelFallback.filter(group=group).prefetch_related("scene", "provider").order_by(
        "scene__name", "priority", "created_at"
    )
    config_status = "unverified_builtin" if "[unverified_builtin]" in str(group.description or "") else "configured"
    return {
        "id": str(group.id),
        "name": group.name,
        "description": group.description,
        "config_status": config_status,
        "is_default": group.is_default,
        "bindings": [
            {
                "id": str(binding.id),
                "scene_id": str(binding.scene.id),
                "scene_name": binding.scene.name,
                "provider_id": str(binding.provider.id),
                "provider_name": binding.provider.name,
                "model_name": binding.model_name,
            }
            for binding in bindings
        ],
        "fallbacks": [
            {
                "id": str(fallback.id),
                "scene_id": str(fallback.scene.id),
                "scene_name": fallback.scene.name,
                "provider_id": str(fallback.provider.id),
                "provider_name": fallback.provider.name,
                "model_name": fallback.model_name,
                "priority": fallback.priority,
                "enabled": fallback.enabled,
            }
            for fallback in fallbacks
        ],
        "created_at": group.created_at.isoformat() if group.created_at else None,
        "updated_at": group.updated_at.isoformat() if group.updated_at else None,
    }


@router.get("/providers")
async def list_providers():
    await ensure_builtin_model_data()
    providers = await ModelProvider.all().order_by("name")
    return {"status": "success", "data": [_provider_data(item) for item in providers]}


@router.post("/providers")
async def create_provider(payload: ProviderPayload):
    provider_name = payload.name.strip().lower()
    try:
        provider = await ModelProvider.create(
            id=uuid.uuid4(),
            name=provider_name,
            base_url=payload.base_url.strip().rstrip("/"),
            api_key_encrypted=encrypt_secret(payload.api_key),
            description=payload.description,
        )
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail=f"Provider create failed: {exc}")
    _sync_provider_env_key(provider_name, payload.api_key)
    return {"status": "success", "data": _provider_data(provider)}


@router.put("/providers/{provider_id}")
async def update_provider(provider_id: str, payload: ProviderPayload):
    provider = await ModelProvider.get_or_none(id=provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")
    provider_name = payload.name.strip().lower()
    provider.name = provider_name
    provider.base_url = payload.base_url.strip().rstrip("/")
    provider.description = payload.description
    if payload.api_key and payload.api_key != "********":
        provider.api_key_encrypted = encrypt_secret(payload.api_key)
        _sync_provider_env_key(provider_name, payload.api_key)
    await provider.save()
    return {"status": "success", "data": _provider_data(provider)}


@router.put("/providers/{provider_id}/key")
async def update_provider_key(provider_id: str, payload: ProviderKeyPayload):
    provider = await ModelProvider.get_or_none(id=provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")
    provider.api_key_encrypted = encrypt_secret(payload.api_key)
    _sync_provider_env_key(provider.name, payload.api_key)
    await provider.save()
    return {"status": "success", "data": _provider_data(provider)}


@router.delete("/providers/{provider_id}")
async def delete_provider(provider_id: str):
    provider = await ModelProvider.get_or_none(id=provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")
    if await SceneModelBinding.filter(provider=provider).exists():
        raise HTTPException(status_code=400, detail="Provider is used by a model group")
    await provider.delete()
    return {"status": "success", "message": "Provider deleted"}


@router.post("/providers/{provider_id}/test")
async def test_provider(provider_id: str):
    provider = await ModelProvider.get_or_none(id=provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")
    api_key = decrypt_secret(provider.api_key_encrypted)
    if not api_key:
        raise HTTPException(status_code=400, detail="Provider has no API key")
    base_url = provider.base_url.rstrip("/")
    try:
        endpoint = httpx.URL(base_url)
    except httpx.InvalidURL:
        raise HTTPException(status_code=400, detail="Invalid provider API URL") from None
    if endpoint.scheme not in {"http", "https"} or not endpoint.host or endpoint.userinfo or endpoint.query or endpoint.fragment:
        raise HTTPException(status_code=400, detail="Invalid provider API URL")

    google_native = endpoint.host == "generativelanguage.googleapis.com" and not endpoint.path.endswith("/openai")
    if google_native:
        headers = {"x-goog-api-key": api_key}
    elif endpoint.host == "api.anthropic.com":
        headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
    else:
        headers = {"Authorization": f"Bearer {api_key}"}

    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
            response = await client.get(f"{base_url}/models", headers=headers)
            response.raise_for_status()
            data = response.json()
        rows = data.get("data", data.get("models")) if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise ValueError("Invalid model list")
        models = set()
        for item in rows:
            name = (item.get("id") or item.get("name")) if isinstance(item, dict) else None
            if isinstance(name, str) and name and api_key not in name:
                models.add(name.removeprefix("models/") if google_native else name)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=f"Provider responded with HTTP {exc.response.status_code}") from None
    except (httpx.HTTPError, ValueError):
        raise HTTPException(status_code=502, detail="Provider model request failed or returned an invalid list") from None
    provider.last_models = sorted(models)
    await provider.save()
    return {"status": "success", "data": {"models": provider.last_models, "count": len(provider.last_models)}}


@router.get("/scenes")
async def list_scenes():
    await ensure_builtin_model_data()
    scenes = await ModelScene.all().order_by("name")
    return {"status": "success", "data": [_scene_data(item) for item in scenes]}


@router.post("/scenes")
async def create_scene(payload: ScenePayload):
    if not payload.name:
        raise HTTPException(status_code=400, detail="Scene name is required")
    scene = await ModelScene.create(id=uuid.uuid4(), name=payload.name.strip(), description=payload.description, is_builtin=False)
    return {"status": "success", "data": _scene_data(scene)}


@router.put("/scenes/{scene_id}")
async def update_scene(scene_id: str, payload: ScenePayload):
    scene = await ModelScene.get_or_none(id=scene_id)
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found")
    if payload.name and not scene.is_builtin:
        scene.name = payload.name.strip()
    scene.description = payload.description
    await scene.save()
    return {"status": "success", "data": _scene_data(scene)}


@router.delete("/scenes/{scene_id}")
async def delete_scene(scene_id: str):
    scene = await ModelScene.get_or_none(id=scene_id)
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found")
    if scene.is_builtin:
        raise HTTPException(status_code=400, detail="Builtin scenes cannot be deleted")
    await scene.delete()
    return {"status": "success", "message": "Scene deleted"}


@router.get("/groups")
async def list_groups():
    await ensure_builtin_model_data()
    groups = await ModelGroup.all().order_by("-is_default", "name")
    return {"status": "success", "data": [await _group_data(group) for group in groups]}


async def _replace_bindings(group: ModelGroup, bindings: list[BindingPayload]) -> None:
    await SceneModelBinding.filter(group=group).delete()
    for item in bindings:
        scene = await ModelScene.get_or_none(id=item.scene_id)
        provider = await ModelProvider.get_or_none(id=item.provider_id)
        if not scene or not provider:
            continue
        await SceneModelBinding.create(
            id=uuid.uuid4(),
            group=group,
            scene=scene,
            provider=provider,
            model_name=item.model_name.strip(),
        )


async def _replace_fallbacks(group: ModelGroup, fallbacks: list[FallbackPayload]) -> None:
    await SceneModelFallback.filter(group=group).delete()
    priority_by_scene: dict[str, set[int]] = {}
    for item in fallbacks:
        scene = await ModelScene.get_or_none(id=item.scene_id)
        provider = await ModelProvider.get_or_none(id=item.provider_id)
        if not scene or not provider:
            continue
        scene_key = str(scene.id)
        priority = int(item.priority or 1)
        if priority in priority_by_scene.setdefault(scene_key, set()):
            priority = max(priority_by_scene[scene_key]) + 1
        priority_by_scene[scene_key].add(priority)
        await SceneModelFallback.create(
            id=uuid.uuid4(),
            group=group,
            scene=scene,
            provider=provider,
            model_name=item.model_name.strip(),
            priority=priority,
            enabled=item.enabled,
        )


@router.post("/groups")
async def create_group(payload: GroupPayload):
    if payload.is_default:
        await ModelGroup.all().update(is_default=False)
    group = await ModelGroup.create(
        id=uuid.uuid4(),
        name=payload.name.strip(),
        description=payload.description,
        is_default=payload.is_default,
    )
    await _replace_bindings(group, payload.bindings)
    await _replace_fallbacks(group, payload.fallbacks)
    return {"status": "success", "data": await _group_data(group)}


@router.put("/groups/{group_id}")
async def update_group(group_id: str, payload: GroupPayload):
    group = await ModelGroup.get_or_none(id=group_id)
    if not group:
        raise HTTPException(status_code=404, detail="Model group not found")
    if payload.is_default:
        await ModelGroup.exclude(id=group.id).update(is_default=False)
    group.name = payload.name.strip()
    group.description = payload.description
    group.is_default = payload.is_default
    await group.save()
    await _replace_bindings(group, payload.bindings)
    await _replace_fallbacks(group, payload.fallbacks)
    return {"status": "success", "data": await _group_data(group)}


@router.delete("/groups/{group_id}")
async def delete_group(group_id: str):
    group = await ModelGroup.get_or_none(id=group_id)
    if not group:
        raise HTTPException(status_code=404, detail="Model group not found")
    await group.delete()
    return {"status": "success", "message": "Model group deleted"}


@router.put("/groups/{group_id}/default")
async def set_default_group(group_id: str):
    group = await ModelGroup.get_or_none(id=group_id)
    if not group:
        raise HTTPException(status_code=404, detail="Model group not found")
    await ModelGroup.all().update(is_default=False)
    group.is_default = True
    await group.save()
    return {"status": "success", "data": await _group_data(group)}
