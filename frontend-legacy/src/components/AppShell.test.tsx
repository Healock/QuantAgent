import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { ThemeProvider } from './ThemeProvider';
import { AppShell } from './AppShell';
import { I18nProvider } from '../i18n';

function renderShell(path = '/') {
  return render(
    <I18nProvider>
      <ThemeProvider>
        <MemoryRouter initialEntries={[path]}>
          <AppShell><div>page content</div></AppShell>
        </MemoryRouter>
      </ThemeProvider>
    </I18nProvider>,
  );
}

describe('AppShell', () => {
  it('toggles navigation visibility through the tablet menu control', async () => {
    const user = userEvent.setup();
    renderShell();

    const navigation = screen.getByRole('navigation', { name: '主导航' });
    expect(navigation).toHaveAttribute('data-open', 'false');

    await user.click(screen.getByRole('button', { name: '打开导航菜单' }));
    expect(navigation).toHaveAttribute('data-open', 'true');

    await user.click(screen.getByRole('link', { name: '实时行情' }));
    expect(navigation).toHaveAttribute('data-open', 'false');
  });

  it('shows personas as a Bot Management subpage', () => {
    renderShell('/bots/personas');

    expect(screen.getByRole('button', { name: /机器人管理/ })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /人格配置/ })).toHaveAttribute('href', '/bots/personas');
  });

  it('exposes the MUI palette settings route from the shell', () => {
    renderShell('/settings/theme');

    expect(screen.getByRole('link', { name: /调色盘/ })).toHaveAttribute('href', '/settings/theme');
    expect(screen.getByRole('button', { name: /打开调色盘/ })).toBeInTheDocument();
    expect(screen.getByRole('navigation', { name: '主导航' })).toHaveClass('MuiDrawer-root');
  });

  it('persists a manual language selection from the shell', async () => {
    const user = userEvent.setup();
    renderShell();

    await user.selectOptions(screen.getAllByLabelText('界面语言')[0], 'en-US');

    expect(localStorage.getItem('quantagent.locale')).toBe('en-US');
    expect(screen.getByRole('navigation', { name: 'Main navigation' })).toBeInTheDocument();
  });
});
