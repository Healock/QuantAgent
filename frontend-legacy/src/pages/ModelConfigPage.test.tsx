import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ModelConfigPage from './ModelConfigPage';
import { apiGet } from '../services/apiClient';
import { I18nProvider } from '../i18n';

vi.mock('../services/apiClient', () => ({
  apiClient: {
    post: vi.fn(),
    put: vi.fn(),
  },
  apiErrorMessage: (error: any) => error?.message || 'Request failed',
  apiGet: vi.fn(),
}));

vi.mock('../services/apiCache', () => ({
  cacheTtl: { config: 1 },
  cachedRequest: (_key: string, loader: () => Promise<unknown>) => loader(),
  invalidateCachePrefix: vi.fn(),
}));

describe('ModelConfigPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('uses searchable text inputs for fallback model names', async () => {
    const user = userEvent.setup();
    vi.mocked(apiGet).mockImplementation(async (url: string) => {
      if (url === '/api/models/providers') {
        return [
          {
            id: 'google-provider',
            name: 'google',
            base_url: 'https://generativelanguage.googleapis.com/v1beta',
            api_key_masked: 'sk-***',
            has_api_key: true,
            description: 'Google',
            last_models: ['gemini-3.5-flash', 'gemini-3.1-pro-preview'],
          },
          {
            id: 'fallback-provider',
            name: 'laozhang',
            base_url: 'https://api.example.test/v1',
            api_key_masked: 'sk-***',
            has_api_key: true,
            description: 'Fallback',
            last_models: ['gemini-3.5-flash'],
          },
        ] as any;
      }
      if (url === '/api/models/scenes') {
        return [
          {
            id: 'real-time-scene',
            name: 'real_time_analysis',
            description: 'Realtime analysis',
            is_builtin: true,
          },
        ] as any;
      }
      if (url === '/api/models/groups') return [] as any;
      throw new Error(`Unexpected GET ${url}`);
    });

    render(<I18nProvider><ModelConfigPage /></I18nProvider>);

    await user.click(await screen.findByRole('button', { name: /模型组/ }));

    const fallbackInput = (await screen.findAllByPlaceholderText('选择或输入兜底模型'))[0];
    expect(fallbackInput).toHaveAttribute('list');

    await user.type(fallbackInput, 'custom-model');
    expect(fallbackInput).toHaveValue('custom-model');
  });

  it('can copy the primary model name into a fallback row', async () => {
    const user = userEvent.setup();
    vi.mocked(apiGet).mockImplementation(async (url: string) => {
      if (url === '/api/models/providers') {
        return [
          {
            id: 'google-provider',
            name: 'google',
            base_url: 'https://generativelanguage.googleapis.com/v1beta',
            api_key_masked: 'sk-***',
            has_api_key: true,
            description: 'Google',
            last_models: ['gemini-3.5-flash', 'gemini-3.1-pro-preview'],
          },
          {
            id: 'fallback-provider',
            name: 'laozhang',
            base_url: 'https://api.example.test/v1',
            api_key_masked: 'sk-***',
            has_api_key: true,
            description: 'Fallback',
            last_models: ['gemini-3.5-flash'],
          },
        ] as any;
      }
      if (url === '/api/models/scenes') {
        return [
          {
            id: 'real-time-scene',
            name: 'real_time_analysis',
            description: 'Realtime analysis',
            is_builtin: true,
          },
        ] as any;
      }
      if (url === '/api/models/groups') return [] as any;
      throw new Error(`Unexpected GET ${url}`);
    });

    render(<I18nProvider><ModelConfigPage /></I18nProvider>);

    await user.click((await screen.findAllByRole('button'))[4]);
    await user.selectOptions(screen.getAllByRole('combobox')[1], 'gemini-3.5-flash');
    await user.click((await screen.findAllByRole('button', { name: '同主模型' }))[0]);

    const fallbackInput = (await screen.findAllByPlaceholderText('选择或输入兜底模型'))[0];
    expect(fallbackInput).toHaveValue('gemini-3.5-flash');
  });

  it('does not crash when Vite dev returns the SPA shell for API routes', async () => {
    vi.mocked(apiGet).mockResolvedValue('<!DOCTYPE html>' as any);

    render(<I18nProvider><ModelConfigPage /></I18nProvider>);

    await waitFor(() => expect(apiGet).toHaveBeenCalledTimes(3));
    expect(screen.getByText('AI 模型管理')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '模型组' })).toBeInTheDocument();
  });
});
