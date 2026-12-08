import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from quantagent.api.routers import macro as router
from quantagent.services import macro_archive, macro_official, macro_optional, macro_research
from quantagent.services.macro_sources import Batch

FIXTURES = Path(__file__).parent / 'fixtures' / 'macro'
UTC = timezone.utc


def read(name):
    return (FIXTURES / name).read_text(encoding='utf-8-sig')


def test_bls_release_keeps_actual_and_prior_period_revisions_separate():
    html = read('bls_employment.html')
    item = macro_official.employment_event(html, 'fixture')
    assert item['source_key'] == 'USDL-25-0133'
    assert item['report_period'] == '2025-01'
    assert item['release_not_before_at'] == '2025-02-07T13:30:00+00:00'
    assert item['actual_release_at'] is None
    assert item['values']['actual'] == {'nonfarm_payrolls_mom_sa_jobs': 143000, 'unemployment_rate_sa_pct': 4.0}
    assert item['values']['previous']['nonfarm_payrolls_mom_sa_jobs'] == {'2024-11': 212000, '2024-12': 256000}
    assert item['values']['revised']['nonfarm_payrolls_mom_sa_jobs'] == {'2024-11': 261000, '2024-12': 307000}
    assert macro_official.employment_event(html.replace('USDL-25-0133', ''), 'fixture') is None


def test_bea_release_requires_explicit_time_and_distinguishes_monthly_and_annual():
    html = read('bea_pce.html')
    item = macro_official.pce_event(html, 'fixture')
    assert item['source_key'] == 'BEA-25-03'
    assert item['report_period'] == '2024-12'
    assert item['release_not_before_at'] == '2025-01-31T13:30:00+00:00'
    assert item['values']['actual'] == {
        'pce_price_mom_pct': 0.3, 'core_pce_price_mom_pct': 0.2,
        'pce_price_yoy_pct': 2.6, 'core_pce_price_yoy_pct': 2.8,
    }
    assert macro_official.pce_event(html.replace('EST', 'EDT'), 'fixture') is None


async def test_fed_calendar_and_statement_cover_different_timestamp_precision(monkeypatch):
    async def get_html(_client, url):
        if url == macro_official.FED_CALENDAR:
            return read('fed_calendar.html')
        assert url.endswith('monetary20250129a.htm')
        return read('fed_statement.html')

    monkeypatch.setattr(macro_official, 'public_html', get_html)
    released = date(2025, 1, 29)
    batch = await macro_official.fomc_calendar(released, released, [])
    item, = batch.items
    assert item['release_not_before_at'] == '2025-01-29T19:00:00+00:00'
    assert item['scheduled_at'] is None and item['actual_release_at'] is None
    assert item['values']['actual'] == {'target_rate_lower_pct': 4.25, 'target_rate_upper_pct': 4.5}
    scheduled = date(2027, 5, 1)
    batch = await macro_official.fomc_calendar(scheduled, scheduled, [])
    item, = batch.items
    assert item['status'] == 'scheduled' and item['scheduled_at'] is None


@pytest.mark.parametrize(('fixture', 'source'), [('okx', 'okx_calendar'), ('te', 'trading_economics')])
def test_vendor_vintages_and_date_precision(fixture, source):
    raw = json.loads(read('vendors.json'))[fixture]
    now = datetime(2025, 2, 7, 13, 40, tzinfo=UTC)
    item = macro_optional.vendor_event(raw, source, 'fixture', now)
    assert item['scheduled_at'] == '2025-02-07T13:30:00+00:00'
    assert item['provider_updated_at'] == '2025-02-07T13:32:00.567000+00:00'
    assert item['actual_release_at'] is None and item['region'] == 'US'
    assert item['values'] == {'actual': '143K', 'forecast': '170K', 'previous': '256K', 'revised': '307K'}
    earlier = macro_optional.vendor_event(raw, source, 'fixture', now - timedelta(minutes=9))
    assert earlier['values'] == {'actual': None, 'forecast': '170K', 'previous': '256K', 'revised': None}
    raw['dateSpan' if fixture == 'okx' else 'DateSpan'] = '1'
    estimate = macro_optional.vendor_event(raw, source, 'fixture', now)
    assert estimate['scheduled_at'] is None and estimate['values']['actual'] is None


async def test_api_contract_and_optional_config(monkeypatch):
    monkeypatch.delenv('QUANTAGENT_MACRO_OKX_KEY', raising=False)
    monkeypatch.setenv('QUANTAGENT_MACRO_TE_KEY', 'fixture-secret')

    async def no_archive(_query, _cutoff):
        return [], False

    monkeypatch.setattr(macro_research, 'archive', no_archive)
    app = FastAPI()
    app.include_router(router.router, prefix='/api/macro')
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
        response = await client.get('/api/macro/sources')
        catalog = response.json()['sources']
        assert catalog['trading_economics']['enabled'] and not catalog['okx_calendar']['enabled']
        assert 'fixture-secret' not in response.text
        payload = {'mode': 'as_of', 'start_date': '2025-01-01', 'end_date': '2025-01-02'}
        result = await client.post('/api/macro/query', json=payload)
        assert result.status_code == 200 and result.json()['status'] == 'no_observations'
        result = await client.post('/api/macro/query', json={**payload, 'end_date': '2025-03-01'})
        assert result.status_code == 422 and result.json()['detail']['code'] == 'MACRO_INVALID_WINDOW'
        assert (await client.post('/api/macro/query', json={**payload, 'extra': True})).status_code == 422


async def test_archive_hooks_own_one_cancellable_poll(monkeypatch):
    called = asyncio.Event()

    async def refresh(start, end):
        assert (end - start).days == 9
        called.set()
        return {}

    monkeypatch.setenv('QUANTAGENT_MACRO_ARCHIVE_INTERVAL_SECONDS', '900')
    monkeypatch.setattr(macro_archive, 'refresh_macro', refresh)
    await macro_archive.start_macro_archive()
    try:
        task = macro_archive._task
        await macro_archive.start_macro_archive()
        assert task is macro_archive._task
        await asyncio.wait_for(called.wait(), timeout=1)
    finally:
        await macro_archive.stop_macro_archive()
    assert task.cancelled() and macro_archive._task is None


async def test_failed_provider_leaves_successful_provider_archived(monkeypatch):
    records = []
    day = date(2025, 1, 31)

    async def store(items, _observed):
        records.extend(items)

    async def broken(*_):
        raise httpx.ConnectError('fixture')

    async def succeeded(*_):
        return Batch([macro_official.pce_event(read('bea_pce.html'), 'fixture')], 'ok')

    monkeypatch.setattr(macro_research, 'store', store)
    monkeypatch.setattr(macro_research, 'PROVIDERS', {
        'gate_info': macro_research.Provider('Gate', 'calendar', '', broken),
        'bea_pce': macro_research.Provider('BEA', 'original_release', '', succeeded, 'PCE'),
        'disabled': macro_research.Provider('Vendor', 'vendor_calendar', '', broken, enabled=lambda: False),
    })
    assert await macro_research.refresh_macro(day, day) == {
        'gate_info': 'unavailable', 'bea_pce': 'ok', 'disabled': 'disabled',
    }
    assert [record['source_key'] for record in records] == ['BEA-25-03']
