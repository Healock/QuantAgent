import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { StrategyVersionTimeline } from './StrategyVersionTimeline';
import { I18nProvider } from '../i18n';

describe('StrategyVersionTimeline', () => {
  it('marks the current version and exposes historical inspect and restore actions', async () => {
    const user = userEvent.setup();
    let restored = '';
    render(
      <I18nProvider>
        <StrategyVersionTimeline
          currentVersionId="v2"
          versions={[
            { id: 'v2', version: '1.0.0+rev.1', change_origin: 'manual', validation_status: 'PASSED', backtest_status: 'PASSED', purpose: 'current' },
            { id: 'v1', version: '1.0.0', change_origin: 'openclaw', validation_status: 'PASSED', backtest_status: 'FAILED', purpose: 'older' },
          ]}
          onInspect={() => undefined}
          onRestore={id => { restored = id; }}
        />
      </I18nProvider>,
    );

    expect(screen.getByText('当前版本')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '恢复 1.0.0' }));
    expect(restored).toBe('v1');
  });
});
