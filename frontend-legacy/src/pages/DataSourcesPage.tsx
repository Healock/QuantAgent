import { formatApiTime } from '../services/chartTime';
import { useDisplayTimezone } from '../services/displayTimezone';
import { useEffect, useState } from 'react';
import { Database, Play, RefreshCw, Star } from 'lucide-react';
import { FeedbackBanner, PageHeader } from '../components/ui';
import { apiClient, apiErrorMessage, apiGet } from '../services/apiClient';
import { cacheTtl, invalidateCachePrefix } from '../services/apiCache';
import { useCachedQuery } from '../services/useCachedQuery';
import { useI18n } from '../i18n';

type MarketDataSource = {
  id: string;
  name: string;
  provider: 'mock' | 'ccxt';
  exchange?: string | null;
  mock_scenario?: string | null;
  seed?: number | null;
  is_default: boolean;
  enabled: boolean;
  config: Record<string, any>;
  candle_count?: number;
  latest_candle_time?: string | null;
  markets?: Array<{ symbol: string; timeframe: string; count: number; latest?: string | null }>;
};

export default function DataSourcesPage() {
  const { t } = useI18n();
  const { timezone } = useDisplayTimezone();
  const [message, setMessage] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const { data, loading, error, reload } = useCachedQuery<MarketDataSource[]>(
    'data-sources:list',
    () => apiGet('/api/data-sources'),
    { ttlMs: cacheTtl.config },
  );
  const sources = data || [];

  useEffect(() => {
    invalidateCachePrefix('market:sources');
  }, [sources.length]);

  const makeDefault = async (source: MarketDataSource) => {
    setBusyId(source.id);
    setMessage(null);
    try {
      await apiClient.post(`/api/data-sources/${source.id}/default`);
      invalidateCachePrefix('data-sources:');
      invalidateCachePrefix('market:');
      await reload(true);
      setMessage(t('dataSources.defaultSet', { name: source.name }));
    } catch (err) {
      setMessage(apiErrorMessage(err));
    } finally {
      setBusyId(null);
    }
  };

  const fetchCandles = async (source: MarketDataSource) => {
    const symbol = source.config?.symbol || 'ETH_USDT';
    const timeframe = source.config?.timeframe || '1h';
    setBusyId(source.id);
    setMessage(null);
    try {
      const response = await apiClient.post(`/api/data-sources/${source.id}/fetch-candles`, {
        symbol,
        timeframe,
        limit: 5000,
      });
      invalidateCachePrefix('data-sources:');
      invalidateCachePrefix('market:');
      await reload(true);
      setMessage(t('dataSources.candlesLoaded', { name: source.name, count: response.data.data.candles, symbol, timeframe }));
    } catch (err) {
      setMessage(apiErrorMessage(err));
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="qa-page">
      <PageHeader
        icon={<Database size={24} />}
        title={t('dataSources.title')}
        subtitle={t('dataSources.subtitle')}
        actions={<button className="neu-btn" onClick={() => reload(true)} disabled={loading}><RefreshCw size={16} /> {t('common.refresh')}</button>}
      />
      {error && <FeedbackBanner tone="danger">{apiErrorMessage(error)}</FeedbackBanner>}
      {message && <FeedbackBanner>{message}</FeedbackBanner>}
      {loading ? (
        <div className="neu-card qa-empty">{t('dataSources.loading')}</div>
      ) : (
        <div className="qa-strategy-grid">
          {sources.map(source => (
            <article className="neu-card qa-strategy-card" key={source.id}>
              <div className="qa-card-title-row">
                <div>
                  <h3>{source.name}</h3>
                  <p>{source.provider === 'mock' ? `mock / ${source.mock_scenario}` : `ccxt / ${source.exchange}`}</p>
                </div>
                <span className={`qa-status-pill qa-status-pill--${source.enabled ? 'running' : 'stopped'}`}>
                  {source.is_default ? 'DEFAULT' : source.enabled ? t('common.enabled') : t('common.disabled')}
                </span>
              </div>
              <div className="qa-strategy-meta">
                <div><span>{t('dataSources.candleCount')}</span><strong>{source.candle_count ?? 0}</strong></div>
                <div><span>{t('dataSources.latestCandle')}</span><strong>{source.latest_candle_time ? formatApiTime(source.latest_candle_time, timezone) : '--'}</strong></div>
                <div><span>{t('dataSources.timeframe')}</span><strong>{source.config?.timeframe || '--'}</strong></div>
              </div>
              <div className="qa-reason">
                {(source.markets || []).slice(0, 4).map(item => `${item.symbol} ${item.timeframe}: ${item.count}`).join(' / ') || t('dataSources.noCandles')}
              </div>
              <div className="qa-card-actions qa-strategy-actions">
                <button className="neu-btn qa-text-btn" disabled={busyId === source.id || source.is_default} onClick={() => makeDefault(source)}>
                  <Star size={15} /> {t('dataSources.setDefault')}
                </button>
                <button className="neu-btn qa-text-btn" disabled={busyId === source.id || !source.enabled} onClick={() => fetchCandles(source)}>
                  <Play size={15} /> {t('dataSources.fetchCandles')}
                </button>
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
