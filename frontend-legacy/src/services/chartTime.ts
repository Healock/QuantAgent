import type { Time, UTCTimestamp } from 'lightweight-charts';

const DEFAULT_TIMEZONE = 'Asia/Shanghai';

function normalizeApiTimestamp(value: string): string {
  const trimmed = String(value || '').trim();
  if (!trimmed) return trimmed;
  const text = trimmed.replace(' ', 'T');
  return /([zZ]|[+-]\d{2}:?\d{2})$/.test(text) ? text : `${text}Z`;
}

export function parseApiTime(value: string): number {
  return Date.parse(normalizeApiTimestamp(value));
}

export function apiTimeToUtcSeconds(value: string): number {
  const milliseconds = parseApiTime(value);
  if (!Number.isFinite(milliseconds)) return 0;
  return Math.floor(milliseconds / 1000);
}

function timezoneOffsetSeconds(timestampSeconds: number, timezone: string): number {
  const date = new Date(timestampSeconds * 1000);
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: timezone || DEFAULT_TIMEZONE,
    hourCycle: 'h23',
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

export function chartTimeFromApiTime(value: string): UTCTimestamp {
  return apiTimeToUtcSeconds(value) as UTCTimestamp;
}

export function formatApiTime(value: string, timezone = DEFAULT_TIMEZONE): string {
  const timestamp = parseApiTime(value);
  if (!Number.isFinite(timestamp)) return value;
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: timezone || DEFAULT_TIMEZONE,
    hourCycle: 'h23',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).format(new Date(timestamp));
}

export function chartTimeLabel(time: Time, timezone = DEFAULT_TIMEZONE): string {
  return typeof time === 'number' ? formatApiTime(new Date(time * 1000).toISOString(), timezone) : String(time);
}

export function formatLogLine(line: string, timezone: string): string {
  return line.replace(/^(\d{4}-\d{2}-\d{2}T\S+(?:Z|[+-]\d{2}:\d{2}))(?= )/, time => formatApiTime(time, timezone));
}

export function localInputToUtc(value: string, timezone: string): string | null {
  if (!value) return null;
  const local = parseApiTime(value) / 1000;
  if (!Number.isFinite(local)) throw new Error(`${value} (${timezone}): invalid local time.`);
  const day = 86400;
  // Check both sides of a DST transition. A skipped or repeated wall time must not silently move the range.
  const offsets = new Set([-day, 0, day].map(delta => timezoneOffsetSeconds(local + delta, timezone)));
  const candidates = [...offsets].map(offset => local - offset)
    .filter(utc => utc + timezoneOffsetSeconds(utc, timezone) === local);
  if (candidates.length !== 1) throw new Error(`${value} (${timezone}): invalid or ambiguous local time.`);
  return new Date(candidates[0] * 1000).toISOString();
}
