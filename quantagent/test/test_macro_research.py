from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
import os

import pytest
from tortoise import Tortoise

from quantagent.models import MacroObservation
from quantagent.services import macro_research as macro, macro_sources as sources
from quantagent.services.agent_group_tool_errors import ToolRejection
from quantagent.services.agent_group_workspace import WorkTools

UTC = timezone.utc
RELEASE = datetime(2024, 12, 11, 13, 30, tzinfo=UTC)
ARGS = {"mode": "as_of", "start_date": "2024-12-11", "end_date": "2024-12-11", "event_type": "CPI"}
# Reduced public BLS release fixture; the QA observation times in the test are synthetic.
RELEASE_HTML = """<pre>Transmission of material in this release is embargoed until
8:30 a.m. (ET) Wednesday, December 11, 2024
USDL-24-2516
CONSUMER PRICE INDEX – NOVEMBER 2024
The Consumer Price Index for All Urban Consumers (CPI-U) increased 0.3 percent on a seasonally
adjusted basis in November, after rising 0.2 percent in each of the previous 4 months, the U.S. Bureau of
Labor Statistics reported today. Over the last 12 months, the all items index increased 2.7 percent before
seasonal adjustment.</pre>"""


@pytest.fixture
async def db():
    await Tortoise.init(db_url="sqlite://:memory:", modules={"models": ["quantagent.models"]})
    await Tortoise.generate_schemas()
    yield
    await Tortoise.close_connections()


def calendar_item(**extra):
    return sources.gate_event({"event_id": "gate-fixture", "event_name": "CPI Report (November 2024 data)",
                               "event_type": "CPI", "event_date": "2024-12-11T00:00:00.000+0000",
                               "event_time": "08:30 ET", "status": "upcoming", **extra})


def release_item(html=RELEASE_HTML):
    return sources.bls_event(html, "https://www.bls.gov/news.release/archives/cpi_12112024.htm")


def test_upstream_time_hints_and_release_units():
    assert calendar_item()["scheduled_at"] == "2024-12-11T13:30:00+00:00"
    assert calendar_item(event_date="2024-07-11T00:00:00.000+0000")["scheduled_at"] == "2024-07-11T12:30:00+00:00"
    assert calendar_item(event_end_date="2024-12-12T00:00:00.000+0000")["scheduled_at"] is None
    assert calendar_item(event_date="2024-11-03T00:00:00.000+0000", event_time="01:30 ET")["scheduled_at"] is None
    assert calendar_item(status="completed")["values"] is None
    release = release_item()
    assert release["release_not_before_at"] == RELEASE.isoformat() and release["actual_release_at"] is None
    assert release["values"]["actual"] == {"cpi_u_mom_sa_pct": 0.3, "cpi_u_yoy_nsa_pct": 2.7}
    assert release["values"]["forecast"] is None
    assert release_item(RELEASE_HTML.replace("increased 0.3", "decreased 0.3"))["values"]["actual"]["cpi_u_mom_sa_pct"] == -0.3
    assert sources.bls_event(RELEASE_HTML, "fixture", "2024-10") is None
    assert release_item(RELEASE_HTML.replace("seasonally", "not"))["values"]["actual"]["cpi_u_mom_sa_pct"] is None
    assert release_item(RELEASE_HTML.replace("USDL-24-2516", "")) is None


async def test_point_in_time_observations_revisions_and_frozen_reads(db, monkeypatch):
    async def no_live(*args):
        pytest.fail("point-in-time queries must never fetch data")

    monkeypatch.setattr(macro, "gate_calendar", no_live)
    monkeypatch.setattr(macro, "bls_calendar", no_live)
    original = release_item()
    corrected = release_item(RELEASE_HTML.replace("increased 0.3", "increased 0.4"))
    await macro.store([calendar_item()], RELEASE - timedelta(hours=1))
    await macro.store([original], RELEASE - timedelta(microseconds=1))
    assert await MacroObservation.filter(source="bls_cpi").count() == 0
    await macro.store([calendar_item(status="completed")], RELEASE + timedelta(minutes=1))
    await macro.store([original], RELEASE + timedelta(minutes=2, microseconds=500))
    await macro.store([corrected], RELEASE + timedelta(days=1))
    await macro.store([corrected], RELEASE + timedelta(days=2))
    assert await MacroObservation.filter(source="bls_cpi").count() == 2
    for cutoff, status in [(RELEASE - timedelta(minutes=1), "upcoming"), (RELEASE + timedelta(minutes=1), "completed"),
                           (RELEASE + timedelta(minutes=2), "completed")]:
        snap = await macro.query_macro(ARGS, cutoff)
        event, = snap["events"]
        assert event["scheduled_at"] == RELEASE.isoformat() and event["status"] == status and event["values"] is None
        assert len(event["sources"]) == 1
    tool = WorkTools(SimpleNamespace(context={"kind": "study", "replay": True}, as_of=RELEASE + timedelta(days=4)), "researcher", None)
    frozen = await tool.call("qa_macro", {"operation": "query", **ARGS, "cutoff_at": (RELEASE + timedelta(minutes=3)).isoformat()})
    later = await tool.call("qa_macro", {"operation": "query", **ARGS})
    assert frozen["key"] != later["key"]
    first, = frozen["events"]
    last, = later["events"]
    assert len(first["sources"]) == 2
    assert first["values"]["actual"]["cpi_u_mom_sa_pct"] == 0.3
    assert last["values"]["actual"]["cpi_u_mom_sa_pct"] == 0.4
    official = next(entry["versions"] for entry in last["sources"] if entry["versions"][0]["source"] == "bls_cpi")
    assert [entry["values"]["actual"]["cpi_u_mom_sa_pct"] for entry in official] == [0.3, 0.4]
    assert await tool.call("qa_macro", {"operation": "read", "key": frozen["key"]}) == frozen
    with pytest.raises(ToolRejection, match="MACRO_REPLAY_ONLY"):
        await tool.call("qa_macro", {"operation": "query", **ARGS, "mode": "research"})
    with pytest.raises(ToolRejection, match="MACRO_CUTOFF_IN_FUTURE"):
        await tool.call("qa_macro", {"operation": "query", **ARGS, "cutoff_at": (RELEASE + timedelta(days=5)).isoformat()})


async def test_rescheduled_events_conflicts_and_partial_feed(db, monkeypatch):
    await macro.store([calendar_item()], RELEASE - timedelta(days=3))
    await macro.store([calendar_item(event_date="2024-12-12T00:00:00.000+0000")], RELEASE - timedelta(days=2))
    assert (await macro.query_macro(ARGS, RELEASE - timedelta(days=1)))["status"] == "no_observations"
    clock_conflict = calendar_item(event_id="other", event_time="09:00 ET")
    await macro.store([clock_conflict, release_item()], RELEASE + timedelta(days=1))
    mixed = await macro.query_macro({**ARGS, "end_date": "2024-12-12"}, RELEASE + timedelta(days=2))
    assert len(mixed["events"]) == 2
    event = mixed["events"][0]
    assert event["conflicts"] == ["report_period_has_other_release_dates_not_merged", "calendar_and_official_release_clock_disagree"]

    async def offline(*args):
        return sources.Batch([], "unavailable")

    monkeypatch.setattr(macro, "gate_calendar", offline)
    monkeypatch.setattr(macro, "bls_calendar", offline)
    latest = await macro.query_macro({**ARGS, "mode": "research"}, RELEASE)
    assert latest["status"] == "partial" and latest["events"]
    empty = await macro.query_macro({**ARGS, "mode": "research", "start_date": "2024-01-01", "end_date": "2024-01-01"}, RELEASE)
    assert empty["status"] == "unavailable" and "key" not in empty


@pytest.mark.integration
async def test_live_gate_and_bls_archive_merge(db):
    if os.getenv("QUANTAGENT_TEST_PUBLIC_MACRO") != "1":
        pytest.skip("Set QUANTAGENT_TEST_PUBLIC_MACRO=1 to probe public upstream sources.")
    args = {"mode": "research", "start_date": "2026-11-10", "end_date": "2026-11-10", "event_type": "CPI"}
    result = await macro.query_macro(args, sources.moment())
    cpi, = result["events"]
    assert cpi["report_period"] == "2026-10" and cpi["scheduled_at"] == "2026-11-10T13:30:00+00:00"
    assert cpi["values"]["actual"]["cpi_u_mom_sa_pct"] == 0.4
    assert {entry["versions"][-1]["source"] for entry in cpi["sources"]} == {"gate_info", "bls_cpi"}
    assert {date.fromisoformat(entry["versions"][-1]["observed_at"][:10]) for entry in cpi["sources"]} == {sources.moment().date()}
