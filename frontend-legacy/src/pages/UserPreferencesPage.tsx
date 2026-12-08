import { useDisplayTimezone } from '../services/displayTimezone';
import { useEffect, useState } from 'react';
import { Eye, RotateCcw, Save } from 'lucide-react';
import { FeedbackBanner, PageHeader } from '../components/ui';
import { apiClient, apiGet } from '../services/apiClient';
import {
  DEFAULT_MARKET_OVERLAY_PREFERENCES,
  DEFAULT_MARKET_VIEW_PREFERENCES,
  loadMarketOverlayPreferences,
  loadMarketViewPreferences,
  MarketOverlayPreferences,
  MarketViewPreferences,
  saveMarketOverlayPreferences,
  saveMarketViewPreferences,
} from '../services/userPreferences';
import { LanguageSwitcher, useI18n } from '../i18n';

type MarketDataSource = {
  id: string;
  name: string;
  provider: 'mock' | 'ccxt';
  exchange?: string | null;
  mock_scenario?: string | null;
  is_default: boolean;
};

type DisplayConfig = {
  display_timezone: string;
  timezone_options: string[];
};

const symbols = ['ETH_USDT', 'BTC_USDT', 'SOL_USDT', 'BNB_USDT'];
const timeframes = ['1m', '5m', '15m', '1h', '4h', '1d'];

export default function UserPreferencesPage() {
  const { t } = useI18n();
  const { setTimezone } = useDisplayTimezone();
  const [overlays, setOverlays] = useState<MarketOverlayPreferences>(loadMarketOverlayPreferences);
  const [marketView, setMarketView] = useState<MarketViewPreferences>(loadMarketViewPreferences);
  const [dataSources, setDataSources] = useState<MarketDataSource[]>([]);
  const [displayTimezone, setDisplayTimezone] = useState('Asia/Shanghai');
  const [timezoneOptions, setTimezoneOptions] = useState(['Asia/Shanghai']);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    apiGet<MarketDataSource[]>('/api/data-sources')
      .then(rows => setDataSources(rows || []))
      .catch(() => undefined);
    apiGet<DisplayConfig>('/api/sys/config/display')
      .then(config => {
        setDisplayTimezone(config?.display_timezone || 'Asia/Shanghai');
        setTimezoneOptions(config?.timezone_options?.length ? config.timezone_options : ['Asia/Shanghai']);
      })
      .catch(() => undefined);
  }, []);

  const updateOverlay = (key: keyof MarketOverlayPreferences, checked: boolean) => {
    setSaved(false);
    setOverlays(current => ({ ...current, [key]: checked }));
  };

  const savePreferences = async () => {
    saveMarketOverlayPreferences(overlays);
    saveMarketViewPreferences(marketView);
    await apiClient.put('/api/sys/config/display', { display_timezone: displayTimezone });
    setTimezone(displayTimezone);
    setSaved(true);
  };

  const resetPreferences = () => {
    setSaved(false);
    setOverlays({ ...DEFAULT_MARKET_OVERLAY_PREFERENCES });
    setMarketView({ ...DEFAULT_MARKET_VIEW_PREFERENCES });
    setDisplayTimezone('Asia/Shanghai');
  };

  return (
    <div className="qa-page">
      <PageHeader
        icon={<Eye size={24} />}
        title={t('preferences.title')}
        subtitle={t('preferences.subtitle')}
      />
      {saved && <FeedbackBanner tone="success">{t('preferences.saved')}</FeedbackBanner>}
      <section className="neu-card qa-preferences-panel">
        <h3 className="qa-section-title">{t('preferences.marketDefaults')}</h3>
        <p className="qa-muted">{t('preferences.marketDefaultsHelp')}</p>
        <div className="qa-form-grid">
          <label className="qa-field">
            <span>{t('preferences.defaultDataSource')}</span>
            <select
              aria-label={t('preferences.defaultDataSource')}
              className="neu-input"
              value={marketView.dataSourceId}
              onChange={event => {
                setSaved(false);
                setMarketView(current => ({ ...current, dataSourceId: event.target.value }));
              }}
            >
              <option value="">{t('preferences.systemDefaultDataSource')}</option>
              {dataSources.map(source => (
                <option key={source.id} value={source.id}>
                  {source.name} {source.is_default ? `(${t('preferences.systemDefaultDataSource')})` : ''} / {source.provider === 'mock' ? source.mock_scenario : source.exchange}
                </option>
              ))}
            </select>
          </label>
          <label className="qa-field">
            <span>{t('preferences.defaultSymbol')}</span>
            <select
              aria-label={t('preferences.defaultSymbol')}
              className="neu-input"
              value={marketView.symbol}
              onChange={event => {
                setSaved(false);
                setMarketView(current => ({ ...current, symbol: event.target.value }));
              }}
            >
              {symbols.map(item => <option key={item} value={item}>{item}</option>)}
            </select>
          </label>
          <label className="qa-field">
            <span>{t('preferences.defaultTimeframe')}</span>
            <select
              aria-label={t('preferences.defaultTimeframe')}
              className="neu-input"
              value={marketView.timeframe}
              onChange={event => {
                setSaved(false);
                setMarketView(current => ({ ...current, timeframe: event.target.value }));
              }}
            >
              {timeframes.map(item => <option key={item} value={item}>{item}</option>)}
            </select>
          </label>
          <label className="qa-field">
            <span>{t('preferences.displayTimezone')}</span>
            <select
              aria-label={t('preferences.displayTimezone')}
              className="neu-input"
              value={displayTimezone}
              onChange={event => {
                setSaved(false);
                setDisplayTimezone(event.target.value);
              }}
            >
              {timezoneOptions.map(item => <option key={item} value={item}>{item}</option>)}
            </select>
          </label>
          <LanguageSwitcher />
        </div>
      </section>
      <section className="neu-card qa-preferences-panel">
        <h3 className="qa-section-title">{t('preferences.chartLayers')}</h3>
        <p className="qa-muted">{t('preferences.chartLayersHelp')}</p>
        <div className="qa-preference-checks">
          <label className="qa-preference-row">
            <input aria-label={t('preferences.showSignals')} type="checkbox" checked={overlays.signals} onChange={event => updateOverlay('signals', event.target.checked)} />
            <span><strong>{t('preferences.defaultShowSignals')}</strong><small>{t('preferences.defaultShowSignalsHelp')}</small></span>
          </label>
          <label className="qa-preference-row">
            <input aria-label={t('preferences.showTrades')} type="checkbox" checked={overlays.trades} onChange={event => updateOverlay('trades', event.target.checked)} />
            <span><strong>{t('preferences.defaultShowTrades')}</strong><small>{t('preferences.defaultShowTradesHelp')}</small></span>
          </label>
          <label className="qa-preference-row">
            <input aria-label={t('preferences.showProtectiveOrders')} type="checkbox" checked={overlays.protectiveOrders} onChange={event => updateOverlay('protectiveOrders', event.target.checked)} />
            <span><strong>{t('preferences.defaultShowProtectiveOrders')}</strong><small>{t('preferences.defaultShowProtectiveOrdersHelp')}</small></span>
          </label>
        </div>
        <div className="qa-action-group">
          <button type="button" className="neu-btn qa-btn-primary" onClick={savePreferences}><Save size={16} /> {t('common.savePreferences')}</button>
          <button type="button" className="neu-btn" onClick={resetPreferences}><RotateCcw size={16} /> {t('common.reset')}</button>
        </div>
      </section>
    </div>
  );
}
