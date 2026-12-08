import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { getData } from '../api';

export const displayPath = '/api/sys/config/display';
export const defaultTimezone = 'Asia/Shanghai';
export type DisplayConfig = { display_timezone: string; timezone_options: string[] };
const DisplayContext = createContext({
  config: undefined as DisplayConfig | undefined, error: '', retry: () => {}, accept: (_config: DisplayConfig) => {},
});

export function DisplayTimeProvider({ children }: { children: ReactNode }) {
  const [config, accept] = useState<DisplayConfig>();
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    getData<DisplayConfig>(displayPath, controller.signal).then(value => {
      if (!controller.signal.aborted) { accept(value); setError(''); }
    }).catch(() => { if (!controller.signal.aborted) setError('无法读取系统时区。'); });
    return () => controller.abort();
  }, [attempt]);
  return <DisplayContext.Provider value={{ config, error, accept, retry: () => { setError(''); setAttempt(n => n + 1); } }}>
    {children}
  </DisplayContext.Provider>;
}

export const useDisplayConfig = () => useContext(DisplayContext);

// Offset-less API timestamps are historical UTC values, not browser wall time.
const timestampPattern = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?$/i;

export function useDisplayTime() {
  const { config } = useDisplayConfig();
  const zone = config?.display_timezone ?? defaultTimezone;
  return useMemo(() => {
    let timeZone = zone;
    try { new Intl.DateTimeFormat('zh-CN', { timeZone }); } catch { timeZone = defaultTimezone; }
    const full = new Intl.DateTimeFormat('zh-CN', { timeZone, dateStyle: 'medium', timeStyle: 'medium', hourCycle: 'h23' });
    const clock = new Intl.DateTimeFormat('zh-CN', { timeZone, timeStyle: 'medium', hourCycle: 'h23' });
    return (value?: string | null, style: 'full' | 'clock' = 'full') => {
      if (!value) return '—';
      if (!timestampPattern.test(value)) return value;
      const text = value.replace(' ', 'T');
      const date = new Date(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(text) ? text : `${text}Z`);
      return Number.isNaN(date.getTime()) ? value : (style === 'clock' ? clock : full).format(date);
    };
  }, [zone]);
}
