from types import SimpleNamespace

import pytest

from quantagent.services import data_sources
from quantagent.services.data_sources import DataSourceResolutionError, resolve_bot_data_source


async def test_resolve_bot_data_source_rejects_missing_explicit_source(monkeypatch):
    async def fake_get_or_none(**kwargs):
        return None

    async def fail_default_data_source():
        raise AssertionError("explicit data_source_id must not fall back to the default source")

    monkeypatch.setattr(data_sources.MarketDataSource, "get_or_none", fake_get_or_none)
    monkeypatch.setattr(data_sources, "default_data_source", fail_default_data_source)

    bot = SimpleNamespace(data_source_id="missing-source", market_config={"inherit_global": True})

    with pytest.raises(DataSourceResolutionError) as exc:
        await resolve_bot_data_source(bot)

    assert "missing-source" in str(exc.value)


async def test_resolve_bot_data_source_allows_inherited_global_default(monkeypatch):
    expected = SimpleNamespace(id="default-source")

    async def fake_default_data_source():
        return expected

    monkeypatch.setattr(data_sources, "default_data_source", fake_default_data_source)

    bot = SimpleNamespace(data_source_id=None, market_config={"inherit_global": True})

    assert await resolve_bot_data_source(bot) is expected
