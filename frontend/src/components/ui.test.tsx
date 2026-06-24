import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ThemeProvider } from './ThemeProvider';
import { ActionButton, DataTable, EmptyState, FeedbackBanner, MetricCard, Modal, SecretField } from './ui';
import { I18nProvider } from '../i18n';

function renderWithI18n(ui: React.ReactElement) {
  return render(<I18nProvider>{ui}</I18nProvider>);
}

describe('shared UI components', () => {
  it('renders feedback with an explicit severity', () => {
    renderWithI18n(<FeedbackBanner tone="danger">数据加载失败</FeedbackBanner>);

    expect(screen.getByRole('alert')).toHaveClass('qc-feedback--danger');
  });

  it('closes a modal from its close control', async () => {
    const user = userEvent.setup();
    let closed = false;
    renderWithI18n(
      <Modal title="配置" onClose={() => { closed = true; }}>
        内容
      </Modal>,
    );

    await user.click(screen.getByRole('button', { name: '关闭' }));
    expect(closed).toBe(true);
  });

  it('renders compact data and empty states through shared presentation components', () => {
    const { rerender } = renderWithI18n(
      <>
        <MetricCard label="PnL" value="+4.20%" tone="success" />
        <ActionButton tone="danger">Stop live trade</ActionButton>
        <DataTable
          columns={[{ key: 'symbol', header: 'Symbol', render: row => row.symbol }]}
          rows={[{ id: 'eth', symbol: 'ETH_USDT' }]}
        />
      </>,
    );

    expect(screen.getByText('+4.20%')).toHaveClass('qc-success');
    expect(screen.getByRole('button', { name: 'Stop live trade' })).toHaveClass('qc-btn-danger');
    expect(screen.getByRole('cell', { name: 'ETH_USDT' })).toBeInTheDocument();

    rerender(<EmptyState>No result</EmptyState>);
    expect(screen.getByText('No result')).toHaveClass('qc-empty');
  });

  it('keeps secrets concealed until explicitly revealed', async () => {
    const user = userEvent.setup();
    renderWithI18n(<SecretField value="runtime-key" ariaLabel="API key" />);

    expect(screen.getByLabelText('API key')).toHaveAttribute('type', 'password');
    await user.click(screen.getByRole('button', { name: '显示密钥' }));
    expect(screen.getByLabelText('API key')).toHaveAttribute('type', 'text');
  });

  it('renders table empty and error states while the initial dark theme is active', () => {
    renderWithI18n(
      <ThemeProvider>
        <FeedbackBanner tone="danger">Load failed</FeedbackBanner>
        <DataTable columns={[{ key: 'name', header: 'Name', render: row => row.name }]} rows={[]} empty="No rows" />
      </ThemeProvider>,
    );

    expect(document.documentElement).toHaveAttribute('data-theme', 'dark');
    expect(screen.getByRole('alert')).toHaveClass('qc-feedback--danger');
    expect(screen.getByText('No rows')).toHaveClass('qc-empty');
  });

  it('renders shared primitives through MUI component classes', () => {
    renderWithI18n(
      <ThemeProvider>
        <ActionButton tone="success">Start</ActionButton>
        <Modal title="Dialog" onClose={() => undefined}>
          Body
        </Modal>
        <DataTable columns={[{ key: 'name', header: 'Name', render: row => row.name }]} rows={[{ name: 'Alpha' }]} />
      </ThemeProvider>,
    );

    expect(screen.getByRole('button', { name: 'Start' })).toHaveClass('MuiButton-root');
    expect(screen.getByRole('dialog', { name: 'Dialog' })).toHaveClass('MuiDialog-paper');
    expect(screen.getByRole('table')).toHaveClass('MuiTable-root');
  });
});
