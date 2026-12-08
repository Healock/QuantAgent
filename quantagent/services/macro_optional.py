from __future__ import annotations

import asyncio
import base64
import hmac
import json
import os
import re
from datetime import datetime, time, timedelta, timezone

import httpx

from quantagent.services.macro_official import client
from quantagent.services.macro_sources import Batch, ET, moment, stamp

OKX_PATH = '/api/v5/public/economic-calendar'
OKX_HOSTS = {'openapi.okx.com', 'www.okx.com', 'us.okx.com', 'eea.okx.com', 'tr.okx.com'}
TE_ORIGIN = 'https://api.tradingeconomics.com'
UTC = timezone.utc
OKX_LIMIT = 100
TE_LIMIT = 1000
_okx_lock = asyncio.Lock()
_okx_next = 0.0


def okx_credentials():
    return tuple(os.getenv(f'QUANTAGENT_MACRO_OKX_{name}', '').strip()
                 for name in ('KEY', 'SECRET', 'PASSPHRASE'))


def te_key():
    return os.getenv('QUANTAGENT_MACRO_TE_KEY', '').strip()


def utc_date(value):
    if not isinstance(value, str) or len(value) < 10 or len(value) > 40:
        return None
    try:
        if re.fullmatch(r'\d{13}', value):
            return datetime.fromtimestamp(int(value) / 1000, UTC)
        parsed = datetime.fromisoformat(value)
        return parsed.replace(tzinfo=parsed.tzinfo or UTC).astimezone(UTC)
    except (ValueError, OverflowError, OSError):
        return None


def event_type(category):
    name = category.upper().strip()
    if re.search(r'\bCPI\b|^INFLATION RATE\b', name):
        return 'CPI'
    if re.search(r'\bPCE\b', name):
        return 'PCE'
    if re.fullmatch(r'NON FARM PAYROLLS|NONFARM PAYROLLS|UNEMPLOYMENT RATE|EMPLOYMENT CHANGE', name):
        return 'EMPLOYMENT'
    return re.sub(r'[^A-Z0-9 _-]+', ' ', name)[:40].strip() or 'OTHER'


def vendor_event(raw, source, url, seen_at):
    if not isinstance(raw, dict):
        return None
    okx = source == 'okx_calendar'
    names = ('calendarId', 'event', 'category', 'region', 'date', 'dateSpan', 'refDate', 'uTime',
             'actual', 'previous', 'prevInitial', 'forecast', 'unit') if okx else (
        'CalendarId', 'Event', 'Category', 'Country', 'Date', 'DateSpan', 'ReferenceDate', 'LastUpdate',
        'Actual', 'Previous', 'Revised', 'Forecast', 'Unit')
    fields = {name: value.strip()[:240] for name in names if isinstance(value := raw.get(name), str)}
    key, title, category, country, date_value, precision, reference, updated, actual, previous, prior_initial, forecast, _ = (
        fields.get(name) or None for name in names)
    instant = utc_date(date_value)
    if not (key and re.fullmatch(r'\d{1,40}', key) and title and category and instant and country):
        return None
    local_day = instant.astimezone(ET).date() if precision == '0' else instant.date()
    reference = utc_date(reference)
    updated = utc_date(updated)
    # Date-only events cannot establish intraday visibility. A provider that sends
    # forward-dated actuals must be re-read before those values can become visible.
    release_is_future = (instant.date() >= seen_at.date() if precision != '0' else instant > seen_at)
    hide_actual = release_is_future or bool(updated and updated > seen_at)
    if hide_actual:
        actual = None
        fields.pop(names[8], None)
        if prior_initial:
            previous = prior_initial
            prior_initial = None
            fields[names[9]] = previous
            fields.pop(names[10], None)
    return {
        'source': source, 'source_key': key, 'url': url, 'title': title,
        'region': 'US' if country.lower().replace('_', ' ') == 'united states' else None,
        'type': event_type(category), 'report_period': reference.date().isoformat() if reference else None,
        'event_day': instant.date().isoformat(), 'source_day': local_day.isoformat(),
        'scheduled_at': stamp(instant) if precision == '0' else None,
        'actual_release_at': None, 'release_not_before_at': None, 'provider_updated_at': stamp(updated),
        'status': 'vendor_actual' if actual is not None else 'calendar',
        'values': {'actual': actual, 'forecast': forecast, 'previous': prior_initial or previous,
                   'revised': previous if prior_initial else None}, 'raw': fields,
    }


async def json_response(http, url, **kwargs):
    async with http.stream('GET', url, **kwargs) as response:
        response.raise_for_status()
        body = bytearray()
        async for chunk in response.aiter_bytes(32768):
            body.extend(chunk)
            if len(body) > 2_000_000:
                raise ValueError('Calendar response too large')
    return json.loads(body)


def vendor_batch(rows, source, url, start, end, limit, *, partial=False):
    if not isinstance(rows, list):
        return Batch([], 'unavailable')
    seen = moment()
    items = {}
    duplicates = set()
    for raw in rows[:limit]:
        item = vendor_event(raw, source, url, seen)
        if item is None:
            partial = True
            continue
        key = item['source_key']
        if key in items and item != items[key]:
            duplicates.add(key)
        items[key] = item
    selected = [item for key, item in items.items() if key not in duplicates
                and start.isoformat() <= item['event_day'] <= end.isoformat()]
    return Batch(selected, 'partial' if partial or duplicates or len(rows) >= limit else 'ok')


async def te_calendar(start, end, _gate):
    url = TE_ORIGIN + f'/calendar/country/united%20states/{start}/{end}'
    async with client() as http:
        rows = await json_response(http, url, params={'c': te_key(), 'f': 'json'})
    return vendor_batch(rows, 'trading_economics', url, start, end, TE_LIMIT)


def okx_headers(path, now, credentials):
    key, secret, passphrase = credentials
    timestamp = now.isoformat(timespec='milliseconds').replace('+00:00', 'Z')
    sign = hmac.digest(secret.encode(), f'{timestamp}GET{path}'.encode(), 'sha256')
    return {'OK-ACCESS-KEY': key, 'OK-ACCESS-SIGN': base64.b64encode(sign).decode(),
            'OK-ACCESS-PASSPHRASE': passphrase, 'OK-ACCESS-TIMESTAMP': timestamp}


async def okx_calendar(start, end, _gate):
    host = os.getenv('QUANTAGENT_MACRO_OKX_HOST', 'openapi.okx.com')
    if host not in OKX_HOSTS:
        return Batch([], 'unavailable')
    utc_start = datetime.combine(start, time.min, tzinfo=UTC)
    utc_end = datetime.combine(end + timedelta(days=1), time.min, tzinfo=UTC)
    # Both cursors are exclusive in the upstream contract.
    path = (f'{OKX_PATH}?region=united_states&before={int(utc_start.timestamp()) * 1000 - 1}'
            f'&after={int(utc_end.timestamp()) * 1000}&limit={OKX_LIMIT}')
    url = f'https://{host}'
    global _okx_next
    async with _okx_lock, client() as http:
        loop = asyncio.get_running_loop()
        await asyncio.sleep(max(0, _okx_next - loop.time()))
        now = moment()
        _okx_next = loop.time() + 5.1
        data = await json_response(http, url + path, headers=okx_headers(path, now, okx_credentials()))
    if not isinstance(data, dict) or data.get('code') != '0':
        return Batch([], 'unavailable')
    return vendor_batch(data.get('data'), 'okx_calendar', url + OKX_PATH, start, end, OKX_LIMIT,
                        partial=start < (now - timedelta(days=90)).date())
