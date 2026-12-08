from __future__ import annotations

import asyncio
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Awaitable, Callable, Literal

from pydantic import AwareDatetime, Field, field_validator

from quantagent.models.macro_observation import MacroObservation
from quantagent.services.agent_group_contract import Contract, digest, utc
from quantagent.services.agent_group_tool_errors import ToolRejection
from quantagent.services.macro_official import employment_calendar, fomc_calendar, pce_calendar
from quantagent.services.macro_optional import okx_calendar, okx_credentials, te_calendar, te_key
from quantagent.services.macro_sources import NETWORK_ERRORS, Batch, bls_calendar, gate_calendar, moment


@dataclass(frozen=True)
class Provider:
    publisher: str
    kind: str
    coverage: str
    fetch: Callable[[date, date, list], Awaitable[Batch]]
    event_type: str | None = None
    releases_only: bool = False
    enabled: Callable[[], bool] = lambda: True


PROVIDERS = {
    "gate_info": Provider("Gate Info", "calendar", "Supported economic calendar entries",
                          lambda start, end, _: gate_calendar(start, end)),
    "bls_cpi": Provider("U.S. Bureau of Labor Statistics", "original_release",
                        "US headline CPI-U, including the FRASER archive",
                        lambda start, end, gate: bls_calendar(start, end, [row for row in gate if row["type"] == "CPI"]), "CPI", True),
    "bls_employment": Provider("U.S. Bureau of Labor Statistics", "original_release",
                               "US payrolls, unemployment and explicitly reported payroll revisions", employment_calendar, "EMPLOYMENT", True),
    "bea_pce": Provider("U.S. Bureau of Economic Analysis", "original_release",
                        "US headline and core PCE price indexes from monthly releases", pce_calendar, "PCE", True),
    "fed_fomc": Provider("Federal Reserve", "calendar_and_original_release",
                         "FOMC calendar page and linked policy statements", fomc_calendar, "FOMC"),
    "okx_calendar": Provider("OKX", "vendor_calendar", "US events within OKX calendar retention", okx_calendar,
                             enabled=lambda: all(okx_credentials())),
    "trading_economics": Provider("Trading Economics", "vendor_calendar", "US calendar events available to configured subscription",
                                  te_calendar, enabled=lambda: bool(te_key())),
}
# Static public metadata for the existing MCP sources operation.
SOURCES = {key: {"publisher": source.publisher, "kind": source.kind, "coverage": source.coverage}
           for key, source in PROVIDERS.items()}


def source_catalog():
    return {key: {**metadata, "enabled": PROVIDERS[key].enabled(), "event_type": PROVIDERS[key].event_type}
            for key, metadata in SOURCES.items()}


_refresh = asyncio.Lock()


async def refresh_macro(start, end, event_type=None):
    async def fetch(provider, gate):
        if not provider.enabled():
            return Batch([], "disabled")
        if ((event_type and provider.event_type and event_type != provider.event_type)
                or (provider.releases_only and start > moment().date())):
            return Batch([], "not_applicable")
        try:
            async with asyncio.timeout(15):
                batch = await provider.fetch(start, end, gate)
        except NETWORK_ERRORS:
            return Batch([], "unavailable")
        await store(batch.items, moment())
        return batch

    async with _refresh:
        async def load(key, provider):
            inputs = (await gate).items if key == "bls_cpi" and event_type in (None, "CPI") else []
            return await fetch(provider, inputs)

        async with asyncio.TaskGroup() as tasks:
            gate = tasks.create_task(fetch(PROVIDERS["gate_info"], []))
            batches = {key: gate if key == "gate_info" else tasks.create_task(load(key, provider))
                       for key, provider in PROVIDERS.items()}
        return {key: task.result().status for key, task in batches.items()}


MAX_EVENTS = 20
MAX_IDENTITIES = 150
MAX_VERSIONS = 3
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_ingest = asyncio.Lock()


class MacroQuery(Contract):
    start_date: date
    end_date: date
    mode: Literal["research", "as_of"]
    cutoff_at: AwareDatetime | None = None
    event_type: str | None = Field(default=None, pattern=r"^[A-Z0-9 _-]{1,40}$")
    region: Literal["US"] | None = None

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def calendar_date(cls, value):
        if not isinstance(value, str) or len(value) != 10 or date.fromisoformat(value).isoformat() != value:
            raise ValueError("Use YYYY-MM-DD")
        return value

    @field_validator("cutoff_at", mode="before")
    @classmethod
    def timestamp(cls, value):
        if value is not None and (not isinstance(value, str) or len(value) > 40 or "T" not in value):
            raise ValueError("Use a timezone-aware ISO 8601 timestamp")
        return value


class MacroRead(Contract):
    key: str = Field(pattern=r"^macro:[0-9a-f]{64}$")


def clock_ms(value):
    return (value - EPOCH) // timedelta(milliseconds=1)


def observed_ms(value):
    # Keep a sub-millisecond observation from becoming visible to an earlier cutoff.
    return clock_ms(value + timedelta(microseconds=(-value.microsecond) % 1000))


def embargoed(item, at):
    release_at = item.get("release_not_before_at")
    return release_at is not None and datetime.fromisoformat(release_at) > at


async def store(items, observed_at):
    async with _ingest:
        for item in items:
            if embargoed(item, observed_at):
                continue  # Do not ingest a release before its own declared embargo time.
            key = {field: item[field] for field in ("source", "source_key")}
            last = await MacroObservation.filter(**key).order_by("-observed_ms", "-id").first()
            # Gate's catalog partition date can change without any change to the event itself.
            content = {**item, "raw": {name: value for name, value in item["raw"].items() if name != "part_date"}}
            revision = digest(content)
            if not last or (last.observed_ms <= observed_ms(observed_at) and last.revision != revision):
                await MacroObservation.create(**key, event_day=date.fromisoformat(item["event_day"]),
                                              observed_ms=observed_ms(observed_at), revision=revision, payload=item)


def snapshot(row):
    return {**row.payload, "observed_at": (EPOCH + timedelta(milliseconds=row.observed_ms)).isoformat(),
            "revision": row.revision}


async def archive(query, cutoff):
    eligible = MacroObservation.filter(observed_ms__lte=clock_ms(cutoff))
    identities = await (eligible.filter(event_day__gte=query.start_date, event_day__lte=query.end_date)
                        .distinct().order_by("source", "source_key").limit(MAX_IDENTITIES + 1)
                        .values_list("source", "source_key"))
    items = []
    for source, key in identities[:MAX_IDENTITIES]:
        # Resolve last visible version BEFORE checking its date. A reschedule must not revive a stale schedule.
        rows = await eligible.filter(source=source, source_key=key).order_by("-observed_ms", "-id").limit(MAX_VERSIONS + 1)
        latest = rows[0]
        item = latest.payload
        if (not query.start_date <= latest.event_day <= query.end_date or embargoed(item, cutoff)
                or (query.event_type and query.event_type != item["type"])
                or (query.region and query.region != item["region"])):
            continue
        versions = [snapshot(row) for row in reversed(rows[:MAX_VERSIONS]) if not embargoed(row.payload, cutoff)]
        items.append((versions, len(rows) > MAX_VERSIONS))
    return items, len(identities) > MAX_IDENTITIES


def merge(items):
    # Only the validated American CPI pattern and an exact local release-day match may cross providers.
    # Other events, including similarly named products/markets, retain their own source identity.
    grouped = defaultdict(list)
    for versions, truncated in items:
        item = versions[-1]
        identity = ("US", "CPI", item["report_period"], item["source_day"]) if (
            item["source"] in {"gate_info", "bls_cpi"} and item["region"] == "US"
            and item["type"] == "CPI" and item["report_period"]
        ) else (item["source"], item["source_key"])
        grouped[identity].append((versions, truncated))
    periods = defaultdict(set)
    for identity in grouped:
        if len(identity) == 4:
            periods[identity[:3]].add(identity[3])
    output = []
    for identity, entries in grouped.items():
        issues = []
        latest = [versions[-1] for versions, _ in entries]
        official = [item for item in latest if item["status"] == "release_document"]
        calendar = [item for item in latest if item["source"] == "gate_info"]
        if len(official) > 1 or len(calendar) > 1:
            issues.append("multiple_source_ids_for_identity")
        if len(periods.get(identity[:3], ())) > 1:
            issues.append("report_period_has_other_release_dates_not_merged")
        release = official[0] if len(official) == 1 else {}
        schedule = calendar[0] if len(calendar) == 1 else {}
        preferred = release or schedule or latest[0]
        if (release.get("release_not_before_at") and schedule.get("scheduled_at")
                and release["release_not_before_at"] != schedule["scheduled_at"]):
            issues.append("calendar_and_official_release_clock_disagree")
        output.append({"event_id": "macro_event:" + digest(identity), "event_day": preferred["event_day"],
                       "title": preferred["title"], "type": preferred["type"], "region": preferred["region"],
                       "report_period": preferred["report_period"],
                       "status": preferred.get("status") if len(latest) == 1 or release or schedule else None,
                       "scheduled_at": schedule.get("scheduled_at") or (preferred.get("scheduled_at") if len(latest) == 1 else None),
                       "actual_release_at": preferred.get("actual_release_at") if len(latest) == 1 or release else None,
                       "release_not_before_at": release.get("release_not_before_at"),
                       "values": release.get("values") if release else preferred.get("values") if len(latest) == 1 else None,
                       "conflicts": issues,
                       "sources": [{"versions": versions, "older_versions_omitted": truncated} for versions, truncated in entries]})
    return sorted(output, key=lambda event: (event["event_day"], event["event_id"]))


async def query_macro(args, task_at, *, archived_only=False):
    query = args if isinstance(args, MacroQuery) else MacroQuery.model_validate(args)
    today = moment().date()
    if (not date(1900, 1, 1) <= query.start_date <= query.end_date <= today + timedelta(days=366)
            or (query.end_date - query.start_date).days >= 31):
        raise ToolRejection("MACRO_INVALID_WINDOW", "Use an inclusive UTC calendar window of up to 31 days (1900 through one year ahead).")
    if query.mode == "as_of":
        cutoff = utc(query.cutoff_at) if query.cutoff_at else task_at
        if cutoff > min(task_at, moment()):
            raise ToolRejection("MACRO_CUTOFF_IN_FUTURE", "Use an observation cutoff no later than the task evidence time and the current time.")
        coverage = dict.fromkeys(SOURCES, "archive_only")
        note = "Only existing observations at or before cutoff are used. An empty archive is not proof that no event occurred."
    else:
        if archived_only or query.cutoff_at:
            raise ToolRejection("MACRO_REPLAY_ONLY", "Use mode=as_of for replay or a specific historical evidence cutoff; research mode fetches today's view.")
        coverage = await refresh_macro(query.start_date, query.end_date, query.event_type)
        cutoff = moment()
        note = "This is the present QA view, including retrospective discoveries. Do not use it as evidence of what was known at an earlier market timestamp."
    items, archive_limit = await archive(query, cutoff)
    events = merge(items)
    truncated = archive_limit or len(events) > MAX_EVENTS
    degraded = set(coverage.values()) & {"partial", "unavailable"}
    if truncated or (degraded and events) or "partial" in degraded:
        status = "partial"
    elif "unavailable" in degraded:
        status = "unavailable"
    else:
        status = "ok" if events else "no_observations"
    result = {"mode": query.mode, "cutoff_at": cutoff.isoformat(), "start_date": query.start_date.isoformat(),
              "end_date": query.end_date.isoformat(), "sources": coverage, "limitations": note, "truncated": truncated,
              "status": status,
              "events": events[:MAX_EVENTS]}
    if events:
        result["key"] = "macro:" + digest(result)
    return result
