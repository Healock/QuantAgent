import { useEffect, useMemo, useState } from 'react';
import { Activity, LineChart, RefreshCw } from 'lucide-react';
import { useSearchParams } from 'react-router-dom';
import { PageHeader, FeedbackBanner } from '../components/ui';
import { MarketOverlayControls } from '../components/MarketOverlayControls';
import { ChartMarker, TradingChart } from '../components/TradingChart';
import { apiErrorMessage, apiGet } from '../services/apiClient';
import { cachedRequest, cacheTtl, makeCacheKey } from '../services/apiCache';
import { loadMarketOverlayPreferences, loadMarketViewPreferences, MarketOverlayPreferences } from '../services/userPreferences';
import { useI18n } from '../i18n';

type Candle = {
  time: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  exchange: string;
  source: string;
  symbol: string;
  timeframe: string;
};

type OverlayMarker = ChartMarker & { id: string; bot_name: string; bot_color: string; price?: number };
type OverlayData = {
  signal_markers: OverlayMarker[];
  trade_markers: OverlayMarker[];
  protective_order_markers: OverlayMarker[];
};

type MarketDataSource = {
  id: string;
  name: string;
  provider: 'mock' | 'ccxt';
  exchange?: string | null;
  mock_scenario?: string | null;
  is_default: boolean;
  enabled: boolean;
  config?: Record<string, any>;
};

const symbols = ['ETH_USDT', 'BTC_USDT', 'SOL_USDT', 'BNB_USDT'];
const timeframes = ['1m', '5m', '15m', '1h', '4h', '1d'];
const FETCH_LIMIT = 5000;

export default function MarketPage() {
  const { t } = useI18n();
  const [params, setParams] = useSearchParams();
  const viewPreferences = useMemo(() => loadMarketViewPreferences(), []);
  const symbol = params.get('symbol') || viewPreferences.symbol;
  const timeframe = params.get('timeframe') || viewPreferences.timeframe;
  const [candles, setCandles] = useState<Candle[]>([]);
  const [dataSources, setDataSources] = useState<MarketDataSource[]>([]);
  const [overlays, setOverlays] = useState<OverlayData>({ signal_markers: [], trade_markers: [], protective_order_markers: [] });
  const [visibleOverlays, setVisibleOverlays] = useState<MarketOverlayPreferences>(loadMarketOverlayPreferences);
  const [selectedBotId, setSelectedBotId] = useState('');
  const [displayTimezone, setDisplayTimezone] = useState('Asia/Shanghai');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const dataSourceId = params.get('data_source_id') ?? viewPreferences.dataSourceId;
  const selectedDataSource = dataSources.find(source => source.id === dataSourceId);

  const loadMarket = async (forceRefresh = false) => {
    setLoading(candles.length === 0);
    setError(null);
    try {
      const candleParams = dataSourceId
        ? { data_source_id: dataSourceId, symbol, timeframe, limit: FETCH_LIMIT }
        : { symbol, timeframe, limit: FETCH_LIMIT };
      const rows = await cachedRequest<Candle[]>(
        makeCacheKey('market:candles', candleParams),
        () => apiGet('/api/market/candles', { params: candleParams }),
        { ttlMs: cacheTtl.market, forceRefresh },
      );
      setCandles(rows || []);
      const from = rows?.[0]?.time;
      const to = rows?.[rows.length - 1]?.time;
      const overlayParams = { symbol, from, to };
      const markers = await cachedRequest<OverlayData>(
        makeCacheKey('market:overlays', overlayParams),
        () => apiGet('/api/market/overlays', { params: overlayParams }),
        { ttlMs: cacheTtl.live, forceRefresh },
      );
      setOverlays({
        signal_markers: markers?.signal_markers || [],
        trade_markers: markers?.trade_markers || [],
        protective_order_markers: markers?.protective_order_markers || [],
      });
    } catch (err) {
      setError(apiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadMarket(true);
  }, [symbol, timeframe, dataSourceId]);

  useEffect(() => {
    apiGet<MarketDataSource[]>('/api/data-sources')
      .then(rows => {
        setDataSources(rows || []);
        const defaultSource = rows?.find(source => source.is_default);
        if (!params.get('symbol') || !params.get('timeframe') || (!params.has('data_source_id') && (viewPreferences.dataSourceId || defaultSource?.id))) {
          const next = new URLSearchParams(params);
          if (!next.get('symbol')) next.set('symbol', viewPreferences.symbol);
          if (!next.get('timeframe')) next.set('timeframe', viewPreferences.timeframe);
          if (!next.has('data_source_id')) next.set('data_source_id', viewPreferences.dataSourceId || defaultSource?.id || '');
          setParams(next, { replace: true });
        }
      })
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    apiGet<{ display_timezone: string }>('/api/sys/config/display')
      .then(row => setDisplayTimezone(row?.display_timezone || 'Asia/Shanghai'))
      .catch(() => undefined);
  }, []);

  const botOptions = useMemo(() => {
    const byId = new Map<string, string>();
    [...overlays.signal_markers, ...overlays.trade_markers, ...overlays.protective_order_markers].forEach(marker => {
      if (marker.bot_id) byId.set(marker.bot_id, marker.bot_name || marker.bot_id);
    });
    return Array.from(byId, ([id, name]) => ({ id, name })).sort((a, b) => a.name.localeCompare(b.name));
  }, [overlays]);

  useEffect(() => {
    if (selectedBotId && !botOptions.some(bot => bot.id === selectedBotId)) {
      setSelectedBotId('');
    }
  }, [botOptions, selectedBotId]);

  const filterByBot = (items: OverlayMarker[]) => (
    selectedBotId ? items.filter(marker => marker.bot_id === selectedBotId) : items
  );

  const visibleSignals = useMemo(() => filterByBot(overlays.signal_markers), [overlays.signal_markers, selectedBotId]);
  const visibleTrades = useMemo(() => filterByBot(overlays.trade_markers), [overlays.trade_markers, selectedBotId]);
  const visibleProtectiveOrders = useMemo(() => filterByBot(overlays.protective_order_markers), [overlays.protective_order_markers, selectedBotId]);

  const markers = useMemo(
    () => [
      ...(visibleOverlays.signals ? visibleSignals : []),
      ...(visibleOverlays.trades ? visibleTrades : []),
      ...(visibleOverlays.protectiveOrders ? visibleProtectiveOrders : []),
    ],
    [visibleOverlays, visibleSignals, visibleTrades, visibleProtectiveOrders],
  );

  const changeMarket = (key: 'symbol' | 'timeframe' | 'data_source_id', value: string) => {
    const next = new URLSearchParams(params);
    if (value) {
      next.set(key, value);
    } else {
      next.delete(key);
    }
    setParams(next);
  };

  const sourceLabel = candles.length
    ? `${candles[candles.length - 1].exchange} / ${candles[candles.length - 1].source}`
    : selectedDataSource
      ? `${selectedDataSource.provider} / ${selectedDataSource.provider === 'mock' ? selectedDataSource.mock_scenario : selectedDataSource.exchange}`
      : t('market.noSource');

  return (
    <div className="qa-page qa-market-shell">
      <PageHeader
        icon={<LineChart size={24} />}
        title={t('market.title')}
        subtitle={t('market.subtitle')}
        actions={<button className="neu-btn" onClick={() => loadMarket(true)} disabled={loading}><RefreshCw size={16} /> {t('common.refreshMarket')}</button>}
      />
      {error && <FeedbackBanner tone="danger">{error}</FeedbackBanner>}
      <div className="neu-card qa-market-toolbar">
        <div className="qa-inline-actions">
          <select className="neu-input" value={dataSourceId} onChange={event => changeMarket('data_source_id', event.target.value)}>
            <option value="">{t('market.defaultDataSource')}</option>
            {dataSources.map(source => (
              <option key={source.id} value={source.id}>
                {source.name} {source.is_default ? `(${t('market.defaultMark')})` : ''} / {source.provider === 'mock' ? source.mock_scenario : source.exchange}
              </option>
            ))}
          </select>
          <select className="neu-input qa-symbol-select" value={symbol} onChange={event => changeMarket('symbol', event.target.value)}>
            {symbols.map(item => <option key={item}>{item}</option>)}
          </select>
          <select className="neu-input" value={timeframe} onChange={event => changeMarket('timeframe', event.target.value)}>
            {timeframes.map(item => <option key={item}>{item}</option>)}
          </select>
        </div>
        <div className="qa-market-stats">
          <span>{symbol.replace('_', '/')}</span>
          <span>{sourceLabel} / {timeframe}</span>
          <span>{t('market.candles', { count: candles.length })}</span>
          <span>{t('market.fillsSignals', { fills: visibleTrades.length, signals: visibleSignals.length })}</span>
        </div>
      </div>
      <div className="neu-card qa-canvas-wrap">
        {loading && candles.length === 0 ? (
          <div className="qa-empty"><Activity className="spin" size={18} /> {t('market.loading')}</div>
        ) : candles.length ? (
          <TradingChart
            candles={candles}
            markers={markers}
            displayTimezone={displayTimezone}
            initialBars={240}
          />
        ) : (
          <div className="qa-empty">{t('market.noCandles')}</div>
        )}
      </div>
      <MarketOverlayControls
        visibility={visibleOverlays}
        counts={{
          signals: visibleSignals.length,
          trades: visibleTrades.length,
          protectiveOrders: visibleProtectiveOrders.length,
        }}
        botOptions={botOptions}
        selectedBotId={selectedBotId}
        onBotChange={setSelectedBotId}
        onChange={setVisibleOverlays}
      />
      <div className="qa-market-legend">
        <span><i className="qa-legend-buy" />{t('market.legendFill')}</span>
        <span><i className="qa-legend-sell" />{t('market.legendSell')}</span>
        <span><i className="qa-legend-live" />{t('market.legendLive')}</span>
        <span><i className="qa-legend-signal" />{t('market.legendSignal')}</span>
      </div>
    </div>
  );
}
