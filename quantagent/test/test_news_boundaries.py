from types import SimpleNamespace

from quantagent.services.news_context import serialize_news_event, serialize_news_profile


def test_real_news_profile_serialization_marks_provider_not_polling():
    profile = SimpleNamespace(
        id="profile-id",
        name="Real News Feed",
        mode="real",
        provider="rss",
        description=None,
        config={"endpoint": "https://example.test/rss"},
        is_default=False,
        created_at=None,
        updated_at=None,
    )

    payload = serialize_news_profile(profile)

    assert payload["real_provider_status"] == "configured_not_polling"


def test_news_event_serialization_exposes_event_source_type():
    event = SimpleNamespace(
        id="event-id",
        profile_id="profile-id",
        symbol="ETH_USDT",
        headline="Manual test",
        source="manual",
        published_at=None,
        summary=None,
        sentiment=None,
        tags=[],
        raw_payload={"event_source_type": "manual_mock_event"},
    )

    payload = serialize_news_event(event)

    assert payload["event_source_type"] == "manual_mock_event"
