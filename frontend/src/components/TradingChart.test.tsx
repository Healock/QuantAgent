import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, vi } from 'vitest';
import { ThemeProvider, ThemeToggle } from './ThemeProvider';
import { TradingChart } from './TradingChart';
import { I18nProvider } from '../i18n';

const chartMocks = vi.hoisted(() => ({
  attachPrimitive: vi.fn(),
  createChart: vi.fn(),
  remove: vi.fn(),
  setData: vi.fn(),
  setMarkers: vi.fn(),
  setVisibleLogicalRange: vi.fn(),
  fitContent: vi.fn(),
}));

vi.mock('lightweight-charts', () => ({
  ColorType: { Solid: 'Solid' },
  createChart: (_container: HTMLElement, options: any) => {
    chartMocks.createChart(options);
    return {
      addCandlestickSeries: () => ({
        attachPrimitive: chartMocks.attachPrimitive,
        setData: chartMocks.setData,
        setMarkers: chartMocks.setMarkers,
      }),
      remove: chartMocks.remove,
      timeScale: () => ({
        fitContent: chartMocks.fitContent,
        setVisibleLogicalRange: chartMocks.setVisibleLogicalRange,
      }),
    };
  },
}));

beforeEach(() => {
  Object.values(chartMocks).forEach(mock => mock.mockClear());
  document.documentElement.removeAttribute('data-theme');
  document.documentElement.style.removeProperty('--chart-bg');
});

describe('TradingChart', () => {
  it('renders candles and markers without attaching runtime band primitives', () => {
    render(
      <I18nProvider>
        <ThemeProvider>
          <TradingChart
            candles={[
              { time: '2026-05-24T20:00:00', open: 1, high: 2, low: 1, close: 2 },
              { time: '2026-05-24T21:00:00', open: 2, high: 3, low: 2, close: 3 },
            ]}
            markers={[
              { time: '2026-05-24T20:30:00', side: 'BUY', label: 'Buy', environment: 'SIGNAL' },
            ]}
            displayTimezone="Asia/Shanghai"
          />
        </ThemeProvider>
      </I18nProvider>,
    );

    expect(chartMocks.setData).toHaveBeenCalledTimes(1);
    expect(chartMocks.setMarkers).toHaveBeenCalledTimes(1);
    expect(chartMocks.attachPrimitive).not.toHaveBeenCalled();
  });

  it('rebuilds with the next theme color when the shell theme changes', async () => {
    const user = userEvent.setup();
    window.matchMedia = vi.fn().mockReturnValue({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }) as any;
    window.localStorage.setItem('quantagent.theme', 'light');
    document.documentElement.style.setProperty('--chart-bg-light', '#light-chart');
    document.documentElement.style.setProperty('--chart-bg-dark', '#dark-chart');
    document.documentElement.style.setProperty('--text-sub-light', '#light-text');
    document.documentElement.style.setProperty('--text-sub-dark', '#dark-text');
    document.documentElement.style.setProperty('--line-color-light', '#light-line');
    document.documentElement.style.setProperty('--line-color-dark', '#dark-line');

    render(
      <I18nProvider>
        <ThemeProvider>
          <ThemeToggle />
          <TradingChart
            candles={[{ time: '2026-05-24T20:00:00', open: 1, high: 2, low: 1, close: 2 }]}
            displayTimezone="Asia/Shanghai"
          />
        </ThemeProvider>
      </I18nProvider>,
    );

    expect(chartMocks.createChart).toHaveBeenLastCalledWith(expect.objectContaining({
      layout: expect.objectContaining({ background: expect.objectContaining({ color: '#light-chart' }) }),
    }));

    await user.click(screen.getByRole('button'));

    expect(document.documentElement).toHaveAttribute('data-theme', 'dark');
    expect(chartMocks.createChart).toHaveBeenLastCalledWith(expect.objectContaining({
      layout: expect.objectContaining({ background: expect.objectContaining({ color: '#dark-chart' }) }),
    }));
  });
});
