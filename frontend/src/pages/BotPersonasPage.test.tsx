import { render, screen } from '@testing-library/react';
import BotPersonasPage from './BotPersonasPage';
import { apiGet } from '../services/apiClient';
import { I18nProvider } from '../i18n';

vi.mock('../services/apiClient', () => ({
  apiClient: {
    put: vi.fn(),
  },
  apiErrorMessage: (error: any) => error?.message || 'Request failed',
  apiGet: vi.fn(),
}));

describe('BotPersonasPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('manages the persona library without selecting a Bot or showing workspace docs', async () => {
    vi.mocked(apiGet).mockImplementation(async (url: string) => {
      if (url === '/api/bots/personas') {
        return {
          base_persona: 'Base trader persona',
          default: { preset_id: 'pragmatic', custom_text: '' },
          presets: [
            {
              id: 'pragmatic',
              name: 'Pragmatic',
              description: 'Direct evidence first',
              prompt: 'Use evidence first.',
            },
          ],
        } as any;
      }
      throw new Error(`Unexpected GET ${url}`);
    });

    render(<I18nProvider><BotPersonasPage /></I18nProvider>);

    expect(await screen.findByText('Pragmatic')).toBeInTheDocument();
    expect(screen.getByText('Base trader persona')).toBeInTheDocument();
    expect(document.querySelector('.qc-persona-page')).toBeTruthy();
    expect(document.querySelector('.qc-base-persona-card')).toBeTruthy();
    expect(document.querySelector('.qc-persona-editor-layout')).toBeTruthy();
    expect(screen.queryByLabelText('Bot')).not.toBeInTheDocument();
    expect(screen.queryByText(/OpenClaw Workspace/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Sync/i })).not.toBeInTheDocument();
    expect(apiGet).toHaveBeenCalledTimes(1);
    expect(apiGet).toHaveBeenCalledWith('/api/bots/personas');
  });
});
