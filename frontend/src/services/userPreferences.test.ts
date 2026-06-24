import {
  DEFAULT_MARKET_OVERLAY_PREFERENCES,
  DEFAULT_MARKET_VIEW_PREFERENCES,
  MARKET_OVERLAY_PREFERENCES_KEY,
  MARKET_VIEW_PREFERENCES_KEY,
  loadMarketOverlayPreferences,
  loadMarketViewPreferences,
  saveMarketOverlayPreferences,
  saveMarketViewPreferences,
} from './userPreferences';

describe('market overlay preferences', () => {
  it('shows every QuantAgent overlay when no preference has been saved', () => {
    expect(loadMarketOverlayPreferences()).toEqual(DEFAULT_MARKET_OVERLAY_PREFERENCES);
    expect(loadMarketOverlayPreferences()).toEqual({
      signals: true,
      trades: true,
      protectiveOrders: true,
    });
  });

  it('merges older partial saved preferences with visible defaults', () => {
    localStorage.setItem(MARKET_OVERLAY_PREFERENCES_KEY, JSON.stringify({ signals: false }));

    expect(loadMarketOverlayPreferences()).toEqual({
      signals: false,
      trades: true,
      protectiveOrders: true,
    });
  });

  it('persists explicitly selected overlay defaults', () => {
    saveMarketOverlayPreferences({
      signals: false,
      trades: true,
      protectiveOrders: false,
    });

    expect(loadMarketOverlayPreferences()).toEqual({
      signals: false,
      trades: true,
      protectiveOrders: false,
    });
  });
});

describe('market view preferences', () => {
  it('uses ETH 1h with inherited default data source when no preference has been saved', () => {
    expect(loadMarketViewPreferences()).toEqual(DEFAULT_MARKET_VIEW_PREFERENCES);
    expect(loadMarketViewPreferences()).toEqual({
      symbol: 'ETH_USDT',
      timeframe: '1h',
      dataSourceId: '',
    });
  });

  it('merges partial saved market view preferences with defaults', () => {
    localStorage.setItem(MARKET_VIEW_PREFERENCES_KEY, JSON.stringify({ timeframe: '4h' }));

    expect(loadMarketViewPreferences()).toEqual({
      symbol: 'ETH_USDT',
      timeframe: '4h',
      dataSourceId: '',
    });
  });

  it('persists market view defaults', () => {
    saveMarketViewPreferences({
      symbol: 'BTC_USDT',
      timeframe: '15m',
      dataSourceId: 'source-1',
    });

    expect(loadMarketViewPreferences()).toEqual({
      symbol: 'BTC_USDT',
      timeframe: '15m',
      dataSourceId: 'source-1',
    });
  });
});
