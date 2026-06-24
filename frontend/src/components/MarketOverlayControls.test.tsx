import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { MarketOverlayControls } from './MarketOverlayControls';
import { I18nProvider } from '../i18n';

function renderControls(ui: React.ReactElement) {
  return render(
    <I18nProvider>
      <MemoryRouter>{ui}</MemoryRouter>
    </I18nProvider>,
  );
}

describe('MarketOverlayControls', () => {
  it('toggles the current chart visibility without mutating other layers', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();

    renderControls(
      <MarketOverlayControls
        visibility={{ signals: true, trades: true, protectiveOrders: true }}
        counts={{ signals: 21, trades: 3, protectiveOrders: 2 }}
        botOptions={[]}
        selectedBotId=""
        onBotChange={vi.fn()}
        onChange={onChange}
      />,
    );

    expect(screen.getByRole('checkbox', { name: /交易信号/ })).toBeChecked();
    expect(screen.getByText('21')).toBeInTheDocument();

    await user.click(screen.getByRole('checkbox', { name: /交易信号/ }));

    expect(onChange).toHaveBeenCalledWith({
      signals: false,
      trades: true,
      protectiveOrders: true,
    });
  });

  it('filters chart overlays by Bot', async () => {
    const user = userEvent.setup();
    const onBotChange = vi.fn();

    renderControls(
      <MarketOverlayControls
        visibility={{ signals: true, trades: true, protectiveOrders: true }}
        counts={{ signals: 21, trades: 3, protectiveOrders: 2 }}
        botOptions={[
          { id: 'bot-a', name: 'MACD Bot' },
          { id: 'bot-b', name: 'EMA Bot' },
        ]}
        selectedBotId=""
        onBotChange={onBotChange}
        onChange={vi.fn()}
      />,
    );

    await user.selectOptions(screen.getByLabelText('筛选 Bot'), 'bot-b');

    expect(onBotChange).toHaveBeenCalledWith('bot-b');
  });
});
