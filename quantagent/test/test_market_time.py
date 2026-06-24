from datetime import datetime, timezone

from quantagent.api.routers.market import _band_overlaps, parse_dt, utc_iso


def test_market_overlay_band_overlap_normalizes_mixed_datetime_awareness():
    band_start = datetime(2026, 5, 24, 20, 26, 15)
    band_end = datetime(2026, 5, 25, 6, 1, 17)
    query_start = parse_dt("2026-05-24T20:00:00Z")
    query_end = parse_dt("2026-05-25T12:00:00Z")

    assert _band_overlaps(band_start, band_end, query_start, query_end) is True


def test_utc_iso_marks_offsetless_values_as_utc():
    assert utc_iso(datetime(2026, 5, 25, 11, 30)) == "2026-05-25T11:30:00Z"
    assert utc_iso(datetime(2026, 5, 25, 19, 30, tzinfo=timezone.utc)) == "2026-05-25T19:30:00Z"
