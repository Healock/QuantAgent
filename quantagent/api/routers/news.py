from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from quantagent.models.news import NewsEvent, NewsProfile
from quantagent.services.news_context import (
    ensure_builtin_news_profiles,
    serialize_news_event,
    serialize_news_profile,
)

router = APIRouter()


class NewsProfilePayload(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    mode: str = "mock"
    provider: str = "mock"
    description: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    is_default: bool = False


class NewsEventPayload(BaseModel):
    symbol: str
    headline: str
    source: str
    published_at: datetime
    summary: str | None = None
    sentiment: float | None = None
    tags: list[str] = Field(default_factory=list)


@router.get("/profiles")
async def list_news_profiles():
    await ensure_builtin_news_profiles()
    rows = await NewsProfile.all().order_by("-is_default", "name")
    return {"status": "success", "data": [serialize_news_profile(row) for row in rows]}


@router.post("/profiles")
async def create_news_profile(payload: NewsProfilePayload):
    if payload.mode not in {"real", "mock"}:
        raise HTTPException(status_code=400, detail="News profile mode must be real or mock.")
    if payload.is_default:
        await NewsProfile.filter(is_default=True).update(is_default=False)
    row = await NewsProfile.create(id=uuid.uuid4(), **payload.model_dump())
    return {"status": "success", "data": serialize_news_profile(row)}


@router.put("/profiles/{profile_id}")
async def update_news_profile(profile_id: str, payload: NewsProfilePayload):
    row = await NewsProfile.get_or_none(id=profile_id)
    if not row:
        raise HTTPException(status_code=404, detail="News profile not found.")
    if payload.mode not in {"real", "mock"}:
        raise HTTPException(status_code=400, detail="News profile mode must be real or mock.")
    if payload.is_default:
        await NewsProfile.filter(is_default=True).exclude(id=row.id).update(is_default=False)
    for key, value in payload.model_dump().items():
        setattr(row, key, value)
    await row.save()
    return {"status": "success", "data": serialize_news_profile(row)}


@router.get("/events")
async def list_news_events(profile_id: str, symbol: str = Query("ETH_USDT"), limit: int = Query(20, ge=1, le=100)):
    profile = await NewsProfile.get_or_none(id=profile_id)
    if not profile:
        raise HTTPException(status_code=404, detail="News profile not found.")
    normalized_symbol = symbol.upper().replace("/", "_")
    rows = await NewsEvent.filter(profile=profile, symbol=normalized_symbol).order_by("-published_at").limit(limit)
    return {"status": "success", "data": [serialize_news_event(row) for row in rows]}


@router.post("/profiles/{profile_id}/events")
async def insert_news_event(profile_id: str, payload: NewsEventPayload):
    profile = await NewsProfile.get_or_none(id=profile_id)
    if not profile:
        raise HTTPException(status_code=404, detail="News profile not found.")
    if profile.mode == "mock":
        row = await NewsEvent.create(
            id=uuid.uuid4(),
            profile=profile,
            symbol=payload.symbol.upper().replace("/", "_"),
            headline=payload.headline,
            source=f"manual:{payload.source}",
            published_at=payload.published_at.replace(tzinfo=None),
            summary=payload.summary,
            sentiment=payload.sentiment,
            tags=payload.tags,
            raw_payload={"event_source_type": "manual_mock_event", "mode": "mock", "ingested_via": "api"},
        )
        return {"status": "success", "data": serialize_news_event(row)}
    row = await NewsEvent.create(
        id=uuid.uuid4(),
        profile=profile,
        symbol=payload.symbol.upper().replace("/", "_"),
        headline=payload.headline,
        source=payload.source,
        published_at=payload.published_at.replace(tzinfo=None),
        summary=payload.summary,
        sentiment=payload.sentiment,
        tags=payload.tags,
        raw_payload={"event_source_type": "manual_real_event", "mode": "real", "ingested_via": "api"},
    )
    return {"status": "success", "data": serialize_news_event(row)}
