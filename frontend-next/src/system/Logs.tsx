import { useCallback } from 'react';
import { useDisplayTime } from './display-time';
import LogsPage from '../napcat/pages/dashboard/logs';
import { getData } from '../api';
import { LogLevel, type LogEntry, type SubscribeToLogs } from '../napcat/utils/log';

type EngineLog = { time: string; level: string; module: string; msg: string; traceback?: string };

function toEntry(row: unknown, format: ReturnType<typeof useDisplayTime>): LogEntry | null {
  if (typeof row !== 'object' || row === null) return null;
  const { time, level, module, msg, traceback } = row as Partial<EngineLog>;
  if (typeof time !== 'string' || typeof level !== 'string' || typeof module !== 'string' || typeof msg !== 'string') return null;
  const rawLevel = level.toUpperCase();
  const normalized: LogLevel = (() => {
    switch (rawLevel) {
      case 'WARN': return LogLevel.WARN;
      case 'EXCEPTION': return LogLevel.ERROR;
      case 'FATAL': return LogLevel.FATAL;
      default: return Object.values(LogLevel).find(item => item === rawLevel) ?? LogLevel.OTHER;
    }
  })();
  return {
    timestamp: format(time), source: module || '—', level: normalized,
    message: typeof traceback === 'string' && traceback ? `${msg}\n${traceback}` : msg,
  };
}

async function loadHistory(signal: AbortSignal, format: ReturnType<typeof useDisplayTime>) {
  const rows = await getData<unknown>('/api/sys/logs?limit=300', signal);
  if (!Array.isArray(rows)) throw new Error('服务器未返回预期的系统日志。');
  return rows.map(row => toEntry(row, format)).filter((entry): entry is LogEntry => entry !== null);
}

function subscribeLogs(format: ReturnType<typeof useDisplayTime>, ...[onBatch, onStatus]: Parameters<SubscribeToLogs>) {
  let cursor: string | null = null;
  let stopped = false;
  let timer: number | undefined;
  let active: AbortController | undefined;

  async function poll() {
    const request = new AbortController();
    active = request;
    const deadline = window.setTimeout(() => request.abort(), 8000);
    let delay = 1500;
    try {
      const query = cursor ? `?after=${encodeURIComponent(cursor)}` : '';
      const batch = await getData<{ entries: unknown[]; cursor: string | null; reset: boolean }>(
        `/api/sys/logs/live${query}`, request.signal,
      );
      if (stopped) return;
      if (!batch || !Array.isArray(batch.entries) || typeof batch.reset !== 'boolean' ||
          (batch.cursor !== null && typeof batch.cursor !== 'string')) {
        throw new Error('服务器未返回预期的实时日志。');
      }
      cursor = batch.cursor;
      if (batch.reset || batch.entries.length) {
        onBatch(batch.entries.map(row => toEntry(row, format)).filter((entry): entry is LogEntry => entry !== null), batch.reset);
      }
      onStatus('实时日志已连接');
    } catch {
      if (stopped) return;
      onStatus('实时日志暂未更新，正在自动重试…');
      delay = 3000;
    } finally {
      window.clearTimeout(deadline);
      active = undefined;
    }
    if (!stopped) timer = window.setTimeout(poll, delay);
  }

  onStatus('正在加载实时日志…');
  void poll();
  return () => {
    stopped = true;
    window.clearTimeout(timer);
    active?.abort();
  };
}

export default function SystemLogs() {
  const format = useDisplayTime();
  const history = useCallback((signal: AbortSignal) => loadHistory(signal, format), [format]);
  const subscribe: SubscribeToLogs = useCallback((onBatch, onStatus) => subscribeLogs(format, onBatch, onStatus), [format]);
  return <LogsPage loadHistory={history} subscribe={subscribe} filename="quantagent-engine.log" />;
}
