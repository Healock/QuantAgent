import { render, screen } from '@testing-library/react';
import LogsPage from './LogsPage';
import { apiGet } from '../services/apiClient';
import { I18nProvider } from '../i18n';

vi.mock('../services/apiClient', () => ({
  apiGet: vi.fn(),
}));

vi.mock('../services/apiCache', async () => {
  const actual = await vi.importActual<typeof import('../services/apiCache')>('../services/apiCache');
  return {
    ...actual,
    cachedRequest: vi.fn((_key: string, loader: () => Promise<unknown>) => loader()),
    setCachedData: vi.fn(),
  };
});

class MockWebSocket {
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;

  constructor() {
    setTimeout(() => this.onopen?.(), 0);
  }

  close() {
    this.onclose?.();
  }
}

describe('LogsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.stubGlobal('WebSocket', MockWebSocket);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('renders a dense log console with summary and level badges', async () => {
    vi.mocked(apiGet).mockResolvedValue([
      { time: '2026-05-28 06:10:00', level: 'INFO', module: 'quantagent.engine', msg: 'Engine started.' },
      { time: '2026-05-28 06:10:01', level: 'ERROR', module: 'news', msg: 'News source failed.', traceback: 'Traceback line' },
    ] as any);

    render(<I18nProvider><LogsPage /></I18nProvider>);

    expect(await screen.findByText('Engine started.')).toBeInTheDocument();
    expect(screen.getByText('News source failed.')).toBeInTheDocument();
    expect(document.querySelector('.qa-logs-summary')).toBeTruthy();
    expect(document.querySelector('.qa-log-console')).toBeTruthy();
    expect(document.querySelector('.qa-log-row--error')).toBeTruthy();
    expect(screen.getAllByText('ERROR').length).toBeGreaterThanOrEqual(1);
  });
});
