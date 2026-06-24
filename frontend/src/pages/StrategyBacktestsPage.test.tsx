import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router-dom';
import StrategyBacktestsPage from './StrategyBacktestsPage';
import { apiClient, apiGet } from '../services/apiClient';
import { I18nProvider } from '../i18n';

vi.mock('../services/apiClient', () => ({
  apiClient: { post: vi.fn() },
  apiGet: vi.fn(),
  apiErrorMessage: (error: any) => error?.message || 'Request failed',
}));

vi.mock('../components/TradingChart', () => ({
  TradingChart: () => <div data-testid="trading-chart" />,
}));

const strategy = {
  id: 'strategy-1',
  name: 'EMA Strategy',
  status: 'VALIDATED',
  is_active: false,
  source: 'manual',
  current_version_id: 'version-2',
  archived_at: null,
  created_at: null,
  updated_at: null,
  bot: { id: 'bot-1', name: 'EMA Bot', mode: 'SIMULATION' },
  latest_version: { id: 'version-2', version: '1.0.1', purpose: 'Current', timeframe: '1h', symbols: ['ETH_USDT'], strategy_json: {}, validation_errors: [] },
  latest_backtest: null,
  backtest_matrix: [],
  versions: [
    { id: 'version-2', version: '1.0.1', purpose: 'Current', timeframe: '1h', symbols: ['ETH_USDT'], strategy_json: {}, validation_errors: [] },
    { id: 'version-1', version: '1.0.0', purpose: 'Older', timeframe: '1h', symbols: ['ETH_USDT'], strategy_json: {}, validation_errors: [] },
  ],
};

function NavigateToSecondStrategy() {
  const navigate = useNavigate();
  return <button onClick={() => navigate('/strategies/strategy-2/backtests')}>Go second</button>;
}

describe('StrategyBacktestsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('only exposes batch backtesting and submits selected strategy version payloads', async () => {
    const user = userEvent.setup();
    vi.mocked(apiGet).mockImplementation(async (url: string) => {
      if (url === '/api/strategies/strategy-1') return strategy as any;
      if (url === '/api/data-sources') return [{ id: 'source-1', name: 'Mock', provider: 'mock', mock_scenario: 'clean_macd_long', is_default: true, enabled: true }] as any;
      if (url === '/api/strategies/strategy-1/backtests') return [] as any;
      throw new Error(`Unexpected GET ${url}`);
    });
    vi.mocked(apiClient.post).mockResolvedValue({ data: { data: { id: 'run-1', status: 'PASSED', metrics: { dataset: {} } } } });

    render(
      <I18nProvider>
        <MemoryRouter initialEntries={['/strategies/strategy-1/backtests']}>
          <NavigateToSecondStrategy />
          <Routes>
            <Route path="/strategies/:strategyId/backtests" element={<StrategyBacktestsPage />} />
          </Routes>
        </MemoryRouter>
      </I18nProvider>,
    );

    expect(await screen.findByText('EMA Strategy')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^运行回测$/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /批量回测|Batch backtest/ }));

    expect(apiClient.post).toHaveBeenCalledWith('/api/strategies/strategy-1/backtests', expect.objectContaining({
      version_id: 'version-2',
      data_source_id: 'source-1',
      symbol: 'ETH_USDT',
    }));
  });

  it('resets version selection when navigating to another strategy in the same page instance', async () => {
    const strategyTwo = {
      ...strategy,
      id: 'strategy-2',
      name: 'MACD Strategy',
      current_version_id: 'version-b',
      latest_version: { ...strategy.latest_version, id: 'version-b', version: '2.0.0' },
      versions: [
        { ...strategy.versions[0], id: 'version-b', version: '2.0.0' },
      ],
    };
    vi.mocked(apiGet).mockImplementation(async (url: string) => {
      if (url === '/api/strategies/strategy-1') return strategy as any;
      if (url === '/api/strategies/strategy-2') return strategyTwo as any;
      if (url === '/api/data-sources') return [{ id: 'source-1', name: 'Mock', provider: 'mock', mock_scenario: 'clean_macd_long', is_default: true, enabled: true }] as any;
      if (url.endsWith('/backtests')) return [] as any;
      throw new Error(`Unexpected GET ${url}`);
    });
    vi.mocked(apiClient.post).mockResolvedValue({ data: { data: { id: 'run-1', status: 'PASSED', metrics: { dataset: {} } } } });

    render(
      <I18nProvider>
        <MemoryRouter initialEntries={['/strategies/strategy-1/backtests']}>
          <NavigateToSecondStrategy />
          <Routes>
            <Route path="/strategies/:strategyId/backtests" element={<StrategyBacktestsPage />} />
          </Routes>
        </MemoryRouter>
      </I18nProvider>,
    );

    expect(await screen.findByText('EMA Strategy')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Go second' }));

    expect(await screen.findByText('MACD Strategy')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /批量回测|Batch backtest/ }));

    expect(apiClient.post).toHaveBeenLastCalledWith('/api/strategies/strategy-2/backtests', expect.objectContaining({
      version_id: 'version-b',
    }));
  });

  it('can run selected timeframe backtests as a batch for comparison', async () => {
    const user = userEvent.setup();
    vi.mocked(apiGet).mockImplementation(async (url: string) => {
      if (url === '/api/strategies/strategy-1') return strategy as any;
      if (url === '/api/data-sources') return [{ id: 'source-1', name: 'Mock', provider: 'mock', mock_scenario: 'clean_macd_long', is_default: true, enabled: true }] as any;
      if (url === '/api/strategies/strategy-1/backtests') return [] as any;
      throw new Error(`Unexpected GET ${url}`);
    });
    vi.mocked(apiClient.post).mockResolvedValue({ data: { data: { id: 'run-1', status: 'PASSED', metrics: { dataset: {} } } } });

    render(
      <I18nProvider>
        <MemoryRouter initialEntries={['/strategies/strategy-1/backtests']}>
          <Routes>
            <Route path="/strategies/:strategyId/backtests" element={<StrategyBacktestsPage />} />
          </Routes>
        </MemoryRouter>
      </I18nProvider>,
    );

    expect(await screen.findByText('EMA Strategy')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /批量回测|Batch backtest/ }));

    expect(apiClient.post).toHaveBeenCalledWith('/api/strategies/strategy-1/backtests', expect.objectContaining({ timeframe: '5m' }));
    expect(apiClient.post).toHaveBeenCalledWith('/api/strategies/strategy-1/backtests', expect.objectContaining({ timeframe: '15m' }));
    expect(apiClient.post).toHaveBeenCalledWith('/api/strategies/strategy-1/backtests', expect.objectContaining({ timeframe: '1d' }));
  });

  it('deduplicates identical backtest matrix rows from repeated runs', async () => {
    const duplicateDataset = {
      data_source_id: 'source-1',
      data_source_name: 'Mock',
      symbol: 'ETH_USDT',
      timeframe: '1h',
      data_start: '2026-05-01T00:00:00Z',
      data_end: '2026-05-08T00:00:00Z',
      actual_candles: 168,
    };
    const duplicatedRuns = [
      {
        id: 'run-newer',
        strategy_version_id: 'version-2',
        strategy_version: strategy.latest_version,
        status: 'PASSED',
        reason: null,
        total_return: 0.12,
        max_drawdown: -0.03,
        trade_count: 4,
        win_rate: 0.5,
        risk_violations: 0,
        dataset: duplicateDataset,
        metrics: { dataset: duplicateDataset, net_return: 0.12 },
        created_at: '2026-05-10T00:00:00Z',
      },
      {
        id: 'run-older',
        strategy_version_id: 'version-2',
        strategy_version: strategy.latest_version,
        status: 'PASSED',
        reason: null,
        total_return: 0.12,
        max_drawdown: -0.03,
        trade_count: 4,
        win_rate: 0.5,
        risk_violations: 0,
        dataset: duplicateDataset,
        metrics: { dataset: duplicateDataset, net_return: 0.12 },
        created_at: '2026-05-09T00:00:00Z',
      },
    ];
    vi.mocked(apiGet).mockImplementation(async (url: string) => {
      if (url === '/api/strategies/strategy-1') return strategy as any;
      if (url === '/api/data-sources') return [{ id: 'source-1', name: 'Mock', provider: 'mock', mock_scenario: 'clean_macd_long', is_default: true, enabled: true }] as any;
      if (url === '/api/strategies/strategy-1/backtests') return duplicatedRuns as any;
      throw new Error(`Unexpected GET ${url}`);
    });

    render(
      <I18nProvider>
        <MemoryRouter initialEntries={['/strategies/strategy-1/backtests']}>
          <Routes>
            <Route path="/strategies/:strategyId/backtests" element={<StrategyBacktestsPage />} />
          </Routes>
        </MemoryRouter>
      </I18nProvider>,
    );

    expect(await screen.findByText('EMA Strategy')).toBeInTheDocument();
    const matrix = screen.getByRole('table');

    expect(within(matrix).getAllByRole('button', { name: /图表|Chart/ })).toHaveLength(1);
    expect(within(matrix).getAllByText('ETH_USDT')).toHaveLength(1);
  });
});
