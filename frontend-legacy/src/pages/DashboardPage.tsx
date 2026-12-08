import { formatApiTime, parseApiTime } from '../services/chartTime';
import { useDisplayTimezone } from '../services/displayTimezone';
import React, { useEffect, useMemo, useState } from 'react';
import { Activity, Bot, Clock, DollarSign, LayoutDashboard, RefreshCw, Server, Shield, Zap } from 'lucide-react';
import { FeedbackBanner, PageHeader } from '../components/ui';
import { apiErrorMessage, apiGet } from '../services/apiClient';
import { cachedRequest, cacheTtl } from '../services/apiCache';
import { useI18n } from '../i18n';

type BotRow = {
  id: string;
  name: string;
  mode: string;
  status: string;
  allowed_symbols: string[];
  risk_config?: Record<string, any>;
  paper_account?: {
    initial_cash: number;
    current_cash: number;
    realized_pnl: number;
    total_fees: number;
  };
};

type PerformanceData = {
  summary: {
    total_trades: number;
    open_trades: number;
    realized_pnl_percent: number;
    estimated_total_pnl_percent: number;
  };
  trades: Array<{
    pnl_percent: number | null;
    estimated_pnl_percent: number | null;
    created_at: string | null;
    closed_at: string | null;
  }>;
};

type RuntimeStatus = {
  engine: string;
  openclaw_enabled: boolean;
  openclaw_command: string;
  openclaw_command_available_in_engine: boolean;
  gemini_key_present: boolean;
  recent_error_count: number;
  log_buffer_size: number;
};

type MarketStatus = {
  exchange: string;
  symbol: string;
  timeframe: string;
  latest_timestamp: string | null;
  latest_close: number;
  sample_count: number;
};

const formatMoney = (value?: number | null) => {
  if (value === null || value === undefined || Number.isNaN(value)) return '--';
  return `$${value.toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
};

const formatPercent = (value?: number | null) => {
  if (value === null || value === undefined || Number.isNaN(value)) return '--';
  return `${value >= 0 ? '+' : ''}${value.toFixed(2)}%`;
};

const isToday = (value: string | null, timezone: string) => {
  const time = value ? parseApiTime(value) : NaN;
  if (!Number.isFinite(time)) return false;
  const format = new Intl.DateTimeFormat('en-CA', { timeZone: timezone });
  return format.format(time) === format.format(Date.now());
};

const minutesSince = (value?: string | null) => {
  if (!value) return null;
  return Math.max(0, Math.round((Date.now() - parseApiTime(value)) / 60000));
};

const DashboardPage = () => {
  const { t } = useI18n();
  const { timezone } = useDisplayTimezone();
  const [bots, setBots] = useState<BotRow[]>([]);
  const [performances, setPerformances] = useState<Record<string, PerformanceData>>({});
  const [runtime, setRuntime] = useState<RuntimeStatus | null>(null);
  const [marketRows, setMarketRows] = useState<MarketStatus[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadDashboard = async (options: { forceRefresh?: boolean } = {}) => {
    setLoading(bots.length === 0);
    setError(null);
    try {
      const [botsRes, runtimeRes, marketRes] = await Promise.all([
        cachedRequest<BotRow[]>('bots:list', () => apiGet('/api/bots/'), { ttlMs: cacheTtl.dashboard, forceRefresh: options.forceRefresh }),
        cachedRequest<RuntimeStatus>('sys:runtime', () => apiGet('/api/sys/runtime'), { ttlMs: cacheTtl.dashboard, forceRefresh: options.forceRefresh }),
        cachedRequest<MarketStatus[]>('sys:market-data', () => apiGet('/api/sys/market-data'), { ttlMs: cacheTtl.dashboard, forceRefresh: options.forceRefresh }),
      ]);
      const nextBots = botsRes || [];
      const perfPairs = await Promise.all(
        nextBots.map(async (bot: BotRow) => {
          const res = await cachedRequest<PerformanceData>(
            `bots:${bot.id}:performance`,
            () => apiGet(`/api/bots/${bot.id}/performance`),
            { ttlMs: cacheTtl.live, forceRefresh: options.forceRefresh },
          ).catch(() => null);
          return [bot.id, res || null] as const;
        }),
      );
      setBots(nextBots);
      setPerformances(Object.fromEntries(perfPairs.filter(([, data]) => data)));
      setRuntime(runtimeRes);
      setMarketRows(marketRes || []);
    } catch (err: any) {
      setError(apiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadDashboard();
    const timer = window.setInterval(loadDashboard, 10000);
    return () => window.clearInterval(timer);
  }, []);

  const overview = useMemo(() => {
    const totalInitial = bots.reduce((sum, bot) => sum + Number(bot.paper_account?.initial_cash || 0), 0);
    const totalCurrent = bots.reduce((sum, bot) => sum + Number(bot.paper_account?.current_cash || 0), 0);
    let todayPnlPct = 0;
    let todayTrades = 0;
    Object.values(performances).forEach(perf => {
      perf.trades.forEach(trade => {
        if (isToday(trade.closed_at || trade.created_at, timezone)) {
          todayPnlPct += Number(trade.pnl_percent ?? trade.estimated_pnl_percent ?? 0);
          todayTrades += 1;
        }
      });
    });
    return {
      totalInitial,
      totalCurrent,
      paperPnl: totalCurrent - totalInitial,
      runningBots: bots.filter(bot => bot.status === 'RUNNING').length,
      todayPnlPct,
      todayTrades,
      openTrades: Object.values(performances).reduce((sum, item) => sum + item.summary.open_trades, 0),
    };
  }, [bots, performances, timezone]);

  const freshestMarket = useMemo(() => {
    return [...marketRows].sort((a, b) => (parseApiTime(b.latest_timestamp ?? '') || 0) - (parseApiTime(a.latest_timestamp ?? '') || 0))[0];
  }, [marketRows]);

  const staleMinutes = minutesSince(freshestMarket?.latest_timestamp);
  const marketFresh = staleMinutes !== null && staleMinutes < 10;

  return (
    <div className="qa-page">
      <PageHeader
        icon={<LayoutDashboard size={24} />}
        title={t('dashboard.title')}
        subtitle={t('dashboard.subtitle')}
        actions={<button className="neu-btn" onClick={() => loadDashboard({ forceRefresh: true })} disabled={loading}><RefreshCw size={16} /> {t('common.refresh')}</button>}
      />

      {error && <FeedbackBanner tone="danger">{t('common.loadFailed', { error })}</FeedbackBanner>}

      <div className="qa-dashboard-grid">
        <StatusCard
          title="Engine"
          value={runtime?.engine === 'online' ? 'ONLINE' : 'UNKNOWN'}
          sub={t('dashboard.engineRecent', { errors: runtime?.recent_error_count ?? 0, logs: runtime?.log_buffer_size ?? 0 })}
          icon={<Server size={22} />}
          tone={runtime?.recent_error_count ? 'warn' : 'ok'}
        />
        <StatusCard
          title="OpenClaw"
          value={runtime?.openclaw_enabled ? 'ENABLED' : 'DISABLED'}
          sub={t('dashboard.openclawSub', { command: runtime?.openclaw_command || 'openclaw', status: runtime?.gemini_key_present ? t('dashboard.keyReady') : t('dashboard.keyMissing') })}
          icon={<Zap size={22} />}
          tone={runtime?.openclaw_enabled ? 'ok' : 'warn'}
        />
        <StatusCard
          title={t('dashboard.todayPnl')}
          value={formatPercent(overview.todayPnlPct)}
          sub={t('dashboard.tradesToday', { count: overview.todayTrades })}
          icon={<DollarSign size={22} />}
          tone={overview.todayPnlPct >= 0 ? 'ok' : 'bad'}
        />
        <StatusCard
          title={t('dashboard.botStatus')}
          value={`${overview.runningBots} / ${bots.length}`}
          sub={t('dashboard.openTrades', { count: overview.openTrades })}
          icon={<Bot size={22} />}
          tone={overview.runningBots ? 'ok' : 'warn'}
        />
      </div>

      <div className="qa-dashboard-main">
        <section className="neu-card qa-panel">
          <div className="qa-section-head">
            <h3>{t('dashboard.systemOverview')}</h3>
            <Shield size={20} />
          </div>
          <div className="qa-kv-list">
            <div><span>{t('dashboard.paperEquity')}</span><strong>{formatMoney(overview.totalCurrent)}</strong></div>
            <div><span>{t('dashboard.paperPnl')}</span><strong className={overview.paperPnl >= 0 ? 'qa-profit' : 'qa-loss'}>{formatMoney(overview.paperPnl)}</strong></div>
            <div><span>{t('dashboard.openclawCommand')}</span><strong>{runtime?.openclaw_command || '--'}</strong></div>
            <div><span>{t('dashboard.commandVisible')}</span><strong>{runtime?.openclaw_command_available_in_engine ? t('common.yes') : t('common.no')}</strong></div>
            <div><span>{t('dashboard.strategyStatus')}</span><strong>{runtime?.openclaw_enabled && runtime.gemini_key_present ? t('dashboard.keyReady') : 'blocked'}</strong></div>
          </div>
        </section>

        <section className="neu-card qa-panel">
          <div className="qa-section-head">
            <h3>{t('dashboard.marketFreshness')}</h3>
            <Clock size={20} />
          </div>
          <div className="qa-kv-list">
            <div><span>{t('dashboard.latestSource')}</span><strong>{freshestMarket?.exchange || '--'}</strong></div>
            <div><span>{t('dashboard.symbolTimeframe')}</span><strong>{freshestMarket ? `${freshestMarket.symbol} · ${freshestMarket.timeframe}` : '--'}</strong></div>
            <div><span>{t('dashboard.latestCandle')}</span><strong>{freshestMarket?.latest_timestamp ? formatApiTime(freshestMarket.latest_timestamp, timezone) : '--'}</strong></div>
            <div><span>{t('dashboard.latency')}</span><strong className={marketFresh ? 'qa-profit' : 'qa-loss'}>{staleMinutes === null ? '--' : `${staleMinutes} min`}</strong></div>
            <div><span>{t('dashboard.closePrice')}</span><strong>{freshestMarket?.latest_close ?? '--'}</strong></div>
          </div>
        </section>
      </div>

      <section className="neu-card qa-panel">
        <div className="qa-section-head">
          <h3>{t('dashboard.runningBots')}</h3>
          <Activity size={20} />
        </div>
        <div className="qa-dashboard-bot-list">
          {bots.length === 0 ? (
            <div className="neu-card-inset qa-empty">{t('dashboard.noBots')}</div>
          ) : bots.map(bot => (
            <div key={bot.id} className="neu-card-inset qa-dashboard-bot">
              <div>
                <strong>{bot.name}</strong>
                <div className="qa-muted">{bot.mode} · {(bot.allowed_symbols || []).join(', ') || '--'}</div>
              </div>
              <span className={`qa-status-pill ${bot.status === 'RUNNING' ? 'qa-status-pill--running' : ''}`}>{bot.status}</span>
              <div>
                <strong>{Number(bot.risk_config?.default_leverage || 1)}x</strong>
                <div className="qa-muted">{t('dashboard.defaultLeverage')}</div>
              </div>
              <div>
                <strong>{formatPercent(performances[bot.id]?.summary.estimated_total_pnl_percent || 0)}</strong>
                <div className="qa-muted">{t('dashboard.estimatedPnl')}</div>
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
};

const StatusCard = ({ title, value, icon, sub, tone }: any) => (
  <div className={`neu-card qa-status-card qa-status-card--${tone || 'neutral'}`}>
    <div>
      <span>{title}</span>
      <strong>{value}</strong>
      <small>{sub}</small>
    </div>
    {icon}
  </div>
);

export default DashboardPage;
