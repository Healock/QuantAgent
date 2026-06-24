from __future__ import annotations

import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_DISPLAY_TIMEZONE = "Asia/Shanghai"


def get_display_timezone() -> str:
    value = str(os.environ.get("QUANTAGENT_DISPLAY_TIMEZONE") or DEFAULT_DISPLAY_TIMEZONE).strip()
    try:
        ZoneInfo(value)
    except ZoneInfoNotFoundError:
        return DEFAULT_DISPLAY_TIMEZONE
    return value


def format_display_time(value: str | datetime | None, display_timezone: str | None = None) -> str | None:
    if value is None:
        return None
    parsed = _parse_datetime(value)
    if parsed is None:
        return None
    timezone_name = display_timezone or get_display_timezone()
    try:
        target_zone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        timezone_name = DEFAULT_DISPLAY_TIMEZONE
        target_zone = ZoneInfo(timezone_name)
    local = parsed.astimezone(target_zone)
    return local.strftime("%Y-%m-%d %H:%M:%S") + f" {timezone_name}"


def normalize_user_time_to_utc(value: str | datetime, display_timezone: str | None = None) -> dict[str, str | None]:
    timezone_name = display_timezone or get_display_timezone()
    try:
        target_zone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        timezone_name = DEFAULT_DISPLAY_TIMEZONE
        target_zone = ZoneInfo(timezone_name)
    parsed = _parse_datetime(value, default_zone=target_zone)
    if parsed is None:
        return {"input": str(value), "timezone": timezone_name, "utc": None}
    return {
        "input": str(value),
        "timezone": timezone_name,
        "utc": parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def _parse_datetime(value: str | datetime, default_zone: ZoneInfo | None = None) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=default_zone or timezone.utc)
    return parsed
