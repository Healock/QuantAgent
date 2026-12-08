import { formatApiTime } from '../services/chartTime';
import { useDisplayTimezone } from '../services/displayTimezone';
import React, { useEffect, useRef, useState } from 'react';
import { RefreshCw, ScrollText, Trash2 } from 'lucide-react';
import { PageHeader } from '../components/ui';
import { apiGet } from '../services/apiClient';
import { cachedRequest, cacheTtl, setCachedData } from '../services/apiCache';
import { useI18n } from '../i18n';

type EngineLog = {
  time: string;
  level: string;
  module: string;
  msg: string;
  traceback?: string;
};

const levelClass = (level: string) => {
  if (['ERROR', 'EXCEPTION', 'CRITICAL'].includes(level)) return 'qa-log-level qa-log-level--error';
  if (level === 'SUCCESS') return 'qa-log-level qa-log-level--success';
  if (['WARN', 'WARNING'].includes(level)) return 'qa-log-level qa-log-level--warning';
  return 'qa-log-level';
};

const rowClass = (level: string) => {
  if (['ERROR', 'EXCEPTION', 'CRITICAL'].includes(level)) return 'qa-log-row qa-log-row--error';
  if (level === 'SUCCESS') return 'qa-log-row qa-log-row--success';
  if (['WARN', 'WARNING'].includes(level)) return 'qa-log-row qa-log-row--warning';
  return 'qa-log-row';
};

const logTime = (value: string) => {
  const [date = value, time = ''] = value.split(' ');
  return { date, time };
};

const LogsPage = () => {
  const { t } = useI18n();
  const { timezone } = useDisplayTimezone();
  const [logs, setLogs] = useState<EngineLog[]>([]);
  const [levelFilter, setLevelFilter] = useState('ALL');
  const [connected, setConnected] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  const fetchLogs = async (options: { forceRefresh?: boolean } = {}) => {
    const rows = await cachedRequest<EngineLog[]>(
      'sys:logs:300',
      () => apiGet('/api/sys/logs', { params: { limit: 300 } }),
      { ttlMs: cacheTtl.logs, forceRefresh: options.forceRefresh },
    );
    setLogs(rows || []);
  };

  useEffect(() => {
    fetchLogs().catch(err => console.error(t('logs.loadConsoleError'), err));

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/api/sys/ws/logs`;
    let socket: WebSocket | null = null;
    try {
      socket = new WebSocket(wsUrl);
    } catch (error) {
      console.error(t('logs.loadConsoleError'), error);
      setConnected(false);
      return undefined;
    }

    socket.onopen = () => setConnected(true);
    socket.onclose = () => setConnected(false);
    socket.onerror = () => setConnected(false);
    socket.onmessage = event => {
      const newLog = JSON.parse(event.data) as EngineLog;
      setLogs(prev => {
        const nextLogs = [...prev, newLog];
        const limited = nextLogs.length > 300 ? nextLogs.slice(nextLogs.length - 300) : nextLogs;
        setCachedData('sys:logs:300', limited, cacheTtl.logs);
        return limited;
      });
    };

    return () => socket?.close();
  }, []);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [logs]);

  const counts = logs.reduce(
    (acc, log) => {
      acc.total += 1;
      if (['ERROR', 'EXCEPTION', 'CRITICAL'].includes(log.level)) acc.errors += 1;
      if (['WARN', 'WARNING'].includes(log.level)) acc.warnings += 1;
      if (log.level === 'SUCCESS') acc.success += 1;
      acc.modules.add(log.module || '-');
      return acc;
    },
    { total: 0, errors: 0, warnings: 0, success: 0, modules: new Set<string>() },
  );
  const filteredLogs = logs.filter(log => levelFilter === 'ALL' || log.level === levelFilter);
  const levelOptions = Array.from(new Set(logs.map(log => log.level))).sort();

  return (
    <div className="qa-page qa-logs-page">
      <PageHeader
        icon={<ScrollText />}
        title={t('logs.title')}
        subtitle={t('logs.subtitle', { status: connected ? t('logs.connected') : t('logs.disconnected') })}
        actions={<>
          <button className="neu-btn qa-text-btn" onClick={() => fetchLogs({ forceRefresh: true })}>
            <RefreshCw size={16} /> {t('common.refresh')}
          </button>
          <button className="neu-btn qa-text-btn qa-danger" onClick={() => setLogs([])}>
            <Trash2 size={16} /> {t('logs.clearView')}
          </button>
        </>}
      />

      <section className="neu-card qa-logs-shell">
        <div className="qa-logs-summary">
          <div><span>{t('logs.total')}</span><strong>{counts.total}</strong></div>
          <div><span>{t('logs.errors')}</span><strong className="qa-danger">{counts.errors}</strong></div>
          <div><span>{t('logs.warnings')}</span><strong className="qa-warning">{counts.warnings}</strong></div>
          <div><span>{t('logs.modules')}</span><strong>{counts.modules.size}</strong></div>
          <label>
            <span>{t('logs.filterLevel')}</span>
            <select className="neu-input" value={levelFilter} onChange={event => setLevelFilter(event.target.value)}>
              <option value="ALL">{t('logs.allLevels')}</option>
              {levelOptions.map(level => <option key={level} value={level}>{level}</option>)}
            </select>
          </label>
        </div>

        <div className="qa-log-console" ref={scrollRef} aria-label={t('logs.title')}>
          <div className="qa-log-console__head">
            <span>{t('common.time')}</span>
            <span>{t('logs.level')}</span>
            <span>{t('logs.module')}</span>
            <span>{t('logs.content')}</span>
          </div>
          {filteredLogs.map((log, index) => {
            const time = logTime(formatApiTime(log.time, timezone));
            return (
              <article className={rowClass(log.level)} key={`${log.time}-${index}`}>
                <time className="qa-log-time">
                  <span>{time.date}</span>
                  <strong>{time.time}</strong>
                </time>
                <span className={levelClass(log.level)}>{log.level}</span>
                <span className="qa-log-module">{log.module || '-'}</span>
                <div className="qa-log-message">
                  <div>{log.msg}</div>
                  {log.traceback && <pre className="qa-traceback">{log.traceback}</pre>}
                </div>
              </article>
            );
          })}
          {filteredLogs.length === 0 && <div className="qa-empty">{t('logs.empty')}</div>}
        </div>
      </section>
    </div>
  );
};

export default LogsPage;
