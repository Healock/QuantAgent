import { formatApiTime, localInputToUtc, parseApiTime } from '../services/chartTime';
import { useDisplayTimezone } from '../services/displayTimezone';
import { useEffect, useMemo, useState } from 'react';
import { ArrowLeft, BarChart3, Play, RefreshCw } from 'lucide-react';
import { Link, useParams } from 'react-router-dom';
import { FeedbackBanner, Modal, PageHeader } from '../components/ui';
import { TradingChart, ChartMarker } from '../components/TradingChart';
import { apiClient, apiErrorMessage, apiGet } from '../services/apiClient';
import { loadMarketViewPreferences } from '../services/userPreferences';
import { useI18n } from '../i18n';

type StrategyVersion = {
  id?: string;
  version: string;
  purpose: string;
  timeframe: string;
  symbols: string[];
  validation_errors?: string[];
  validation_status?: string;
  backtest_status?: string;
  created_at?: string | null;
};

type StrategyItem = {
  id: string;
  name: string;
  status: string;
  current_version_id?: string | null;
  bot: { id: string; name: string; mode: string; status?: string } | null;
  latest_version: StrategyVersion | null;
  latest_backtest: BacktestSummary | null;
  versions?: StrategyVersion[];
};

type BacktestSummary = {
  id: string;
  strategy_version_id?: string | null;
  strategy_version?: StrategyVersion | null;
  status: string;
  reason: string | null;
  total_return: number;
  max_drawdown: number;
  trade_count: number;
  win_rate: number | null;
  risk_violations: number;
  metrics: Record<string, any>;
  dataset?: Record<string, any>;
  created_at?: string | null;
};

type BacktestChartData = {
  strategy: StrategyItem;
  symbol: string;
  timeframe: string;
  candles: Array<{ time: string; open: number; high: number; low: number; close: number; volume: number }>;
  signals: Array<ChartMarker & { price: number }>;
  metrics: Record<string, any>;
};

type MarketDataSource = {
  id: string;
  name: string;
  provider: 'mock' | 'ccxt';
  exchange?: string | null;
  mock_scenario?: string | null;
  is_default: boolean;
  enabled: boolean;
};

function formatPercent(value?: number | null) {
  if (value === null || value === undefined || Number.isNaN(value)) return '--';
  return `${value >= 0 ? '+' : ''}${value.toFixed(2)}%`;
}

function datasetLabel(run: BacktestSummary) {
  const dataset = run.dataset || run.metrics?.dataset || {};
  return dataset.data_source_name || dataset.exchange || dataset.mock_scenario || dataset.provider || 'dataset';
}

function normalizeKeyPart(value: any) {
  if (value === null || value === undefined || value === '') return '--';
  if (typeof value === 'number') return Number.isFinite(value) ? String(Number(value.toFixed(8))) : '--';
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value).trim().toUpperCase();
}

function backtestDedupeKey(run: BacktestSummary) {
  const dataset = run.dataset || run.metrics?.dataset || {};
  const metrics = run.metrics || {};
  const versionId = run.strategy_version_id || run.strategy_version?.id || '';
  const dataSource = dataset.data_source_id || dataset.data_source_name || dataset.exchange || dataset.mock_scenario || dataset.provider || '';
  const candleCount = dataset.actual_candles || dataset.candle_count || metrics.candles || metrics.candle_count || '';
  const netReturn = metrics.net_return ?? metrics.total_return ?? run.total_return;

  return [
    versionId,
    dataSource,
    dataset.symbol,
    dataset.timeframe,
    dataset.data_start || dataset.start_at || metrics.data_start,
    dataset.data_end || dataset.end_at || metrics.data_end,
    candleCount,
    run.status,
    netReturn,
    run.max_drawdown,
    run.trade_count,
    run.win_rate,
    run.risk_violations,
    metrics.execution_profile_hash,
  ].map(normalizeKeyPart).join('|');
}

function isNewerBacktest(candidate: BacktestSummary, current: BacktestSummary) {
  const candidateTime = candidate.created_at ? parseApiTime(candidate.created_at) : 0;
  const currentTime = current.created_at ? parseApiTime(current.created_at) : 0;
  return candidateTime > currentTime;
}

function dedupeBacktestRuns(items: BacktestSummary[]) {
  const byKey = new Map<string, BacktestSummary>();
  const order: string[] = [];

  items.forEach(run => {
    const key = backtestDedupeKey(run);
    const existing = byKey.get(key);
    if (!existing) {
      byKey.set(key, run);
      order.push(key);
      return;
    }
    if (isNewerBacktest(run, existing)) {
      byKey.set(key, run);
    }
  });

  return order.map(key => byKey.get(key)).filter(Boolean) as BacktestSummary[];
}

export default function StrategyBacktestsPage() {
  const { t } = useI18n();
  const { timezone } = useDisplayTimezone();
  const formatDate = (value?: string | null) => value ? formatApiTime(value, timezone) : '-';
  const { strategyId } = useParams();
  const viewPrefs = useMemo(() => loadMarketViewPreferences(), []);
  const [strategy, setStrategy] = useState<StrategyItem | null>(null);
  const [runs, setRuns] = useState<BacktestSummary[]>([]);
  const [dataSources, setDataSources] = useState<MarketDataSource[]>([]);
  const [versionId, setVersionId] = useState('');
const [dataSourceId, setDataSourceId] = useState(viewPrefs.dataSourceId || '');
  const [symbol, setSymbol] = useState(viewPrefs.symbol || 'ETH_USDT');
  const [batchTimeframes, setBatchTimeframes] = useState<string[]>(['5m', '15m', '1h', '4h', '1d']);
  const [startAt, setStartAt] = useState('');
  const [endAt, setEndAt] = useState('');
  const [minCandles, setMinCandles] = useState('5000');
  const [walkForward, setWalkForward] = useState(true);
  const [chart, setChart] = useState<BacktestChartData | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadPage = async (resetForm = false) => {
    if (!strategyId) return;
    setLoading(true);
    setError(null);
    try {
      const [strategyData, sources, backtests] = await Promise.all([
        apiGet<StrategyItem>(`/api/strategies/${strategyId}`),
        apiGet<MarketDataSource[]>('/api/data-sources'),
        apiGet<BacktestSummary[]>(`/api/strategies/${strategyId}/backtests`),
      ]);
      setStrategy(strategyData);
      setRuns(backtests || []);
      setDataSources(sources || []);
      const currentVersion = strategyData.current_version_id || strategyData.latest_version?.id || strategyData.versions?.[0]?.id || '';
      setVersionId(current => (resetForm ? currentVersion : current || currentVersion));
      const defaultSource = (sources || []).find(source => source.id === viewPrefs.dataSourceId) || (sources || []).find(source => source.is_default) || (sources || [])[0];
      setDataSourceId(current => current || defaultSource?.id || '');
      setSymbol(current => (resetForm ? (strategyData.latest_version?.symbols?.[0] || viewPrefs.symbol || 'ETH_USDT') : current || strategyData.latest_version?.symbols?.[0] || 'ETH_USDT'));
    } catch (err) {
      setError(apiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setStrategy(null);
    setRuns([]);
    setVersionId('');
    setChart(null);
    setNotice(null);
    loadPage(true);
  }, [strategyId]);

  const selectedVersion = strategy?.versions?.find(version => version.id === versionId) || strategy?.latest_version || null;
  const visibleRuns = useMemo(() => dedupeBacktestRuns(runs), [runs]);

  const buildBacktestPayload = (selectedTimeframe: string) => ({
    version_id: versionId || null,
    data_source_id: dataSourceId || null,
    symbol: symbol || null,
    timeframe: selectedTimeframe,
    start_at: localInputToUtc(startAt, timezone),
    end_at: localInputToUtc(endAt, timezone),
    limit: Number(minCandles || 5000),
    min_candles: Number(minCandles || 5000),
    walk_forward: walkForward,
  });

  const runBatchBacktests = async () => {
    if (!strategyId) return;
    const selected = batchTimeframes;
    if (!selected.length) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await Promise.all(selected.map(item => apiClient.post(`/api/strategies/${strategyId}/backtests`, buildBacktestPayload(item))));
      setNotice(t('backtests.batchCompleted', { count: selected.length }));
      setRuns(await apiGet<BacktestSummary[]>(`/api/strategies/${strategyId}/backtests`));
    } catch (err) {
      setError(apiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const toggleBatchTimeframe = (value: string, checked: boolean) => {
    setBatchTimeframes(current => {
      const next = new Set(current);
      if (checked) next.add(value);
      else next.delete(value);
      return ['1m', '5m', '15m', '1h', '4h', '1d'].filter(item => next.has(item));
    });
  };

  const openChart = async (run: BacktestSummary) => {
    if (!strategyId) return;
    setBusy(true);
    setError(null);
    try {
      setChart(await apiGet<BacktestChartData>(`/api/strategies/${strategyId}/backtests/${run.id}/chart`));
    } catch (err) {
      setError(apiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="qa-page">
      <PageHeader
        icon={<BarChart3 size={24} />}
        title={t('backtests.title')}
        subtitle={t('backtests.subtitle')}
        actions={(
          <>
            <Link className="neu-btn" to="/strategies"><ArrowLeft size={16} /> {t('backtests.backToStrategies')}</Link>
            <button className="neu-btn" onClick={loadPage} disabled={loading || busy}><RefreshCw size={16} /> {t('common.refresh')}</button>
          </>
        )}
      />
      {error && <FeedbackBanner tone="danger">{error}</FeedbackBanner>}
      {notice && <FeedbackBanner tone="success">{notice}</FeedbackBanner>}
      {loading ? <div className="neu-card qa-empty">{t('backtests.loading')}</div> : strategy ? (
        <>
          <section className="neu-card qa-backtest-workbench">
            <div className="qa-card-title-row">
              <div>
                <h3>{strategy.name}</h3>
                <p>{strategy.bot ? `${strategy.bot.name} / ${strategy.bot.mode}` : t('strategies.unlinkedBot')} · {t('backtests.currentVersion')} {strategy.latest_version?.version || '--'}</p>
              </div>
              <span className={`qa-status-pill qa-status-pill--${strategy.status.toLowerCase()}`}>{strategy.status}</span>
            </div>
            <div className="qa-backtest-controls">
              <div className="qa-backtest-controls__setup">
                <label>
                  <span>{t('backtests.version')}</span>
                  <select className="neu-input" value={versionId} onChange={event => setVersionId(event.target.value)}>
                    {(strategy.versions || []).map(version => (
                      <option key={version.id} value={version.id}>
                        {version.version} {version.id === strategy.current_version_id ? `(${t('common.current')})` : ''}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  <span>{t('backtests.dataSource')}</span>
                  <select className="neu-input" value={dataSourceId} onChange={event => setDataSourceId(event.target.value)}>
                    {dataSources.map(source => (
                      <option key={source.id} value={source.id}>
                        {source.name} {source.is_default ? `(${t('common.default')})` : ''} / {source.provider === 'mock' ? source.mock_scenario : source.exchange}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  <span>{t('backtests.symbol')}</span>
                  <input className="neu-input" value={symbol} onChange={event => setSymbol(event.target.value.toUpperCase().replace('/', '_'))} />
                </label>
              </div>
              <div className="qa-backtest-controls__batch">
                <span className="qa-label">{t('backtests.batchTimeframes')}</span>
                <div className="qa-inline-options">
                  {['1m', '5m', '15m', '1h', '4h', '1d'].map(item => (
                    <label key={item} className="qa-inline-check">
                      <input
                        type="checkbox"
                        checked={batchTimeframes.includes(item)}
                        onChange={event => toggleBatchTimeframe(item, event.target.checked)}
                      />
                      {item}
                    </label>
                  ))}
                </div>
              </div>
              <div className="qa-backtest-controls__window">
                <label>
                  <span>{t('backtests.startTime')} ({timezone})</span>
                  <input className="neu-input" type="datetime-local" value={startAt} onChange={event => setStartAt(event.target.value)} />
                </label>
                <label>
                  <span>{t('backtests.endTime')} ({timezone})</span>
                  <input className="neu-input" type="datetime-local" value={endAt} onChange={event => setEndAt(event.target.value)} />
                </label>
                <label>
                  <span>{t('backtests.minCandles')}</span>
                  <input className="neu-input" type="number" min="220" max="10000" value={minCandles} onChange={event => setMinCandles(event.target.value)} />
                </label>
              </div>
              <div className="qa-backtest-controls__actions">
                <label className="qa-inline-check">
                  <input type="checkbox" checked={walkForward} onChange={event => setWalkForward(event.target.checked)} />
                  {t('common.walkForward')}
                </label>
                <button className="neu-btn qa-btn-primary" onClick={runBatchBacktests} disabled={busy || !selectedVersion || !batchTimeframes.length}>
                  <Play size={16} /> {busy ? t('backtests.running') : t('backtests.runBatch')}
                </button>
              </div>
            </div>
          </section>

          <section className="neu-card qa-table-card">
            <h3>{t('backtests.matrix')}</h3>
            <div className="qa-table-scroll">
              <table className="qa-data-table">
                <thead>
                  <tr>
                    <th>{t('backtests.version')}</th>
                    <th>{t('backtests.dataSource')}</th>
                    <th>{t('backtests.symbol')}</th>
                    <th>{t('backtests.timeframe')}</th>
                    <th>{t('backtests.timeRange')}</th>
                    <th>{t('backtests.candles')}</th>
                    <th>{t('backtests.returnRate')}</th>
                    <th>{t('backtests.drawdown')}</th>
                    <th>{t('strategies.trades')}</th>
                    <th>{t('backtests.winRate')}</th>
                    <th>{t('common.status')}</th>
                    <th>{t('common.actions')}</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleRuns.map(run => {
                    const dataset = run.dataset || run.metrics?.dataset || {};
                    const netReturn = (run.metrics?.net_return ?? run.total_return) * 100;
                    return (
                      <tr key={run.id}>
                        <td>{run.strategy_version?.version || strategy.versions?.find(version => version.id === run.strategy_version_id)?.version || '--'}</td>
                        <td>{datasetLabel(run)}</td>
                        <td>{dataset.symbol || '--'}</td>
                        <td>{dataset.timeframe || '--'}</td>
                        <td>{formatDate(dataset.data_start)} - {formatDate(dataset.data_end)}</td>
                        <td>{dataset.actual_candles || run.metrics?.candles || '--'}</td>
                        <td className={netReturn >= 0 ? 'qa-profit' : 'qa-loss'}>{formatPercent(netReturn)}</td>
                        <td>{formatPercent((run.max_drawdown || 0) * 100)}</td>
                        <td>{run.trade_count}</td>
                        <td>{run.win_rate === null || run.win_rate === undefined ? '--' : formatPercent(run.win_rate * 100)}</td>
                        <td>{run.status}</td>
                        <td><button className="neu-btn qa-text-btn" onClick={() => openChart(run)} disabled={busy}>{t('backtests.chart')}</button></td>
                      </tr>
                    );
                  })}
                  {!visibleRuns.length && (
                    <tr><td colSpan={12} className="qa-empty-cell">{t('backtests.empty')}</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </>
      ) : <div className="neu-card qa-empty">{t('backtests.notFound')}</div>}

      {chart && (
        <Modal
          wide
          title={t('backtests.chartTitle', { name: chart.strategy.name })}
          subtitle={t('backtests.chartSubtitle', { symbol: chart.symbol.replace('_', '/'), timeframe: chart.timeframe, count: chart.candles.length })}
          onClose={() => setChart(null)}
        >
          <TradingChart candles={chart.candles} markers={chart.signals.map(signal => ({ ...signal, environment: 'SIGNAL' }))} />
          <div className="qa-market-legend">
            <span>{t('strategies.netReturn')} {formatPercent((chart.metrics.net_return ?? 0) * 100)}</span>
            <span>{t('strategies.leverage')} {chart.metrics.leverage ?? '--'}x</span>
            <span>{t('backtests.longShort', { long: chart.metrics.long_trades ?? 0, short: chart.metrics.short_trades ?? 0 })}</span>
          </div>
        </Modal>
      )}
    </div>
  );
}
