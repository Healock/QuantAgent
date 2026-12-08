import { useEffect, useRef } from 'react';
import { ColorType, createChart } from 'lightweight-charts';
import { useTheme } from './ThemeProvider';
import { chartTimeFromApiTime, chartTimeLabel } from '../services/chartTime';
import { useDisplayTimezone } from '../services/displayTimezone';
import { useI18n } from '../i18n';

export type ChartCandle = {
  time: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume?: number;
};

export type ChartMarker = {
  time: string;
  side: 'BUY' | 'SELL' | 'SIGNAL';
  label: string;
  environment?: 'PAPER' | 'TESTNET' | 'LIVE' | 'SIGNAL';
  phase?: string;
  stop_loss_price?: number | null;
  take_profit_price?: number | null;
};

const EMPTY_MARKERS: ChartMarker[] = [];

function themeValue(styles: CSSStyleDeclaration, theme: string, token: string, fallback: string) {
  return (
    styles.getPropertyValue(`${token}-${theme}`).trim()
    || styles.getPropertyValue(token).trim()
    || fallback
  );
}

export function TradingChart({
  candles,
  markers = EMPTY_MARKERS,
  initialBars = 180,
}: {
  candles: ChartCandle[];
  markers?: ChartMarker[];
  initialBars?: number;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const { timezone: displayTimezone } = useDisplayTimezone();
  const { theme } = useTheme();
  const { t } = useI18n();

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    container.innerHTML = '';
    const styles = getComputedStyle(document.documentElement);
    const chartBg = themeValue(styles, theme, '--chart-bg', '#eceef2');
    const text = themeValue(styles, theme, '--text-sub', '#596071');
    const line = themeValue(styles, theme, '--line-color', 'rgba(65, 74, 105, 0.10)');
    const positive = themeValue(styles, theme, '--positive', '#239b62');
    const negative = themeValue(styles, theme, '--negative', '#d84f4f');
    const information = themeValue(styles, theme, '--information', '#2f7dd3');
    const chart = createChart(container, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: chartBg }, textColor: text,
        fontFamily: styles.getPropertyValue('--qa-font-sans').trim() || 'system-ui, sans-serif',
      },
      grid: { vertLines: { color: line }, horzLines: { color: line } },
      rightPriceScale: { borderColor: line },
      localization: {
        timeFormatter: time => chartTimeLabel(time, displayTimezone),
      },
      timeScale: {
        borderColor: line,
        timeVisible: true,
        secondsVisible: false,
        tickMarkFormatter: time => chartTimeLabel(time, displayTimezone),
      },
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
      handleScale: { mouseWheel: true, pinch: true, axisPressedMouseMove: true },
    });
    const series = chart.addCandlestickSeries({
      upColor: positive,
      downColor: negative,
      borderUpColor: positive,
      borderDownColor: negative,
      wickUpColor: positive,
      wickDownColor: negative,
    });
    const candleData = candles.map(item => ({ ...item, time: chartTimeFromApiTime(item.time) }));
    series.setData(candleData);
    series.setMarkers(markers.map(marker => {
      const isBuy = marker.side === 'BUY';
      const color = marker.environment === 'LIVE' ? '#c47f20' : marker.side === 'SIGNAL' ? information : isBuy ? positive : negative;
      const risk = marker.stop_loss_price || marker.take_profit_price
        ? ` SL ${marker.stop_loss_price ?? '-'} TP ${marker.take_profit_price ?? '-'}`
        : '';
      return {
        time: chartTimeFromApiTime(marker.time),
        position: isBuy ? 'belowBar' : 'aboveBar',
        color,
        shape: marker.side === 'SIGNAL' ? 'circle' : isBuy ? 'arrowUp' : 'arrowDown',
        text: `${marker.environment ? `[${marker.environment}] ` : ''}${marker.label}${risk}`,
        size: marker.environment === 'LIVE' ? 2 : 1.4,
      };
    }) as any);
    const timeScale = chart.timeScale();
    if (candles.length > initialBars) {
      timeScale.setVisibleLogicalRange({ from: candles.length - initialBars, to: candles.length + 4 });
    } else {
      timeScale.fitContent();
    }

    return () => {
      chart.remove();
    };
  }, [candles, markers, displayTimezone, initialBars, theme]);

  return (
    <div className="qa-chart-frame">
      <div ref={containerRef} className="qa-lightweight-chart" aria-label={t('tradingChart.aria')} />
    </div>
  );
}
