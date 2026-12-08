import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import BotsPage from './BotsPage';
import { apiGet } from '../services/apiClient';
import { clearApiCache } from '../services/apiCache';
import { I18nProvider } from '../i18n';

vi.mock('../services/apiClient', () => ({
  apiClient: {
    delete: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
  },
  apiGet: vi.fn(),
}));

const bot = {
  id: 'bot-1',
  name: 'EMA Bot',
  description: 'Momentum test',
  mode: 'SIMULATION',
  status: 'STOPPED',
  system_prompt: '',
  persona_config: { preset_id: 'pragmatic', custom_text: '' },
  allowed_symbols: ['ETH_USDT'],
  risk_config: { max_leverage: 5, default_leverage: 2, allowed_directions: ['LONG', 'SHORT'], fee_rate: 0.0005 },
  market_config: { inherit_global: false, provider: 'ccxt', exchange: 'gate', symbol: 'ETH_USDT', timeframe: '1h' },
  resolved_market_config: { provider: 'ccxt', exchange: 'gate', symbol: 'ETH_USDT', timeframe: '1h' },
  news_config: { inherit_global: true },
  runtime_config: { openclaw_enabled: true, openclaw_command: 'openclaw', openclaw_agent_id: '' },
  active_strategy: null,
  data_source_id: 'gate-source',
  data_source: { id: 'gate-source', name: 'CCXT GATE', provider: 'ccxt', exchange: 'gate', is_default: true, enabled: true },
  paper_config: { initial_cash: 25000, currency: 'USDC', fee_rate: 0.0007 },
};

function mockApi() {
  vi.mocked(apiGet).mockImplementation(async (url: string) => {
    if (url === '/api/bots/') return [bot] as any;
    if (url === '/api/models/groups') return [] as any;
    if (url === '/api/market/sources') {
      return {
        providers: [],
        exchanges: ['gate'],
        mock_scenarios: [],
        data_sources: [{ id: 'gate-source', name: 'CCXT GATE', provider: 'ccxt', exchange: 'gate', is_default: true, enabled: true }],
      } as any;
    }
    if (url === '/api/news/profiles') return [] as any;
    if (url === '/api/adapters/eligible-live') return [] as any;
    if (url === '/api/bots/personas') {
      return {
        base_persona: 'Base trader persona',
        default: { preset_id: 'pragmatic', custom_text: '' },
        presets: [{ id: 'pragmatic', name: 'Pragmatic', description: 'Direct', prompt: 'Use evidence first.' }],
      } as any;
    }
    if (url === '/api/bots/bot-1/workspace-docs') {
      return {
        bot_id: 'bot-1',
        state_dir: '/app/data/openclaw/bots/bot-1',
        documents: [{ file_name: 'AGENTS.md', owner: 'quantagent', writable: false, exists: true, updated_at: null, summary: 'Contract' }],
      } as any;
    }
    if (url === '/api/bots/bot-1/events') return [] as any;
    if (url === '/api/bots/bot-1/strategies') return [] as any;
    if (url === '/api/bots/bot-1/performance') {
      return {
        summary: {
          total_trades: 0,
          open_trades: 0,
          closed_trades: 0,
          realized_pnl_percent: 0,
          estimated_total_pnl_percent: 0,
          win_rate: null,
          latest_prices: {},
        },
        equity_curve: [],
        trades: [],
      } as any;
    }
    throw new Error(`Unexpected GET ${url}`);
  });
}

describe('BotsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    clearApiCache();
  });

  it('keeps each Bot card to start/stop plus settings and moves details into the gear panel', async () => {
    const user = userEvent.setup();
    mockApi();

    render(<I18nProvider><BotsPage /></I18nProvider>);

    await screen.findByText('EMA Bot');
    expect(screen.getByRole('button', { name: '启动' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Bot 设置' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '交易' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /查看策略/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '日志' })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Bot 设置' }));

    await waitFor(() => expect(screen.getByRole('button', { name: '编辑 Bot' })).toBeInTheDocument());
    expect(screen.getByRole('button', { name: '交易' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '当前策略' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '日志' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'OpenClaw 工作区' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '交易' }));
    expect(await screen.findByText('估算总收益')).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(/\?{2,}/);
  });


  it('only lets Bot config choose a persona and does not edit persona prompt text there', async () => {
    const user = userEvent.setup();
    const { apiClient } = await import('../services/apiClient');
    vi.mocked(apiClient.put).mockResolvedValue({ data: { data: bot } } as any);
    mockApi();

    render(<I18nProvider><BotsPage /></I18nProvider>);

    await screen.findByText('EMA Bot');
    await user.click(screen.getByRole('button', { name: 'Bot 设置' }));

    await waitFor(() => expect(screen.getByLabelText('Bot persona')).toBeInTheDocument());
    expect(screen.queryByText('Bot-specific persona supplement')).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText('Optional Bot-specific tone or workflow notes.')).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Open persona library' })).not.toBeInTheDocument();

    await user.click(screen.getAllByRole('button').find(button => button.textContent?.includes('Save') || button.textContent?.includes('保存')) as HTMLElement);

    await waitFor(() => expect(apiClient.put).toHaveBeenCalled());
    const payload = vi.mocked(apiClient.put).mock.calls[0][1] as any;
    expect(payload.persona_config).toEqual({ preset_id: 'pragmatic', custom_text: '' });
  });

  it('saves paper account config with Bot payload', async () => {
    const user = userEvent.setup();
    const { apiClient } = await import('../services/apiClient');
    vi.mocked(apiClient.put).mockResolvedValue({ data: { data: bot } } as any);
    mockApi();

    render(<I18nProvider><BotsPage /></I18nProvider>);

    await screen.findByText('EMA Bot');
    await user.click(screen.getByRole('button', { name: 'Bot 设置' }));
    await waitFor(() => expect(screen.getByLabelText('模拟初始资金')).toBeInTheDocument());
    await user.clear(screen.getByLabelText('模拟初始资金'));
    await user.type(screen.getByLabelText('模拟初始资金'), '30000');
    await user.clear(screen.getByLabelText('模拟账户币种'));
    await user.type(screen.getByLabelText('模拟账户币种'), 'USDT');
    await user.clear(screen.getByLabelText('模拟手续费率'));
    await user.type(screen.getByLabelText('模拟手续费率'), '0.001');
    await user.click(screen.getAllByRole('button').find(button => button.textContent?.includes('Save') || button.textContent?.includes('保存')) as HTMLElement);

    await waitFor(() => expect(apiClient.put).toHaveBeenCalled());
    const payload = vi.mocked(apiClient.put).mock.calls[0][1] as any;
    expect(payload.paper_config).toEqual({ initial_cash: 30000, currency: 'USDT', fee_rate: 0.001 });
  });

  it('shows data source resolution errors on Bot cards', async () => {
    const brokenBot = { ...bot, data_source_error: 'Configured data source is disabled.' };
    vi.mocked(apiGet).mockImplementation(async (url: string) => {
      if (url === '/api/bots/') return [brokenBot] as any;
      if (url === '/api/models/groups') return [] as any;
      if (url === '/api/market/sources') return { providers: [], exchanges: [], mock_scenarios: [], data_sources: [] } as any;
      if (url === '/api/news/profiles') return [] as any;
      if (url === '/api/adapters/eligible-live') return [] as any;
      if (url === '/api/bots/personas') {
        return {
          base_persona: 'Base trader persona',
          default: { preset_id: 'pragmatic', custom_text: '' },
          presets: [{ id: 'pragmatic', name: 'Pragmatic', description: 'Direct', prompt: 'Use evidence first.' }],
        } as any;
      }
      throw new Error(`Unexpected GET ${url}`);
    });

    render(<I18nProvider><BotsPage /></I18nProvider>);

    expect(await screen.findByText('Configured data source is disabled.')).toBeInTheDocument();
    expect(screen.getByText('先修复数据源配置')).toBeInTheDocument();
  });

});
