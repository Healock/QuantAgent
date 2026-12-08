import { formatApiTime } from '../services/chartTime';
import { useDisplayTimezone } from '../services/displayTimezone';
import React, { useMemo } from 'react';
import { Activity, BarChart3, PieChart, RefreshCw, ShieldAlert, Target, TrendingUp } from 'lucide-react';
import { FeedbackBanner, PageHeader } from '../components/ui';
import { apiGet } from '../services/apiClient';
import { cacheTtl } from '../services/apiCache';
import { useCachedQuery } from '../services/useCachedQuery';
import { useI18n } from '../i18n';

type AnalysisSummary = {
  portfolio: {
    total_initial_cash: number;
    total_current_cash: number;
    total_pnl: number;
    total_pnl_percent: number;
    total_bots: number;
    total_trades: number;
    win_rate: number | null;
    max_drawdown: number;
  };
  bot_rankings: Array<{
    id: string;
    name: string;
    mode: string;
    status: string;
    color: string;
    pnl: number;
    pnl_percent: number;
    trade_count: number;
    win_rate: number | null;
    active_strategy: {
      name: string;
      status: string;
      latest_version: { version: string; timeframe: string; symbols: string[] } | null;
    } | null;
  }>;
  market_status: {
    exchange: string | null;
    latest_symbol: string | null;
    latest_timeframe: string | null;
    latest_time: string | null;
    latest_close: number | null;
    candle_count: number;
  };
};

const formatMoney = (value?: number | null) => {
  if (value === null || value === undefined || Number.isNaN(value)) return '--';
  return `${value >= 0 ? '' : '-'}$${Math.abs(value).toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
};

const formatPercent = (value?: number | null) => {
  if (value === null || value === undefined || Number.isNaN(value)) return '--';
  return `${value >= 0 ? '+' : ''}${value.toFixed(2)}%`;
};

const AnalysisPage = () => {
  const { t } = useI18n();
  const { timezone } = useDisplayTimezone();
  const { data: summary, loading, error, reload } = useCachedQuery<AnalysisSummary>(
    'analysis:summary',
    () => apiGet('/api/analysis/summary'),
    { ttlMs: cacheTtl.live },
  );

  const topBots = useMemo(() => {
    return [...(summary?.bot_rankings || [])].sort((a, b) => b.pnl - a.pnl);
  }, [summary]);

  return (
    <div className="qa-page">
      <PageHeader
        icon={<PieChart size={24} />}
        title={t('analysis.title')}
        subtitle={t('analysis.subtitle')}
        actions={<button className="neu-btn" onClick={() => reload(true)} disabled={loading}><RefreshCw size={16} /> {t('common.refresh')}</button>}
      />

      {error && <FeedbackBanner tone="danger">{t('common.loadFailed', { error })}</FeedbackBanner>}

      <div className="qa-analysis-grid">
        <div className="neu-card qa-metric-card">
          <div className="qa-metric-icon qa-good"><TrendingUp size={22} /></div>
          <span>{t('analysis.totalEquity')}</span>
          <strong>{formatMoney(summary?.portfolio.total_current_cash)}</strong>
          <small>{t('analysis.initialCash', { amount: formatMoney(summary?.portfolio.total_initial_cash) })}</small>
        </div>
        <div className="neu-card qa-metric-card">
          <div className="qa-metric-icon qa-neutral"><Target size={22} /></div>
          <span>{t('analysis.totalPnl')}</span>
          <strong className={(summary?.portfolio.total_pnl || 0) >= 0 ? 'qa-profit' : 'qa-loss'}>
            {formatMoney(summary?.portfolio.total_pnl)}
          </strong>
          <small>{formatPercent(summary?.portfolio.total_pnl_percent)}</small>
        </div>
        <div className="neu-card qa-metric-card">
          <div className="qa-metric-icon qa-info"><Activity size={22} /></div>
          <span>{t('analysis.winRateTrades')}</span>
          <strong>{summary?.portfolio.win_rate === null ? '--' : formatPercent(summary?.portfolio.win_rate)}</strong>
          <small>{t('analysis.tradeCount', { count: summary?.portfolio.total_trades || 0 })}</small>
        </div>
        <div className="neu-card qa-metric-card">
          <div className="qa-metric-icon qa-risk"><ShieldAlert size={22} /></div>
          <span>{t('analysis.maxDrawdown')}</span>
          <strong>{formatPercent(summary?.portfolio.max_drawdown)}</strong>
          <small>{t('analysis.drawdownHint')}</small>
        </div>
      </div>

      <div className="qa-two-column">
        <section className="neu-card qa-panel">
          <h3><BarChart3 size={18} /> {t('analysis.botRanking')}</h3>
          {loading ? (
            <div className="qa-empty">{t('analysis.loadingStats')}</div>
          ) : topBots.length === 0 ? (
            <div className="qa-empty">{t('analysis.noBotData')}</div>
          ) : (
            <div className="qa-table-wrap">
              <table className="qa-trade-table">
                <thead>
                  <tr>
                    <th>Bot</th>
                    <th>{t('common.status')}</th>
                    <th>{t('analysis.activeStrategy')}</th>
                    <th>{t('analysis.trades')}</th>
                    <th>{t('analysis.winRate')}</th>
                    <th>{t('analysis.profit')}</th>
                  </tr>
                </thead>
                <tbody>
                  {topBots.map(bot => (
                    <tr key={bot.id}>
                      <td>
                        <span className="qa-color-dot" style={{ background: bot.color }} />
                        {bot.name}
                      </td>
                      <td>{bot.mode} / {bot.status}</td>
                      <td>{bot.active_strategy?.name || t('analysis.inactive')}</td>
                      <td>{bot.trade_count}</td>
                      <td>{bot.win_rate === null ? '--' : formatPercent(bot.win_rate)}</td>
                      <td className={bot.pnl >= 0 ? 'qa-profit' : 'qa-loss'}>{formatMoney(bot.pnl)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="neu-card qa-panel">
          <h3><LineChartLabel /> {t('analysis.marketStatus')}</h3>
          <div className="qa-status-list">
            <div><span>{t('analysis.dataSource')}</span><strong>{summary?.market_status.exchange || t('common.unknown')}</strong></div>
            <div><span>{t('analysis.latestSymbol')}</span><strong>{summary?.market_status.latest_symbol || '--'}</strong></div>
            <div><span>{t('analysis.timeframe')}</span><strong>{summary?.market_status.latest_timeframe || '--'}</strong></div>
            <div><span>{t('analysis.latestKline')}</span><strong>{summary?.market_status.latest_time ? formatApiTime(summary.market_status.latest_time, timezone) : '--'}</strong></div>
            <div><span>{t('analysis.latestClose')}</span><strong>{summary?.market_status.latest_close ?? '--'}</strong></div>
            <div><span>{t('analysis.savedKlines')}</span><strong>{summary?.market_status.candle_count || 0}</strong></div>
          </div>
        </section>
      </div>
    </div>
  );
};

const LineChartLabel = () => <BarChart3 size={18} />;

export default AnalysisPage;
