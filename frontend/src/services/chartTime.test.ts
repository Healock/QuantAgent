import { describe, expect, it } from 'vitest';
import { apiTimeToUtcSeconds, chartTimeFromApiTime, chartTimeLabel, formatApiTime } from './chartTime';

describe('chart time conversion', () => {
  it('treats offset-less backend timestamps as UTC', () => {
    expect(apiTimeToUtcSeconds('2026-05-24T20:26:15.311358')).toBe(1779654375);
    expect(apiTimeToUtcSeconds('2026-05-24T20:26:15.311358Z')).toBe(1779654375);
  });

  it('shifts all chart timestamps into the configured display timezone', () => {
    const utc = apiTimeToUtcSeconds('2026-05-24T20:26:15.311358');
    const shanghai = chartTimeFromApiTime('2026-05-24T20:26:15.311358', 'Asia/Shanghai');
    expect(Number(shanghai) - utc).toBe(8 * 60 * 60);
  });

  it('formats tooltips in the configured display timezone', () => {
    expect(formatApiTime('2026-05-24T20:26:15.311358', 'Asia/Shanghai')).toContain('2026/05/25');
    expect(formatApiTime('2026-05-24T20:26:15.311358', 'Asia/Shanghai')).toContain('04:26:15');
  });

  it('round-trips chart axis labels for the configured timezone', () => {
    const chartTime = chartTimeFromApiTime('2026-05-24T20:26:15.311358', 'Asia/Shanghai');
    expect(chartTimeLabel(chartTime, 'Asia/Shanghai')).toContain('04:26:15');
  });
});
