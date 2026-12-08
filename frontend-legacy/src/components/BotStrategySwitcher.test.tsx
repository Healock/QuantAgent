import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { BotStrategySwitcher } from './BotStrategySwitcher';
import { I18nProvider } from '../i18n';

describe('BotStrategySwitcher', () => {
  it('shows current strategy versions and permits selecting only passed alternatives', async () => {
    const user = userEvent.setup();
    let selected = '';
    render(
      <I18nProvider>
        <BotStrategySwitcher
          strategies={[
            { id: 'active', name: 'EMA', status: 'ACTIVE_SIMULATION', is_active: true, latest_version: { version: '2.0.0' }, latest_backtest: { status: 'PASSED' } },
            { id: 'passed', name: 'MACD', status: 'VALIDATED', is_active: false, latest_version: { version: '1.0.0' }, latest_backtest: { status: 'PASSED' } },
            { id: 'failed', name: 'RSI', status: 'NEEDS_REVISION', is_active: false, latest_version: { version: '1.0.0' }, latest_backtest: { status: 'FAILED' } },
          ]}
          onSelect={id => { selected = id; }}
        />
      </I18nProvider>,
    );

    expect(screen.getByText('当前运行')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '设为当前 RSI' })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '设为当前 MACD' }));
    expect(selected).toBe('passed');
  });
});
