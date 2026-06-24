import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import StrategiesPage from './StrategiesPage';
import { apiClient, apiGet } from '../services/apiClient';
import { I18nProvider } from '../i18n';

vi.mock('../services/apiClient', () => ({
  apiClient: { post: vi.fn(), delete: vi.fn() },
  apiGet: vi.fn(),
  apiErrorMessage: (error: any) => error?.message || 'Request failed',
}));

vi.mock('../components/TradingChart', () => ({
  TradingChart: () => <div data-testid="trading-chart" />,
}));

vi.mock('../components/StrategyCodeEditor', () => ({
  StrategyCodeEditor: ({ value, onChange }: { value: string; onChange: (value: string) => void }) => (
    <textarea aria-label="Python 策略源码" value={value} onChange={event => onChange(event.target.value)} />
  ),
}));

const strategy = {
  id: 'strategy-1',
  name: 'EMA Strategy',
  status: 'VALIDATED',
  is_active: false,
  source: 'manual',
  current_version_id: 'version-1',
  archived_at: null,
  created_at: null,
  updated_at: null,
  bot: { id: 'bot-1', name: 'EMA Bot', mode: 'SIMULATION' },
  latest_version: { id: 'version-1', version: '1.0.0', purpose: 'EMA', timeframe: '1h', symbols: ['ETH_USDT'], strategy_json: {}, validation_errors: [] },
  latest_backtest: null,
  backtest_matrix: [],
};

describe('StrategiesPage', () => {
  it('links strategy cards to the independent backtest page', async () => {
    vi.mocked(apiGet).mockImplementation(async (url: string) => {
      if (url === '/api/strategies/') return [strategy] as any;
      if (url === '/api/bots/') return [] as any;
      throw new Error(`Unexpected GET ${url}`);
    });

    render(<I18nProvider><MemoryRouter><StrategiesPage /></MemoryRouter></I18nProvider>);

    const link = await screen.findByRole('link', { name: /回测/ });
    expect(link).toHaveAttribute('href', '/strategies/strategy-1/backtests');
  });

  it('saving an edited strategy version does not submit backtest dataset fields', async () => {
    const user = userEvent.setup();
    vi.mocked(apiGet).mockImplementation(async (url: string) => {
      if (url === '/api/strategies/') return [strategy] as any;
      if (url === '/api/bots/') return [] as any;
      if (url === '/api/strategies/strategy-1') return { ...strategy, versions: [strategy.latest_version] } as any;
      if (url === '/api/strategies/strategy-1/source') return { ...strategy.latest_version, source_code: 'STRATEGY = object()' } as any;
      throw new Error(`Unexpected GET ${url}`);
    });
    vi.mocked(apiClient.post).mockResolvedValue({ data: { data: { strategy, backtest: null } } });

    render(<I18nProvider><MemoryRouter><StrategiesPage /></MemoryRouter></I18nProvider>);

    await user.click(await screen.findByRole('button', { name: /编辑/ }));
    await user.type(await screen.findByLabelText('Python 策略源码'), '\n# change');
    await user.click(screen.getByRole('button', { name: /保存并校验/ }));

    await waitFor(() => expect(apiClient.post).toHaveBeenCalledWith('/api/strategies/strategy-1/versions', expect.not.objectContaining({
      data_source_id: expect.anything(),
      min_candles: expect.anything(),
      timeframe: expect.anything(),
    })));
  });

  it('creates manual strategies without binding them to a Bot', async () => {
    const user = userEvent.setup();
    vi.mocked(apiGet).mockImplementation(async (url: string) => {
      if (url === '/api/strategies/') return [] as any;
      if (url === '/api/bots/') return [{ id: 'bot-1', name: 'EMA Bot' }] as any;
      throw new Error(`Unexpected GET ${url}`);
    });
    vi.mocked(apiClient.post).mockResolvedValue({ data: { data: { strategy: { ...strategy, bot: null }, backtest: null } } });

    render(<I18nProvider><MemoryRouter><StrategiesPage /></MemoryRouter></I18nProvider>);

    await user.click(await screen.findByRole('button', { name: /鏂板缓绛栫暐|New strategy|新建策略/ }));
    expect(screen.queryByLabelText(/Bot/)).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /淇濆瓨骞舵牎楠?|Save and validate|保存并校验/ }));

    await waitFor(() => expect(apiClient.post).toHaveBeenCalledWith('/api/strategies/', expect.not.objectContaining({
      bot_id: expect.anything(),
    })));
  });
});
