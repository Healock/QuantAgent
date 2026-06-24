import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ThemeProvider, ThemeToggle, useTheme } from './ThemeProvider';
import { I18nProvider } from '../i18n';

function ThemeProbe() {
  const theme = useTheme();
  return (
    <div>
      <span data-testid="mode">{theme.theme}</span>
      <span data-testid="preset">{theme.preset}</span>
      <button type="button" onClick={() => theme.setPreset('neumorphism')}>set neumorphism</button>
      <button type="button" onClick={() => theme.setPalette({
        light: { brand: '#112233', accent: '#445566' },
        dark: { brand: '#778899', accent: '#aabbcc' },
      })}
      >
        set palette
      </button>
      <button type="button" onClick={() => theme.setPalette({
        light: { brand: 'not-a-color', accent: '#445566' },
        dark: { brand: '#778899', accent: '#aabbcc' },
      })}
      >
        set invalid palette
      </button>
    </div>
  );
}

function renderToggle() {
  return render(
    <I18nProvider>
      <ThemeProvider><ThemeToggle /></ThemeProvider>
    </I18nProvider>,
  );
}

describe('ThemeProvider', () => {
  it('uses the system preference when no stored preference exists', () => {
    renderToggle();

    expect(document.documentElement).toHaveAttribute('data-theme', 'dark');
    expect(screen.getByRole('button', { name: '切换到亮色主题' })).toBeInTheDocument();
  });

  it('persists a manual theme selection', async () => {
    const user = userEvent.setup();
    renderToggle();

    await user.click(screen.getByRole('button', { name: '切换到亮色主题' }));

    expect(document.documentElement).toHaveAttribute('data-theme', 'light');
    expect(localStorage.getItem('quantagent.theme')).toBe('light');
  });

  it('restores a stored selection before consulting system preference', () => {
    localStorage.setItem('quantagent.theme', 'light');

    renderToggle();

    expect(document.documentElement).toHaveAttribute('data-theme', 'light');
  });

  it('defaults to the QuantAgent MUI preset and exposes it on the root element', () => {
    render(
      <I18nProvider>
        <ThemeProvider><ThemeProbe /></ThemeProvider>
      </I18nProvider>,
    );

    expect(screen.getByTestId('preset')).toHaveTextContent('quantagent');
    expect(document.documentElement).toHaveAttribute('data-theme-preset', 'quantagent');
    expect(document.documentElement.style.getPropertyValue('--qa-brand')).toBeTruthy();
  });

  it('uses Nekro-style defaults instead of neumorphic defaults for the QuantAgent preset', () => {
    render(
      <I18nProvider>
        <ThemeProvider><ThemeProbe /></ThemeProvider>
      </I18nProvider>,
    );

    expect(document.documentElement).toHaveAttribute('data-theme-preset', 'quantagent');
    expect(document.documentElement.style.getPropertyValue('--qa-brand')).toBe('#e05252');
    expect(document.documentElement.style.getPropertyValue('--qa-accent')).toBe('#a07be0');
    expect(document.documentElement.style.getPropertyValue('--neu-shadow')).not.toContain('-8px -8px');
  });

  it('persists the selected visual preset separately from light and dark mode', async () => {
    const user = userEvent.setup();
    render(
      <I18nProvider>
        <ThemeProvider><ThemeProbe /></ThemeProvider>
      </I18nProvider>,
    );

    await user.click(screen.getByRole('button', { name: 'set neumorphism' }));

    expect(screen.getByTestId('preset')).toHaveTextContent('neumorphism');
    expect(document.documentElement).toHaveAttribute('data-theme-preset', 'neumorphism');
    expect(localStorage.getItem('quantagent.themePreset')).toBe('neumorphism');
  });

  it('persists valid custom palette values and rejects invalid hex colors', async () => {
    const user = userEvent.setup();
    render(
      <I18nProvider>
        <ThemeProvider><ThemeProbe /></ThemeProvider>
      </I18nProvider>,
    );

    await user.click(screen.getByRole('button', { name: 'set palette' }));
    expect(localStorage.getItem('quantagent.palette')).toContain('#112233');
    expect(document.documentElement.style.getPropertyValue('--qa-brand')).toBe('#778899');

    await user.click(screen.getByRole('button', { name: 'set invalid palette' }));
    expect(localStorage.getItem('quantagent.palette')).toContain('#112233');
    expect(document.documentElement.style.getPropertyValue('--qa-brand')).toBe('#778899');
  });
});
