import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import UserPreferencesPage from './UserPreferencesPage';
import { apiClient, apiGet } from '../services/apiClient';
import { loadMarketOverlayPreferences, loadMarketViewPreferences } from '../services/userPreferences';
import { I18nProvider } from '../i18n';

vi.mock('../services/apiClient', () => ({
  apiClient: { put: vi.fn() },
  apiGet: vi.fn(),
}));

describe('UserPreferencesPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
  });

  it('persists chart overlay, market view, and display timezone defaults', async () => {
    const user = userEvent.setup();
    vi.mocked(apiGet).mockImplementation(async (url: string) => {
      if (url === '/api/data-sources') return [] as any;
      if (url === '/api/sys/config/display') {
        return {
          display_timezone: 'Asia/Shanghai',
          timezone_options: ['Asia/Shanghai', 'UTC'],
        } as any;
      }
      throw new Error(`Unexpected GET ${url}`);
    });
    vi.mocked(apiClient.put).mockResolvedValue({ data: { status: 'success', data: { display_timezone: 'UTC' } } });

    render(
      <I18nProvider>
        <MemoryRouter>
          <UserPreferencesPage />
        </MemoryRouter>
      </I18nProvider>,
    );

    expect(screen.getByLabelText('显示交易信号')).toBeChecked();
    expect(screen.getByLabelText('显示实际成交')).toBeChecked();

    await user.click(screen.getByLabelText('显示交易信号'));
    await user.selectOptions(screen.getByLabelText('默认周期'), '4h');
    await user.selectOptions(await screen.findByLabelText('显示时区'), 'UTC');
    await user.selectOptions(screen.getByLabelText('界面语言'), 'ja-JP');
    await user.click(screen.getByRole('button', { name: /設定を保存|保存偏好/ }));

    expect(loadMarketOverlayPreferences().signals).toBe(false);
    expect(loadMarketViewPreferences().timeframe).toBe('4h');
    expect(localStorage.getItem('quantagent.locale')).toBe('ja-JP');
    expect(apiClient.put).toHaveBeenCalledWith('/api/sys/config/display', { display_timezone: 'UTC' });
    expect(screen.getByText('ユーザー設定を保存しました。')).toBeInTheDocument();
  });
});
