import { useEffect, useMemo, useState } from 'react';
import { Archive, BarChart3, Copy, ExternalLink, Pencil, Plus, RefreshCw, Save, Trash2, X } from 'lucide-react';
import { Link } from 'react-router-dom';
import { FeedbackBanner, Modal, PageHeader } from '../components/ui';
import { StrategyCodeEditor } from '../components/StrategyCodeEditor';
import { StrategyVersionTimeline } from '../components/StrategyVersionTimeline';
import { TradingChart, ChartMarker } from '../components/TradingChart';
import { apiClient, apiErrorMessage, apiGet } from '../services/apiClient';
import { cachedRequest, cacheTtl, invalidateCachePrefix, makeCacheKey } from '../services/apiCache';
import { useI18n } from '../i18n';

type StrategyVersion = {
  id?: string;
  version: string;
  purpose: string;
  timeframe: string;
  symbols: string[];
  strategy_json: Record<string, any>;
  source_language?: string;
  source_code?: string | null;
  artifact_path?: string | null;
  sdk_version?: string | null;
  validation_errors: string[];
  parent_version_id?: string | null;
  change_origin?: string;
  change_note?: string | null;
  validation_status?: string;
  backtest_status?: string;
  created_at?: string | null;
};

type StrategyItem = {
  id: string;
  name: string;
  status: string;
  is_active: boolean;
  source: string;
  current_version_id?: string | null;
  archived_at?: string | null;
  created_at: string | null;
  updated_at: string | null;
  bot: { id: string; name: string; mode: string; status?: string } | null;
  latest_version: StrategyVersion | null;
  latest_backtest: BacktestSummary | null;
  backtest_matrix?: BacktestSummary[];
  versions?: StrategyVersion[];
};

type BacktestSummary = {
  id: string;
  status: string;
  reason: string | null;
  total_return: number;
  max_drawdown: number;
  trade_count: number;
  win_rate: number | null;
  risk_violations: number;
  metrics: Record<string, any>;
};

type BacktestChartData = {
  strategy: StrategyItem;
  symbol: string;
  timeframe: string;
  candles: Array<{ time: string; open: number; high: number; low: number; close: number; volume: number }>;
  signals: Array<ChartMarker & { price: number }>;
  metrics: Record<string, any>;
};

const EMA_TEMPLATE = `from quantagent_strategy import Signal, SignalDirection, StrategyMeta

STRATEGY = StrategyMeta(
    name="EMA Contract Strategy",
    version="1.0.0",
    timeframe="1h",
    symbols=["ETH_USDT"],
    description="EMA crossover strategy evaluated on closed candles.",
    warmup_bars=80,
    indicators=["ema"],
    tags=["ema", "trend"],
    parameters={"fast": 12, "slow": 26, "leverage": 2.0},
)

def generate_signal(ctx):
    fast = ctx.ta.ema(ctx.data["close"], length=STRATEGY.parameters["fast"])
    slow = ctx.ta.ema(ctx.data["close"], length=STRATEGY.parameters["slow"])
    if len(ctx.data) < STRATEGY.warmup_bars:
        return Signal(action="HOLD", direction=SignalDirection.NEUTRAL, reason="warmup")
    if fast.iloc[-2] <= slow.iloc[-2] and fast.iloc[-1] > slow.iloc[-1]:
        return Signal(direction=SignalDirection.LONG, leverage=STRATEGY.parameters["leverage"],
                      position_pct=0.1, stop_loss_pct=0.02, take_profit_pct=0.04,
                      reason="EMA bullish crossover")
    return Signal(action="HOLD", direction=SignalDirection.NEUTRAL, reason="no trigger")
`;

function formatPercent(value?: number | null) {
  if (value === null || value === undefined || Number.isNaN(value)) return '--';
  return `${value >= 0 ? '+' : ''}${value.toFixed(2)}%`;
}

function formatNumber(value?: number | null, digits = 2) {
  if (value === null || value === undefined || Number.isNaN(value)) return '--';
  return value.toFixed(digits);
}

export default function StrategiesPage() {
  const { t } = useI18n();
  const [strategies, setStrategies] = useState<StrategyItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [status, setStatus] = useState('');
  const [symbol, setSymbol] = useState('');
  const [source, setSource] = useState('');
  const [showArchived, setShowArchived] = useState(false);
  const [chart, setChart] = useState<BacktestChartData | null>(null);
  const [detail, setDetail] = useState<StrategyItem | null>(null);
  const [editSource, setEditSource] = useState('');
  const [changeNote, setChangeNote] = useState('');
  const [editorMode, setEditorMode] = useState<'new' | 'edit' | 'view' | null>(null);
  const [viewingVersionId, setViewingVersionId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadStrategies = async (forceRefresh = false) => {
    setLoading(strategies.length === 0);
    setError(null);
    try {
      const params: Record<string, string | boolean> = { include_archived: showArchived };
      if (status) params.status = status;
      if (symbol) params.symbol = symbol;
      const rows = await cachedRequest<StrategyItem[]>(
        makeCacheKey('strategies:list', params),
        () => apiGet('/api/strategies/', { params }),
        { ttlMs: cacheTtl.staticList, forceRefresh },
      );
      setStrategies(rows || []);
    } catch (err) {
      setError(apiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadStrategies();
  }, []);

  useEffect(() => {
    if (!loading) loadStrategies(true);
  }, [showArchived]);

  const symbols = useMemo(() => Array.from(new Set(strategies.flatMap(item => item.latest_version?.symbols || []))).sort(), [strategies]);
  const sources = useMemo(() => Array.from(new Set(strategies.map(item => item.source).filter(Boolean))).sort(), [strategies]);
  const visibleStrategies = strategies.filter(item => !source || item.source === source);

  const openDetail = async (strategy: StrategyItem, mode: 'edit' | 'view') => {
    setBusy(true);
    setError(null);
    try {
      const full = await apiGet<StrategyItem>(`/api/strategies/${strategy.id}`);
      const sourceData = await apiGet<StrategyVersion>(`/api/strategies/${strategy.id}/source`);
      setDetail(full);
      setEditSource(sourceData.source_code || '');
      setChangeNote('');
      setViewingVersionId(sourceData.id || full.latest_version?.id || null);
      setEditorMode(mode);
    } catch (err) {
      setError(apiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const openNew = () => {
    setDetail(null);
    setEditSource(EMA_TEMPLATE);
    setChangeNote('Created manually from EMA template.');
    setViewingVersionId(null);
    setEditorMode('new');
  };

  const saveVersion = async () => {
    if (!editSource.trim()) return;
    setBusy(true);
    setError(null);
    try {
      if (editorMode === 'new') {
        await apiClient.post('/api/strategies/', { source_code: editSource, change_note: changeNote });
      } else if (detail) {
        await apiClient.post(`/api/strategies/${detail.id}/versions`, {
          source_code: editSource,
          change_note: changeNote,
        });
      }
      invalidateCachePrefix('strategies:');
      await loadStrategies(true);
      setEditorMode(null);
      setDetail(null);
      setViewingVersionId(null);
      setNotice(t('strategies.saved'));
    } catch (err) {
      setError(apiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const inspectVersion = async (versionId: string) => {
    if (!detail) return;
    setBusy(true);
    setError(null);
    try {
      const sourceData = await apiGet<StrategyVersion>(`/api/strategies/${detail.id}/source`, { params: { version_id: versionId } });
      setEditSource(sourceData.source_code || '');
      setViewingVersionId(versionId);
      setEditorMode('view');
    } catch (err) {
      setError(apiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const editCurrentVersion = async () => {
    if (!detail) return;
    await openDetail(detail, 'edit');
  };

  const restoreVersion = async (versionId: string) => {
    if (!detail || !window.confirm(t('strategies.restoreConfirm'))) return;
    setBusy(true);
    setError(null);
    try {
      const response = await apiClient.post(`/api/strategies/${detail.id}/versions/${versionId}/restore`, {
        change_note: 'Restored manually from strategy timeline.',
        limit: 5000,
        walk_forward: true,
      });
      const restored = response.data.data.strategy as StrategyItem;
      const sourceData = await apiGet<StrategyVersion>(`/api/strategies/${detail.id}/source`);
      setDetail(restored);
      setEditSource(sourceData.source_code || '');
      setViewingVersionId(sourceData.id || null);
      setEditorMode('edit');
      invalidateCachePrefix('strategies:');
      await loadStrategies(true);
      setNotice(t('strategies.restored'));
    } catch (err) {
      setError(apiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const cloneStrategy = async (strategy: StrategyItem) => {
    setBusy(true);
    try {
      await apiClient.post(`/api/strategies/${strategy.id}/clone`);
      invalidateCachePrefix('strategies:');
      await loadStrategies(true);
      setNotice(t('strategies.copied'));
    } catch (err) {
      setError(apiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const archiveStrategy = async (strategy: StrategyItem) => {
    if (!window.confirm(t('strategies.archiveConfirm', { name: strategy.name }))) return;
    setBusy(true);
    try {
      await apiClient.post(`/api/strategies/${strategy.id}/archive`);
      invalidateCachePrefix('strategies:');
      await loadStrategies(true);
    } catch (err) {
      setError(apiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const deleteStrategy = async (strategy: StrategyItem) => {
    if (!window.confirm(t('strategies.deleteConfirm', { name: strategy.name }))) return;
    setBusy(true);
    try {
      await apiClient.delete(`/api/strategies/${strategy.id}`);
      invalidateCachePrefix('strategies:');
      await loadStrategies(true);
    } catch (err) {
      setError(apiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const openBacktestChart = async (strategy: StrategyItem) => {
    if (!strategy.latest_backtest?.id) return;
    setBusy(true);
    try {
      setChart(await apiGet(`/api/strategies/${strategy.id}/backtests/${strategy.latest_backtest.id}/chart`));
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
        title={t('strategies.title')}
        subtitle={t('strategies.subtitle')}
        actions={(
          <>
            <button className="neu-btn qa-btn-primary" onClick={openNew}><Plus size={16} /> {t('strategies.create')}</button>
            <button className="neu-btn" onClick={() => loadStrategies(true)} disabled={loading}><RefreshCw size={16} /> {t('common.refresh')}</button>
          </>
        )}
      />
      {error && <FeedbackBanner tone="danger">{error}</FeedbackBanner>}
      {notice && <FeedbackBanner tone="success">{notice}</FeedbackBanner>}
      <div className="neu-card qa-filter-bar">
        <select className="neu-input" value={status} onChange={event => setStatus(event.target.value)}>
          <option value="">{t('strategies.allStatus')}</option>
          {['DRAFT', 'VALIDATED', 'BACKTESTING', 'ACTIVE_SIMULATION', 'NEEDS_REVISION', 'REJECTED', 'ARCHIVED'].map(item => <option key={item}>{item}</option>)}
        </select>
        <select className="neu-input" value={symbol} onChange={event => setSymbol(event.target.value)}>
          <option value="">{t('strategies.allSymbols')}</option>
          {symbols.map(item => <option key={item}>{item}</option>)}
        </select>
        <select className="neu-input" value={source} onChange={event => setSource(event.target.value)}>
          <option value="">{t('strategies.allSources')}</option>
          {sources.map(item => <option key={item}>{item}</option>)}
        </select>
        <label className="qa-inline-check"><input type="checkbox" checked={showArchived} onChange={event => setShowArchived(event.target.checked)} /> {t('strategies.showArchived')}</label>
        <button className="neu-btn" onClick={() => loadStrategies(true)}>{t('strategies.applyFilter')}</button>
      </div>
      {loading ? <div className="neu-card qa-empty">{t('strategies.loading')}</div> : (
        <div className="qa-strategy-grid">
          {visibleStrategies.map(strategy => {
            const backtest = strategy.latest_backtest;
            const metrics = backtest?.metrics || {};
            const totalReturn = backtest?.total_return || 0;
            return (
              <article className="neu-card qa-strategy-card" key={strategy.id}>
                <div className="qa-card-title-row">
                  <div><h3>{strategy.name}</h3><p>{strategy.bot?.name || t('strategies.unlinkedBot')} / {strategy.source}</p></div>
                  <span className={`qa-status-pill qa-status-pill--${strategy.status.toLowerCase()}`}>{strategy.status}</span>
                </div>
                <div className="qa-strategy-meta">
                  <div><span>{t('strategies.version')}</span><strong>{strategy.latest_version?.version || '--'}</strong></div>
                  <div><span>{t('strategies.timeframe')}</span><strong>{strategy.latest_version?.timeframe || '--'}</strong></div>
                  <div><span>{t('strategies.symbols')}</span><strong>{strategy.latest_version?.symbols?.join(', ') || '--'}</strong></div>
                </div>
                <p className="qa-strategy-purpose">{strategy.latest_version?.purpose || t('strategies.noPurpose')}</p>
                <div className="qa-strategy-metrics">
                  <div><span>{t('strategies.backtest')}</span><strong>{backtest?.status || t('strategies.notBacktested')}</strong></div>
                  <div><span>{t('strategies.netReturn')}</span><strong className={totalReturn >= 0 ? 'qa-profit' : 'qa-loss'}>{formatPercent((metrics.net_return ?? totalReturn) * 100)}</strong></div>
                  <div><span>{t('strategies.trades')}</span><strong>{backtest?.trade_count ?? 0}</strong></div>
                  <div><span>{t('strategies.leverage')}</span><strong>{formatNumber(metrics.leverage, 1)}x</strong></div>
                </div>
                {backtest?.reason && <div className="qa-reason">{backtest.reason}</div>}
                {!!strategy.backtest_matrix?.length && (
                  <div className="qa-reason">
                    {strategy.backtest_matrix.slice(0, 4).map(run => {
                      const dataset = run.dataset || run.metrics?.dataset || {};
                      return `${dataset.data_source_name || dataset.exchange || 'dataset'}: ${run.status} ${formatPercent((run.metrics?.net_return ?? run.total_return) * 100)}`;
                    }).join(' / ')}
                  </div>
                )}
                <div className="qa-card-actions qa-strategy-actions">
                  <button className="neu-btn qa-text-btn" onClick={() => openDetail(strategy, 'edit')}><Pencil size={15} /> {t('strategies.edit')}</button>
                  <button className="neu-btn qa-text-btn" onClick={() => cloneStrategy(strategy)}><Copy size={15} /> {t('strategies.clone')}</button>
                  <Link className="neu-btn qa-btn-primary" to={`/strategies/${strategy.id}/backtests`}><BarChart3 size={15} /> {t('strategies.backtest')}</Link>
                  <button className="neu-btn qa-text-btn" onClick={() => openBacktestChart(strategy)} disabled={!backtest}><BarChart3 size={15} /> {t('strategies.chart')}</button>
                  <Link className="neu-btn qa-text-btn" to={`/market?symbol=${encodeURIComponent(strategy.latest_version?.symbols?.[0] || 'ETH_USDT')}`}><ExternalLink size={15} /> {t('strategies.market')}</Link>
                  <button className="neu-btn qa-icon-btn" title={t('strategies.archiveTitle')} onClick={() => archiveStrategy(strategy)}><Archive size={15} /></button>
                  <button className="neu-btn qa-icon-btn qa-danger" title={t('strategies.deleteTitle')} onClick={() => deleteStrategy(strategy)}><Trash2 size={15} /></button>
                </div>
              </article>
            );
          })}
          {!visibleStrategies.length && <div className="neu-card qa-empty">{t('strategies.empty')}</div>}
        </div>
      )}

      {editorMode && (
        <Modal
          wide
          title={editorMode === 'new' ? t('strategies.newPython') : t('strategies.sourceVersion', { name: detail?.name || t('strategies.strategyFallback') })}
          subtitle={t('strategies.editorSubtitle')}
          onClose={() => setEditorMode(null)}
          footer={editorMode !== 'view'
            ? <button className="neu-btn qa-btn-primary" disabled={busy} onClick={saveVersion}><Save size={16} /> {t('common.saveAndValidate')}</button>
            : <button className="neu-btn qa-btn-primary" disabled={busy} onClick={editCurrentVersion}><Pencil size={16} /> {t('strategies.editCurrent')}</button>}
        >
          {editorMode !== 'view' && (
            <label className="qa-form-field"><span className="qa-label">{t('strategies.changeNote')}</span>
              <input className="neu-input" value={changeNote} onChange={event => setChangeNote(event.target.value)} placeholder={t('strategies.changeNotePlaceholder')} />
            </label>
          )}
          <StrategyCodeEditor
            value={editSource}
            onChange={setEditSource}
            readOnly={editorMode === 'view'}
            validationErrors={detail?.latest_version?.validation_errors || []}
          />
          {detail?.versions && (
            <StrategyVersionTimeline
              versions={detail.versions}
              currentVersionId={detail.current_version_id || detail.latest_version?.id || viewingVersionId}
              busy={busy}
              onInspect={inspectVersion}
              onRestore={restoreVersion}
            />
          )}
        </Modal>
      )}
      {chart && (
        <Modal
          wide
          title={t('strategies.chartTitle', { name: chart.strategy.name })}
          subtitle={t('strategies.chartSubtitle', { symbol: chart.symbol.replace('_', '/'), timeframe: chart.timeframe, count: chart.candles.length })}
          onClose={() => setChart(null)}
        >
          <TradingChart candles={chart.candles} markers={chart.signals.map(signal => ({ ...signal, environment: 'SIGNAL' }))} />
          <div className="qa-market-legend">
            <span>{t('strategies.netReturn')} {formatPercent((chart.metrics.net_return ?? 0) * 100)}</span>
            <span>{t('strategies.leverage')} {formatNumber(chart.metrics.leverage, 1)}x</span>
            <span>{t('strategies.longShort', { long: chart.metrics.long_trades ?? 0, short: chart.metrics.short_trades ?? 0 })}</span>
          </div>
        </Modal>
      )}
    </div>
  );
}
