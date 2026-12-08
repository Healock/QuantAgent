from __future__ import annotations

import asyncio
import calendar
import re
from datetime import date, timedelta, timezone
from html.parser import HTMLParser

import httpx

from quantagent.services.macro_sources import (
    BLS, BLS_ID, CHANGE, FRASER, MONTH, MONTHS, NETWORK_ERRORS, RELEASE_TIME, Batch,
    ReleaseText, change, moment, public_html, report_period, stamp, wall,
)

BEA = 'https://www.bea.gov'
BEA_ARCHIVE = BEA + '/news/archive?field_related_product_target_id=476&title=Personal+Income+and+Outlays'
BEA_ROW = re.compile(r'<tr\b[^>]*class="release-row"[^>]*>(.*?)</tr>', re.I | re.S)
BEA_LINK = re.compile(r'href="(/news/\d{4}/personal-income-and-outlays-[a-z0-9-]+)"', re.I)
BEA_DATE = re.compile(r'<time datetime="(\d{4}-\d{2}-\d{2})T', re.I)
FED = 'https://www.federalreserve.gov'
FED_CALENDAR = FED + '/monetarypolicy/fomccalendars.htm'
BLS_EMPLOYMENT = 'https://www.bls.gov/bls/news-release/empsit.htm'
EMPLOYMENT_INDEX = '/title/employment-situation-144'
EMPLOYMENT_TITLE = re.compile(rf'THE EMPLOYMENT SITUATION\s*[-–—]\s*({MONTH}) (\d{{4}})', re.I)
PCE_TITLE = re.compile(rf'Personal Income and Outlays, ({MONTH}) (\d{{4}})', re.I)
LOCAL_CLOCK = r'(\d{1,2}):(\d{2})\s+([ap])\.m\.\s+(EST|EDT|ET)'
BEA_CLOCK = re.compile(rf'EMBARGOED UNTIL RELEASE AT {LOCAL_CLOCK},\s+\w+,\s+({MONTH}) (\d{{1,2}}), (\d{{4}})', re.I)


class DocumentText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.ignored = False

    def handle_starttag(self, tag, attrs):
        if tag in {'script', 'style'}:
            self.ignored = True
        if tag in {'p', 'div', 'h1', 'h2', 'br'}:
            self.parts.append(' ')

    def handle_endtag(self, tag):
        if tag in {'script', 'style'}:
            self.ignored = False
        if tag in {'p', 'div', 'h1', 'h2'}:
            self.parts.append(' ')

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)


def text_of(html):
    parser = DocumentText()
    parser.feed(html)
    return ' '.join(''.join(parser.parts).split())


def release(source, key, url, title, kind, period, day, declared, actual,
            *, previous=None, revised=None, scheduled=None, raw=None):
    return {
        'source': source, 'source_key': key, 'url': url, 'title': title, 'region': 'US',
        'type': kind, 'report_period': period, 'source_day': day.isoformat(),
        'event_day': (declared.astimezone(timezone.utc).date() if declared else day).isoformat(),
        'scheduled_at': stamp(scheduled), 'actual_release_at': None,
        'release_not_before_at': stamp(declared), 'status': 'release_document',
        'values': {'actual': actual, 'forecast': None, 'previous': previous, 'revised': revised},
        'raw': raw or {},
    }


def employment_event(html, url):
    parser = ReleaseText()
    parser.feed(html)
    text = ' '.join(''.join(parser.text).split())
    clock, issue, title = (pattern.search(text[:1800]) for pattern in (RELEASE_TIME, BLS_ID, EMPLOYMENT_TITLE))
    if not (clock and issue and title and max(clock.start(), issue.start()) < title.start()):
        return None
    hour, minute, half, month, day, year = clock.groups()
    day = date(int(year), MONTHS[month.lower()], int(day))
    period = report_period(*title.groups())
    if not 1 <= int(hour) <= 12 or period >= day.isoformat()[:7]:
        return None
    declared = wall(day, int(hour) % 12 + (12 if half.lower() == 'p' else 0), int(minute))
    if not declared:
        return None
    intro = text[title.end():title.end() + 650]
    payroll = re.search(r'^\s*Total nonfarm payroll employment (rose|increased|edged up|fell|declined|decreased|edged down) by ([\d,]+)', intro, re.I)
    steady = re.search(r'^\s*Total nonfarm payroll employment (?:changed little|was essentially unchanged) \(([+−-][\d,]+)\)', intro, re.I)
    rate = re.search(r'\bunemployment rate [a-z ]{0,45}?(\d{1,2}\.\d) percent', intro, re.I)
    actual = {'nonfarm_payrolls_mom_sa_jobs': None, 'unemployment_rate_sa_pct': float(rate[1]) if rate else None}
    if payroll:
        actual['nonfarm_payrolls_mom_sa_jobs'] = int(payroll[2].replace(',', '')) * (
            1 if payroll[1].lower() in {'rose', 'increased', 'edged up'} else -1)
    elif steady:
        actual['nonfarm_payrolls_mom_sa_jobs'] = int(steady[1].replace(',', '').replace('−', '-'))
    # A prior-period correction belongs to the document announcing it, with its own reference period.
    before, after = {}, {}
    for prior in re.finditer(rf'(?:change in total nonfarm payroll employment|change) for ({MONTH}) '
                             r'was revised (?:up|down) by [\d,]+, from ([+−-]?[\d,]+) to ([+−-]?[\d,]+)', text, re.I):
        prior_month = MONTHS[prior[1].lower()]
        prior_year = int(period[:4]) - (prior_month >= int(period[5:]))
        prior_period = f'{prior_year:04}-{prior_month:02}'
        before[prior_period], after[prior_period] = (int(value.replace(',', '').replace('−', '-')) for value in prior.groups()[1:])
    key = f'USDL-{issue[1]}-{issue[2]}'
    return release('bls_employment', key, url, f'The Employment Situation – {title[1].title()} {title[2]}', 'EMPLOYMENT', period, day, declared, actual,
                   previous={'nonfarm_payrolls_mom_sa_jobs': before} if before else None,
                   revised={'nonfarm_payrolls_mom_sa_jobs': after} if after else None,
                   raw={'embargo': clock[0], 'release_id': key})


def documented_clock(day, hour, minute, half, zone):
    if not 1 <= int(hour) <= 12:
        return None
    declared = wall(day, int(hour) % 12 + (12 if half.lower() == 'p' else 0), int(minute))
    if declared and (zone.upper() == 'ET' or declared.tzname() == zone.upper()):
        return declared
    return None


def pce_event(html, url):
    text = text_of(html)
    clock = BEA_CLOCK.search(text)
    if not clock:
        return None
    title = PCE_TITLE.search(text, clock.end())
    if not title:
        return None
    period = report_period(*title.groups())
    hour, minute, half, zone, month, day, year = clock.groups()
    day = date(int(year), MONTHS[month.lower()], int(day))
    declared = documented_clock(day, hour, minute, half, zone)
    if not declared or period >= day.isoformat()[:7]:
        return None
    actual = {}
    for label, basis in [('mom', 'the preceding month'), ('yoy', 'the same month one year ago')]:
        section = re.search(rf'From {basis}, the PCE price index (?:for {title[1]} )?' + CHANGE
                            + r'\. Excluding food and energy, the PCE price index ' + CHANGE, text, re.I)
        actual[f'pce_price_{label}_pct'] = change(section[1]) if section else None
        actual[f'core_pce_price_{label}_pct'] = change(section[2]) if section else None
    issue = re.search(r'\bBEA (\d{2})\s*[-–—]\s*(\d{2,3})\b', text[clock.end():title.start()])
    key = f'BEA-{issue[1]}-{issue[2]}' if issue else f'pce-{period}'
    return release('bea_pce', key, url, title[0], 'PCE', period, day, declared, actual, raw={'embargo': clock[0]})


def fed_event(html, url, day):
    text = text_of(html)
    title = re.search(r'Federal Reserve issues FOMC statement', text, re.I)
    clock = re.search(r'For release at ' + LOCAL_CLOCK, text, re.I)
    named_day = f'{calendar.month_name[day.month]} {day.day}, {day.year}'
    if not (title and clock and named_day in text[max(0, clock.start() - 300):clock.start()]):
        return None
    declared = documented_clock(day, *clock.groups())
    if not declared:
        return None
    rate = r'(\d+(?:\.\d+|-\d+/\d+)?)'
    target = re.search(r'target range for the federal funds rate (?:at|to|of) ' + rate + ' to ' + rate + ' percent', text, re.I)

    def percent(value):
        if '-' not in value:
            return float(value)
        whole, fraction = value.split('-')
        numerator, denominator = map(int, fraction.split('/'))
        return int(whole) + numerator / denominator if denominator else None

    actual = dict(zip(('target_rate_lower_pct', 'target_rate_upper_pct'),
                      (percent(value) for value in target.groups()) if target else (None, None)))
    return release('fed_fomc', f'fomc-{day}', url, title[0], 'FOMC', None, day, declared, actual,
                   raw={'declared_release': clock[0]})


def client():
    return httpx.AsyncClient(timeout=httpx.Timeout(6, connect=3), follow_redirects=False, trust_env=False,
                             headers={'User-Agent': 'QuantAgent macro research (read-only)'})


async def document(http, url, parse):
    try:
        item = parse(await public_html(http, url), url)
        return item, item is not None
    except httpx.HTTPStatusError as exc:
        return None, exc.response.status_code == 404
    except NETWORK_ERRORS:
        return None, False


def release_batch(results, start, end, *, partial=False):
    # Prefer the archive permalink when a current alias describes the identical edition.
    items = {item['source_key']: item for item, _ in results
             if item and start <= date.fromisoformat(item['event_day']) <= end}
    for item in items.values():
        actual = item['values'] and item['values']['actual']
        if item['status'] == 'release_document' and (not actual or None in actual.values()):
            partial = True
    if results and not any(ok for _, ok in results) and not items:
        return Batch([], 'unavailable')
    return Batch(list(items.values()), 'partial' if partial or any(not ok for _, ok in results) else 'ok')


async def employment_calendar(start, end, _gate):
    async with client() as http:
        async def direct():
            index = await public_html(http, BLS_EMPLOYMENT)
            dates = re.findall(r'/news\.release/archives/empsit_(\d{8})\.(?:pdf|htm)', index, re.I)
            urls = []
            for token in dict.fromkeys(dates):
                release_day = date(int(token[4:]), int(token[:2]), int(token[2:4]))
                if start <= release_day <= end:
                    urls.append(BLS + f'archives/empsit_{token}.htm')
            return urls, bool(dates)

        async def mirror():
            periods = set()
            for day in (start, end):
                for lag in range(1, 5):
                    year, month = divmod(day.year * 12 + day.month - 1 - lag, 12)
                    periods.add((year, calendar.month_name[month + 1].lower()))
            base = FRASER + EMPLOYMENT_INDEX
            decades = sorted({year // 10 * 10 for year, _ in periods})
            pages = await asyncio.gather(*(public_html(http, f'{base}?browse={decade}s') for decade in decades))
            pattern = rf'({EMPLOYMENT_INDEX}/(?:the-employment-situation-)?({MONTH})-(\d{{4}})-\d+)(?=")'
            links = re.findall(pattern, ' '.join(pages), re.I)
            return list(dict.fromkeys(FRASER + path + '/fulltext' for path, month, year in links
                                      if (int(year), month.lower()) in periods)), bool(links)

        async def discover(fn):
            try:
                return await fn()
            except NETWORK_ERRORS:
                return [], False

        (direct_urls, direct_ok), (mirror_urls, mirror_ok) = await asyncio.gather(discover(direct), discover(mirror))
        urls = [*mirror_urls, BLS + 'empsit.nr0.htm', *direct_urls]
        loaded = await asyncio.gather(*(document(http, url, employment_event) for url in urls[:12]))
    matches = {item['source_key']: item for item, _ in loaded if item}
    if not matches:
        return Batch([], 'partial' if direct_ok or mirror_ok else 'unavailable')
    matched_days = {date.fromisoformat(item['event_day']).strftime('%m%d%Y') for item in matches.values()}
    missing = any(url.rsplit('_', 1)[-1][:8] not in matched_days for url in direct_urls)
    partial = (missing or len(urls) > 12 or not (direct_ok or mirror_ok)
               or (not direct_ok and (not mirror_urls or any(not ok for _, ok in loaded[:len(mirror_urls)]))))
    return release_batch([(item, True) for item in matches.values()], start, end, partial=partial)


async def pce_calendar(start, end, _gate):
    # BEA permalink titles name the reference month. Check preceding months in the
    # queried release year, including delayed releases, and verify the embargo date.
    candidates = set()
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        for lag in range(1, 4):
            year, month = divmod(day.year * 12 + day.month - 1 - lag, 12)
            slug = f'personal-income-and-outlays-{calendar.month_name[month + 1].lower()}-{year}'
            candidates.add(f'{BEA}/news/{day.year}/{slug}')
    async with client() as http:
        indexed = set()
        try:
            index = await public_html(http, BEA_ARCHIVE)
            for row in BEA_ROW.findall(index):
                link, published = BEA_LINK.search(row), BEA_DATE.search(row)
                if link and published and start.isoformat() <= published[1] <= end.isoformat():
                    indexed.add(BEA + link[1])
        except NETWORK_ERRORS:
            pass  # Historical permalink discovery still works when the catalog is unavailable.
        urls = sorted(candidates | indexed)
        results = await asyncio.gather(*(document(http, url, pce_event) for url in urls[:16]))
    missing = any((url in indexed or not ok) and item is None for url, (item, ok) in zip(urls, results))
    return release_batch(results, start, end, partial=missing or len(urls) > 16 or not any(item for item, _ in results))


FED_YEAR = re.compile(r'(20\d{2}) FOMC Meetings', re.I)
FED_MONTH = re.compile(r'fomc-meeting__month[^>]*>\s*<strong>([^<]+)</strong>', re.I)
FED_DAY = re.compile(r'fomc-meeting__date[^>]*>\s*(\d{1,2})(?:-(\d{1,2}))?\*?\s*</div>', re.I)
FED_STATEMENT = re.compile(r'href="(/newsevents/pressreleases/monetary(\d{8})a\.htm)"', re.I)


def fed_meetings(html):
    years = FED_YEAR.split(html)
    covered = set()
    entries = {}
    for year, section in zip(years[1::2], years[2::2]):
        rows = FED_MONTH.split(section)
        for month, row in zip(rows[1::2], rows[2::2]):
            linked = FED_STATEMENT.search(row)
            if linked:
                token = linked[2]
                day = date(int(token[:4]), int(token[4:6]), int(token[6:]))
                entries[day] = FED + linked[1]
            else:
                days = FED_DAY.search(row)
                month_number = MONTHS.get(month.strip().lower())
                if not (days and month_number):
                    continue
                end_day = int(days[2] or days[1])
                rollover = end_day < int(days[1])
                day = date(int(year) + (rollover and month_number == 12),
                           month_number % 12 + 1 if rollover else month_number, end_day)
                entries.setdefault(day, None)
            covered.add(int(year))
    return covered, entries


async def fomc_calendar(start, end, _gate):
    async with client() as http:
        covered, entries = fed_meetings(await public_html(http, FED_CALENDAR))
        if not covered:
            return Batch([], 'unavailable')
        selected = [(day, url) for day, url in entries.items() if start <= day <= end]
        statements = [(day, url) for day, url in selected if url]
        results = await asyncio.gather(*(document(http, url, lambda html, url, day=day: fed_event(html, url, day))
                                         for day, url in statements))
    partial = any(year not in covered for year in range(start.year, end.year + 1))
    releases = {day: item for (day, _), (item, _) in zip(statements, results) if item}
    for day, url in selected:
        if day in releases:
            continue
        item = release('fed_fomc', f'fomc-{day}', FED_CALENDAR, 'FOMC policy decision', 'FOMC', None,
                       day, None, None)
        item.update(title='FOMC meeting (final day)', status='scheduled', values=None)
        results.append((item, True))
        partial |= bool(url) or day < moment().date()
    return release_batch(results, start, end, partial=partial)
