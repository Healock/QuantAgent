from __future__ import annotations

import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from quantagent.services.config_files import ConfigFileReadError, read_quantagent_config

DEFAULT_DISPLAY_TIMEZONE = "Asia/Shanghai"


def valid_display_timezone(value: object) -> bool:
    if not isinstance(value, str) or not value or value.startswith(("posix/", "right/")) or value == "localtime":
        return False
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


def get_display_timezone(fallback: str = DEFAULT_DISPLAY_TIMEZONE) -> str:
    try:
        display = read_quantagent_config().get("display")
    except ConfigFileReadError:
        display = None
    saved = display.get("display_timezone") if isinstance(display, dict) else None
    if valid_display_timezone(saved):
        return saved
    value = (os.environ.get("QUANTAGENT_DISPLAY_TIMEZONE") or fallback).strip()
    return value if valid_display_timezone(value) else DEFAULT_DISPLAY_TIMEZONE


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
