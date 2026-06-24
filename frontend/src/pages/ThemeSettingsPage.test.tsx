import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ThemeProvider } from '../components/ThemeProvider';
import { I18nProvider } from '../i18n';
import ThemeSettingsPage from './ThemeSettingsPage';

function renderPage() {
  return render(
    <I18nProvider>
      <ThemeProvider>
        <ThemeSettingsPage />
      </ThemeProvider>
    </I18nProvider>,
  );
}

describe('ThemeSettingsPage', () => {
  it('presents the default preset as the Nekro-inspired workbench theme', () => {
    renderPage();

    expect(screen.getByRole('button', { name: /QuantAgent Nekro/ })).toBeInTheDocument();
  });

  it('switches the visual preset to Neumorphism without changing the light and dark mode key', async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole('button', { name: /Neumorphism/ }));

    expect(localStorage.getItem('quantagent.themePreset')).toBe('neumorphism');
    expect(localStorage.getItem('quantagent.theme')).toBeNull();
    expect(document.documentElement).toHaveAttribute('data-theme-preset', 'neumorphism');
  });

  it('applies and persists custom palette colors', async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(screen.getByRole('button', { name: /^自定义$/ }));
    await user.clear(screen.getByLabelText('亮色主色'));
    await user.type(screen.getByLabelText('亮色主色'), '#123456');
    await user.clear(screen.getByLabelText('暗色主色'));
    await user.type(screen.getByLabelText('暗色主色'), '#abcdef');
    await user.click(screen.getByRole('button', { name: '应用自定义调色盘' }));

    expect(localStorage.getItem('quantagent.themePreset')).toBe('custom');
    expect(localStorage.getItem('quantagent.palette')).toContain('#123456');
    expect(localStorage.getItem('quantagent.palette')).toContain('#abcdef');
  });

  it('shows validation feedback and keeps the previous palette when custom colors are invalid', async () => {
    const user = userEvent.setup();
    localStorage.setItem('quantagent.palette', JSON.stringify({
      light: { brand: '#112233', accent: '#445566' },
      dark: { brand: '#778899', accent: '#aabbcc' },
    }));

    renderPage();

    await user.click(screen.getByRole('button', { name: /^自定义$/ }));
    await user.clear(screen.getByLabelText('亮色主色'));
    await user.type(screen.getByLabelText('亮色主色'), 'bad');
    await user.click(screen.getByRole('button', { name: '应用自定义调色盘' }));

    expect(screen.getByRole('alert')).toHaveTextContent('请输入有效的 hex 颜色');
    expect(localStorage.getItem('quantagent.palette')).toContain('#112233');
  });
});
