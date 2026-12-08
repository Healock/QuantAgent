import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import userEvent from '@testing-library/user-event';
import ConversationPage from './ConversationPage';
import { apiClient, apiGet } from '../services/apiClient';
import { I18nProvider, LOCALE_STORAGE_KEY } from '../i18n';

function renderConversation() {
  return render(
    <I18nProvider>
      <MemoryRouter initialEntries={['/conversation?bot=bot-1']}>
        <ConversationPage />
      </MemoryRouter>
    </I18nProvider>,
  );
}

vi.mock('../services/apiClient', () => ({
  apiClient: { post: vi.fn() },
  apiGet: vi.fn(),
  apiErrorMessage: (error: any) => error?.message || 'Request failed',
}));

const bot = {
  id: 'bot-1',
  name: 'Evidence Bot',
  status: 'RUNNING',
  mode: 'SIMULATION',
  runtime_config: { openclaw_enabled: true },
  allowed_symbols: ['ETH_USDT'],
  resolved_market_config: { provider: 'ccxt', exchange: 'gate', symbol: 'ETH_USDT', timeframe: '1h' },
};

describe('ConversationPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
  });

  it('keeps only primary strategy actions in the conversation toolbar for ccxt bots', async () => {
    window.localStorage.setItem(LOCALE_STORAGE_KEY, 'en-US');
    vi.mocked(apiGet).mockImplementation(async (url: string) => {
      if (url === '/api/bots/') return [bot] as any;
      if (url === '/api/bots/bot-1/conversation') {
        return {
          bot,
          messages: [],
          openclaw: { state_dir: '/tmp', exists: true, sessions_dir_exists: false, transcripts: [], errors: [] },
        } as any;
      }
      throw new Error(`Unexpected GET ${url}`);
    });

    renderConversation();

    expect(await screen.findByRole('button', { name: /Generate strategy/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Revise strategy/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Run backtest/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Market context/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /News context/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Paper account/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Validate candidate/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Advance Mock/i })).not.toBeInTheDocument();
  });

  it('shows the Mock advance action only for mock market bots', async () => {
    window.localStorage.setItem(LOCALE_STORAGE_KEY, 'en-US');
    const mockBot = {
      ...bot,
      resolved_market_config: { provider: 'mock', scenario: 'clean_macd_long', symbol: 'ETH_USDT', timeframe: '1h' },
    };
    vi.mocked(apiGet).mockImplementation(async (url: string) => {
      if (url === '/api/bots/') return [mockBot] as any;
      if (url === '/api/bots/bot-1/conversation') {
        return {
          bot: mockBot,
          messages: [],
          openclaw: { state_dir: '/tmp', exists: true, sessions_dir_exists: false, transcripts: [], errors: [] },
        } as any;
      }
      throw new Error(`Unexpected GET ${url}`);
    });

    renderConversation();

    expect(await screen.findByRole('button', { name: /Advance Mock \+50/i })).toBeInTheDocument();
  });

  it('renders market evidence summaries in the conversation stream', async () => {
    vi.mocked(apiGet).mockImplementation(async (url: string) => {
      if (url === '/api/bots/') return [bot] as any;
      if (url === '/api/bots/bot-1/conversation') {
        return {
          bot,
          messages: [
            {
              id: 'msg-1',
              event_type: 'bot_context_prepared',
              role: 'system',
              text: 'QuantAgent prepared evidence for this request.',
              created_at: '2026-05-26T18:09:14Z',
              payload: {
                evidence_summary: {
                  market: {
                    provider: 'ccxt',
                    exchange: 'gate',
                    symbol: 'ETH_USDT',
                    timeframe: '1h',
                    window_candles: 20,
                    window_start: '2026-05-25T14:00:00',
                    window_end: '2026-05-26T09:00:00',
                    latest_close: 2071.08,
                    close_change_pct: -1.555281,
                  },
                },
              },
            },
          ],
          openclaw: { state_dir: '/tmp', exists: true, sessions_dir_exists: false, transcripts: [], errors: [] },
        } as any;
      }
      throw new Error(`Unexpected GET ${url}`);
    });

    renderConversation();

    expect(await screen.findByText('Evidence')).toBeInTheDocument();
    expect(screen.getByText(/ETH_USDT 1h/)).toBeInTheDocument();
    expect(screen.getByText(/2071.08/)).toBeInTheDocument();
    expect(screen.getByText(/gate/)).toBeInTheDocument();
  });

  it('does not render prepared evidence inside the user message bubble', async () => {
    vi.mocked(apiGet).mockImplementation(async (url: string) => {
      if (url === '/api/bots/') return [bot] as any;
      if (url === '/api/bots/bot-1/conversation') {
        return {
          bot,
          messages: [
            {
              id: 'msg-user',
              event_type: 'chat_user_message',
              role: 'user',
              text: '帮我看看BTC昨天晚上的行情，据说有点激烈？',
              created_at: '2026-05-26T21:15:20Z',
              payload: {
                evidence: {
                  context_summary: {
                    market: {
                      provider: 'ccxt',
                      exchange: 'gate',
                      symbol: 'ETH_USDT',
                      timeframe: '1h',
                      window_candles: 20,
                      window_start: '2026-05-25T14:00:00',
                      window_end: '2026-05-26T09:00:00',
                      latest_close: 2071.08,
                      close_change_pct: -1.555281,
                    },
                  },
                },
              },
            },
            {
              id: 'msg-context',
              event_type: 'bot_context_prepared',
              role: 'system',
              text: 'QuantAgent prepared evidence for this request.',
              created_at: '2026-05-26T21:15:21Z',
              payload: {
                evidence_summary: {
                  market: {
                    provider: 'ccxt',
                    exchange: 'gate',
                    symbol: 'ETH_USDT',
                    timeframe: '1h',
                    window_candles: 20,
                    window_start: '2026-05-25T14:00:00',
                    window_end: '2026-05-26T09:00:00',
                    latest_close: 2071.08,
                    close_change_pct: -1.555281,
                  },
                },
              },
            },
          ],
          openclaw: { state_dir: '/tmp', exists: true, sessions_dir_exists: false, transcripts: [], errors: [] },
        } as any;
      }
      throw new Error(`Unexpected GET ${url}`);
    });

    renderConversation();

    expect(await screen.findByText('帮我看看BTC昨天晚上的行情，据说有点激烈？')).toBeInTheDocument();
    expect(screen.getAllByText('Evidence')).toHaveLength(1);
  });
  it('prevents duplicate chat submissions while a send is in flight', async () => {
    const user = userEvent.setup();
    let resolvePost: (() => void) | null = null;
    vi.mocked(apiClient.post).mockReturnValue(new Promise(resolve => {
      resolvePost = () => resolve({ data: {} });
    }) as any);
    vi.mocked(apiGet).mockImplementation(async (url: string) => {
      if (url === '/api/bots/') return [bot] as any;
      if (url === '/api/bots/bot-1/conversation') {
        return {
          bot,
          messages: [],
          openclaw: { state_dir: '/tmp', exists: true, sessions_dir_exists: false, transcripts: [], errors: [] },
        } as any;
      }
      throw new Error(`Unexpected GET ${url}`);
    });

    renderConversation();

    const input = await screen.findByRole('textbox');
    await user.type(input, 'hello');
    const sendButton = screen.getByRole('button', { name: '发送' });
    await user.click(sendButton);
    await user.click(sendButton);

    expect(apiClient.post).toHaveBeenCalledTimes(1);
    resolvePost?.();
  });
});
