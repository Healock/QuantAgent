export type MarketOverlayPreferences = {
  signals: boolean;
  trades: boolean;
  protectiveOrders: boolean;
};

export type MarketViewPreferences = {
  symbol: string;
  timeframe: string;
  dataSourceId: string;
};

export const MARKET_OVERLAY_PREFERENCES_KEY = 'quantagent.preferences.market.overlays';
export const MARKET_VIEW_PREFERENCES_KEY = 'quantagent.preferences.market.view';

export const DEFAULT_MARKET_OVERLAY_PREFERENCES: MarketOverlayPreferences = {
  signals: true,
  trades: true,
  protectiveOrders: true,
};

export const DEFAULT_MARKET_VIEW_PREFERENCES: MarketViewPreferences = {
  symbol: 'ETH_USDT',
  timeframe: '1h',
  dataSourceId: '',
};

export function loadMarketOverlayPreferences(): MarketOverlayPreferences {
  try {
    const raw = window.localStorage.getItem(MARKET_OVERLAY_PREFERENCES_KEY);
    if (!raw) return { ...DEFAULT_MARKET_OVERLAY_PREFERENCES };
    const stored = JSON.parse(raw) as Partial<MarketOverlayPreferences>;
    return {
      signals: typeof stored.signals === 'boolean' ? stored.signals : true,
      trades: typeof stored.trades === 'boolean' ? stored.trades : true,
      protectiveOrders: typeof stored.protectiveOrders === 'boolean' ? stored.protectiveOrders : true,
    };
  } catch {
    return { ...DEFAULT_MARKET_OVERLAY_PREFERENCES };
  }
}

export function saveMarketOverlayPreferences(preferences: MarketOverlayPreferences): void {
  window.localStorage.setItem(MARKET_OVERLAY_PREFERENCES_KEY, JSON.stringify(preferences));
}

export function loadMarketViewPreferences(): MarketViewPreferences {
  try {
    const raw = window.localStorage.getItem(MARKET_VIEW_PREFERENCES_KEY);
    if (!raw) return { ...DEFAULT_MARKET_VIEW_PREFERENCES };
    const stored = JSON.parse(raw) as Partial<MarketViewPreferences>;
    return {
      symbol: typeof stored.symbol === 'string' && stored.symbol ? stored.symbol : DEFAULT_MARKET_VIEW_PREFERENCES.symbol,
      timeframe: typeof stored.timeframe === 'string' && stored.timeframe ? stored.timeframe : DEFAULT_MARKET_VIEW_PREFERENCES.timeframe,
      dataSourceId: typeof stored.dataSourceId === 'string' ? stored.dataSourceId : DEFAULT_MARKET_VIEW_PREFERENCES.dataSourceId,
    };
  } catch {
    return { ...DEFAULT_MARKET_VIEW_PREFERENCES };
  }
}

export function saveMarketViewPreferences(preferences: MarketViewPreferences): void {
  window.localStorage.setItem(MARKET_VIEW_PREFERENCES_KEY, JSON.stringify(preferences));
}
