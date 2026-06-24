from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from quantagent.models.ai_model import ModelGroup, ModelProvider, SceneModelBinding, SceneModelFallback
from quantagent.services.secret_box import decrypt_secret


def read_secret_file(name: str) -> str:
    path = Path(os.getcwd()) / name
    if not path.exists():
        return ""
    try:
        return path.read_text(encoding="utf-8").strip()
    except Exception:
        return ""


def gemini_api_key() -> str:
    return os.getenv("GEMINI_API_KEY", "")


async def resolve_model_routing(model_group_id: str | None = None) -> dict[str, Any]:
    group = None
    if model_group_id:
        group = await ModelGroup.get_or_none(id=model_group_id)
    if not group:
        group = await ModelGroup.filter(is_default=True).first()
    if not group:
        return {"group": None, "scenes": {}}

    rows = await SceneModelBinding.filter(group=group).prefetch_related("scene", "provider")
    scenes = {}
    for row in rows:
        model_ref = f"{row.provider.name}/{row.model_name}" if "/" not in row.model_name else row.model_name
        scenes[row.scene.name] = {
            "provider": row.provider.name,
            "base_url": row.provider.base_url,
            "model": row.model_name,
            "model_ref": model_ref,
        }
    fallback_rows = await SceneModelFallback.filter(group=group, enabled=True).prefetch_related("scene", "provider").order_by(
        "scene__name", "priority", "created_at"
    )
    for row in fallback_rows:
        scene = scenes.setdefault(row.scene.name, {})
        fallback_model_ref = f"{row.provider.name}/{row.model_name}" if "/" not in row.model_name else row.model_name
        scene.setdefault("fallbacks", []).append(
            {
                "provider": row.provider.name,
                "base_url": row.provider.base_url,
                "model": row.model_name,
                "model_ref": fallback_model_ref,
                "priority": row.priority,
            }
        )
    return {
        "group": {"id": str(group.id), "name": group.name, "is_default": group.is_default},
        "scenes": scenes,
    }


def build_model_fallback_env_payload(
    manual_rows: list[dict[str, Any]],
    auto_candidates: list[dict[str, Any]] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    has_manual_config = bool(manual_rows)
    scenes: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for row in manual_rows:
        scene = str(row.get("scene") or "").strip()
        provider = str(row.get("provider") or "").strip()
        base_url = str(row.get("base_url") or "").strip().rstrip("/")
        api_key = str(row.get("api_key") or "")
        model = str(row.get("model") or "").strip()
        if not scene or not provider or not base_url or not api_key or not model:
            continue
        try:
            priority = int(row.get("priority") or 1)
        except (TypeError, ValueError):
            priority = 1
        scenes.setdefault(scene, []).append(
            (
                priority,
                {
                    "provider": provider,
                    "base_url": base_url,
                    "api_key": api_key,
                    "model": model,
                },
            )
        )
    if scenes:
        return {
            scene: [candidate for _, candidate in sorted(rows, key=lambda item: item[0])]
            for scene, rows in sorted(scenes.items())
        }
    if has_manual_config:
        return {}
    verified_auto = [
        {key: value for key, value in candidate.items() if key != "model_verified"}
        for candidate in (auto_candidates or [])
        if candidate.get("model_verified") is True
    ]
    return {"*": verified_auto} if verified_auto else {}


async def _automatic_openai_compatible_candidates() -> list[dict[str, Any]]:
    providers = await ModelProvider.all().order_by("name")
    candidates = []
    for provider in providers:
        name = str(provider.name or "").strip().lower()
        base_url = str(provider.base_url or "").strip().rstrip("/")
        if name in {"google", "gemini", "anthropic"}:
            continue
        if "generativelanguage.googleapis.com" in base_url or "anthropic.com" in base_url:
            continue
        api_key = ""
        try:
            api_key = decrypt_secret(provider.api_key_encrypted)
        except Exception:
            api_key = ""
        if not api_key or not base_url:
            continue
        models = [str(item) for item in (provider.last_models or []) if item]
        if not models:
            continue
        model = next((item for item in models if "gemini" in item.lower()), None) or models[0]
        candidates.append(
            {
                "provider": name,
                "base_url": base_url,
                "api_key": api_key,
                "model": model,
                "model_verified": True,
            }
        )
    return candidates


async def openai_compatible_fallback_env(model_group_id: str | None = None) -> str:
    group = None
    if model_group_id:
        group = await ModelGroup.get_or_none(id=model_group_id)
    if not group:
        group = await ModelGroup.filter(is_default=True).first()

    manual_rows: list[dict[str, Any]] = []
    if group:
        rows = await SceneModelFallback.filter(group=group, enabled=True).prefetch_related("scene", "provider").order_by(
            "scene__name", "priority", "created_at"
        )
        for row in rows:
            api_key = ""
            try:
                api_key = decrypt_secret(row.provider.api_key_encrypted)
            except Exception:
                api_key = ""
            manual_rows.append(
                {
                    "scene": row.scene.name,
                    "provider": row.provider.name,
                    "base_url": row.provider.base_url,
                    "api_key": api_key,
                    "model": row.model_name,
                    "priority": row.priority,
                }
            )

    payload = build_model_fallback_env_payload(
        manual_rows,
        auto_candidates=await _automatic_openai_compatible_candidates(),
    )
    return json.dumps(payload, ensure_ascii=False) if payload else "{}"
