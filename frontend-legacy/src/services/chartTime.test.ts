import { describe, expect, it } from 'vitest';
import { apiTimeToUtcSeconds, chartTimeFromApiTime, chartTimeLabel, formatApiTime, localInputToUtc } from './chartTime';

describe('chart time conversion', () => {
  it('treats offset-less backend timestamps as UTC and honors explicit offsets', () => {
    expect(apiTimeToUtcSeconds('2026-05-24T20:26:15.311358')).toBe(1779654375);
    expect(apiTimeToUtcSeconds('2026-05-24T20:26:15.311358Z')).toBe(1779654375);
    expect(apiTimeToUtcSeconds('2026-05-25T04:26:15+08:00')).toBe(1779654375);
  });

  it('keeps chart records in UTC and converts only their labels', () => {
    const utc = apiTimeToUtcSeconds('2026-05-24T20:26:15.311358');
    const chartTime = chartTimeFromApiTime('2026-05-24T20:26:15.311358');
    expect(chartTime).toBe(utc);
    expect(chartTimeLabel(chartTime, 'America/New_York')).toContain('16:26:15');
    expect(chartTimeLabel(chartTime, 'Asia/Shanghai')).toContain('04:26:15');
    expect(formatApiTime('2026-05-24T20:26:15.311358', 'Asia/Shanghai')).toContain('2026/05/25');
  });

  it('converts backtest input times to UTC and handles daylight saving changes', () => {
    expect(localInputToUtc('', 'Asia/Shanghai')).toBeNull();
    expect(localInputToUtc('2026-12-06T21:00', 'Asia/Shanghai')).toBe('2026-12-06T13:00:00.000Z');
    expect(localInputToUtc('2026-07-01T09:00', 'America/New_York')).toBe('2026-07-01T13:00:00.000Z');
    expect(localInputToUtc('2026-12-01T09:00', 'America/New_York')).toBe('2026-12-01T14:00:00.000Z');
    expect(() => localInputToUtc('2026-03-08T02:30', 'America/New_York')).toThrow(/invalid or ambiguous/);
    expect(() => localInputToUtc('2026-11-01T01:30', 'America/New_York')).toThrow(/invalid or ambiguous/);
  });
});
