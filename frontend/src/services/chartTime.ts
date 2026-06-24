import { Time, UTCTimestamp } from 'lightweight-charts';

const DEFAULT_TIMEZONE = 'Asia/Shanghai';

function normalizeApiTimestamp(value: string): string {
  const trimmed = String(value || '').trim();
  if (!trimmed) return trimmed;
  if (/([zZ]|[+-]\d{2}:\d{2})$/.test(trimmed)) return trimmed;
  return `${trimmed}Z`;
}

export function apiTimeToUtcSeconds(value: string): number {
  const milliseconds = Date.parse(normalizeApiTimestamp(value));
  if (!Number.isFinite(milliseconds)) return 0;
  return Math.floor(milliseconds / 1000);
}

function timezoneOffsetSeconds(timestampSeconds: number, timezone: string): number {
  const date = new Date(timestampSeconds * 1000);
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: timezone || DEFAULT_TIMEZONE,
    hour12: false,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).formatToParts(date);
  const byType = Object.fromEntries(parts.map(part => [part.type, part.value]));
  const wallClockAsUtc = Date.UTC(
    Number(byType.year),
    Number(byType.month) - 1,
    Number(byType.day),
    Number(byType.hour),
    Number(byType.minute),
    Number(byType.second),
  );
  return Math.round((wallClockAsUtc - date.getTime()) / 1000);
}

export function utcSecondsToChartTime(timestampSeconds: number, timezone = DEFAULT_TIMEZONE): UTCTimestamp {
  return Math.floor(timestampSeconds + timezoneOffsetSeconds(timestampSeconds, timezone)) as UTCTimestamp;
}

export function chartTimeFromApiTime(value: string, timezone = DEFAULT_TIMEZONE): Time {
  return utcSecondsToChartTime(apiTimeToUtcSeconds(value), timezone);
}

export function formatApiTime(value: string, timezone = DEFAULT_TIMEZONE): string {
  const timestampSeconds = apiTimeToUtcSeconds(value);
  if (!timestampSeconds) return value;
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: timezone || DEFAULT_TIMEZONE,
    hour12: false,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).format(new Date(timestampSeconds * 1000));
}

export function chartTimeLabel(time: Time, timezone = DEFAULT_TIMEZONE): string {
  const timestampSeconds = Number(time);
  if (!Number.isFinite(timestampSeconds)) return String(time);
  let utcSeconds = timestampSeconds - timezoneOffsetSeconds(timestampSeconds, timezone);
  for (let index = 0; index < 3; index += 1) {
    const nextUtcSeconds = timestampSeconds - timezoneOffsetSeconds(utcSeconds, timezone);
    if (Math.abs(nextUtcSeconds - utcSeconds) < 1) break;
    utcSeconds = nextUtcSeconds;
  }
  return formatApiTime(new Date(utcSeconds * 1000).toISOString(), timezone);
}
