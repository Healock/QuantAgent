from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from quantagent.models.news import NewsEvent, NewsProfile
from quantagent.models.plugin_data import PluginData


MOCK_PROFILE_NAME = "Mock News Timeline"
REAL_PROFILE_NAME = "Real News Feed"


def normalize_news_config(value: dict[str, Any] | None) -> dict[str, Any]:
    raw = value if isinstance(value, dict) else {}
    return {
        "inherit_global": raw.get("inherit_global", True) is not False,
        "profile_id": str(raw.get("profile_id")) if raw.get("profile_id") else None,
    }


async def ensure_builtin_news_profiles() -> None:
    mock, _ = await NewsProfile.get_or_create(
        name=MOCK_PROFILE_NAME,
        defaults={
            "id": uuid.uuid4(),
            "mode": "mock",
            "provider": "mock",
            "description": "Deterministic replay headlines for Bot workflow verification.",
            "config": {"scenario": "contract_research"},
            "is_default": True,
        },
    )
    if not mock.is_default:
        has_default = await NewsProfile.filter(is_default=True).exists()
        if not has_default:
            mock.is_default = True
            await mock.save()
    await NewsProfile.get_or_create(
        name=REAL_PROFILE_NAME,
        defaults={
            "id": uuid.uuid4(),
            "mode": "real",
            "provider": "rss",
            "description": "Real news provider profile; configure endpoint and credentials before polling.",
            "config": {"endpoint": "", "poll_interval_seconds": 60},
            "is_default": False,
        },
    )


async def resolve_news_profile(news_config: dict[str, Any] | None) -> NewsProfile | None:
    config = normalize_news_config(news_config)
    if not config["inherit_global"] and config["profile_id"]:
        profile = await NewsProfile.get_or_none(id=config["profile_id"])
        if profile:
            return profile
    plugin_config = await PluginData.get_or_none(plugin_name="news", bot=None)
    configured_mode = str(((plugin_config.config_data if plugin_config else {}) or {}).get("mode") or "").lower()
    if configured_mode == "mock":
        selected = await NewsProfile.get_or_none(name=MOCK_PROFILE_NAME)
        if selected:
            return selected
    if configured_mode == "real":
        selected = await NewsProfile.get_or_none(name=REAL_PROFILE_NAME)
        if selected:
            return selected
    return await NewsProfile.filter(is_default=True).order_by("created_at").first()


def serialize_news_profile(profile: NewsProfile) -> dict[str, Any]:
    real_status = None
    if profile.mode == "real":
        real_status = "configured_not_polling"
    return {
        "id": str(profile.id),
        "name": profile.name,
        "mode": profile.mode,
        "provider": profile.provider,
        "real_provider_status": real_status,
        "description": profile.description,
        "config": profile.config or {},
        "is_default": profile.is_default,
        "created_at": profile.created_at.isoformat() if profile.created_at else None,
        "updated_at": profile.updated_at.isoformat() if profile.updated_at else None,
    }


def serialize_news_event(event: NewsEvent) -> dict[str, Any]:
    raw_payload = event.raw_payload or {}
    observed_at = getattr(event, "created_at", None)
    return {
        "id": str(event.id),
        "profile_id": str(event.profile_id) if event.profile_id else None,
        "symbol": event.symbol,
        "headline": event.headline,
        "source": event.source,
        "event_source_type": raw_payload.get("event_source_type") or raw_payload.get("mode") or "unknown",
        "published_at": event.published_at.isoformat() if event.published_at else None,
        "first_observed_at": observed_at.isoformat() if observed_at else None,
        "summary": event.summary,
        "sentiment": event.sentiment,
        "tags": event.tags or [],
    }


async def release_mock_news(
    profile: NewsProfile,
    symbol: str,
    up_to: datetime | None = None,
    max_events: int = 3,
) -> list[NewsEvent]:
    if profile.mode != "mock":
        return []
    base_time = (up_to or datetime.utcnow()).replace(tzinfo=None)
    scenarios = [
        (
            "Institutional inflow supports trend continuation",
            "Mock News",
            0.35,
            ["trend_confirmation"],
            "Replay headline indicating improving demand without changing execution authority.",
        ),
        (
            "Macro surprise raises short-term volatility risk",
            "Mock News",
            -0.55,
            ["major_news", "risk_off"],
            "Replay headline intended to test defensive signal handling.",
        ),
        (
            "Exchange liquidity disruption reported",
            "Mock News",
            -0.9,
            ["breaking", "extreme_risk"],
            "Replay headline intended to test HOLD or risk reduction rules.",
        ),
    ]
    released: list[NewsEvent] = []
    for index, (headline, source, sentiment, tags, summary) in enumerate(scenarios[: max(0, min(max_events, len(scenarios)))]):
        existing = await NewsEvent.get_or_none(profile=profile, symbol=symbol, headline=headline)
        if existing:
            released.append(existing)
            continue
        event = await NewsEvent.create(
            id=uuid.uuid4(),
            profile=profile,
            symbol=symbol,
            headline=headline,
            source=source,
            published_at=base_time - timedelta(hours=(len(scenarios) - index) * 6),
            summary=summary,
            sentiment=sentiment,
            tags=tags,
            raw_payload={"mode": "mock", "sequence": index + 1},
        )
        released.append(event)
    return released


async def news_context_for_bot(
    bot: Any,
    symbol: str | None = None,
    limit: int = 8,
    up_to: datetime | None = None,
    observed_up_to: datetime | None = None,
) -> dict[str, Any]:
    profile = await resolve_news_profile(getattr(bot, "news_config", None))
    if not profile:
        return {"profile": None, "events": [], "status": "no_profile"}
    selected_symbol = str(symbol or ((bot.allowed_symbols or ["ETH_USDT"])[0])).upper().replace("/", "_")
    query = NewsEvent.filter(profile=profile, symbol=selected_symbol)
    if up_to:
        query = query.filter(published_at__lte=up_to.replace(tzinfo=None))
    if observed_up_to:
        query = query.filter(created_at__lte=observed_up_to)
    rows = await query.order_by("-published_at").limit(limit)
    return {
        "profile": serialize_news_profile(profile),
        "events": [serialize_news_event(row) for row in rows],
        "status": "available" if rows else "no_news_available",
    }
