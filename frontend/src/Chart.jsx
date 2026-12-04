import { useEffect, useRef } from 'react';
import {
  createChart, createSeriesMarkers, CandlestickSeries, LineSeries, AreaSeries,
} from 'lightweight-charts';
import { token, useThemeVersion } from './theme.js';

// Charts have no timezone support, so shift timestamps to show IST clock time.
const t = (iso) => Math.floor(Date.parse(iso) / 1000) + 19800;
/** Chart options in the current theme's colours. */
export function chartOptions() {
  return {
    autoSize: true,
    layout: { background: { color: 'transparent' }, textColor: token('--chart-text'), fontSize: 12 },
    grid: { vertLines: { color: token('--chart-grid') }, horzLines: { color: token('--chart-grid') } },
    timeScale: { timeVisible: true, borderColor: token('--border') },
    rightPriceScale: { borderColor: token('--border') },
  };
}
// Line colours, readable on both themes. Lines also have a label in the legend, so colour is never the only clue.
export const LINE_COLORS = ['#d18a00', '#2f7ed8', '#9a5bd6', '#d0457a', '#1a9bb5'];

export function PriceChart({ candles, trades = [], lines = [], big = false, label = '' }) {
  const box = useRef(null);
  const themeV = useThemeVersion();
  useEffect(() => {
    if (!candles.length) return undefined;
    const chart = createChart(box.current, chartOptions());
    const up = token('--chart-up');
    const down = token('--chart-down');
    const series = chart.addSeries(CandlestickSeries, {
      upColor: up, downColor: down, borderVisible: false, wickUpColor: up, wickDownColor: down,
    });
    series.setData(candles.map((c) => ({ time: t(c.ts), open: c.open, high: c.high, low: c.low, close: c.close })));
    lines.forEach((line, n) => {
      // empty values become gaps, so a line never jumps across days it does not cover
      const data = candles.map((c, i) => (line.values[i] == null ? { time: t(c.ts) } : { time: t(c.ts), value: line.values[i] }));
      if (data.some((d) => d.value != null)) {
        chart.addSeries(LineSeries, { color: LINE_COLORS[n % LINE_COLORS.length], lineWidth: 2, lastValueVisible: false,
          priceLineVisible: false, crosshairMarkerVisible: false }).setData(data);
      }
    });
    const marks = trades.flatMap((x) => {
      const long = x.side === 'LONG';
      return [
        { time: t(x.entry_time), position: long ? 'belowBar' : 'aboveBar', color: long ? up : down,
          shape: long ? 'arrowUp' : 'arrowDown' },
        { time: t(x.exit_time), position: long ? 'aboveBar' : 'belowBar', color: token('--muted'), shape: 'circle', size: 0.6 },
      ];
    }).sort((a, b) => a.time - b.time);
    if (marks.length) createSeriesMarkers(series, marks);
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [candles, trades, lines, themeV]);
  return <div className={`chart ${big ? 'big' : ''}`} ref={box} role="img"
    aria-label={`${label || 'Price chart'}${trades.length ? ` with ${trades.length} trades marked` : ''}${lines.length ? `, showing ${lines.map((l) => l.label).join(', ')}` : ''}`} />;
}

export function ChartLegend({ trades, lines = [] }) {
  return (
    <ul className="legend" aria-label="Chart key">
      {trades && <>
        <li><span className="key up" aria-hidden="true">▲</span> Green arrow up: the rule bought</li>
        <li><span className="key down" aria-hidden="true">▼</span> Red arrow down: the rule sold short</li>
        <li><span className="key" aria-hidden="true">●</span> Grey dot: the trade was closed</li>
      </>}
      {lines.map((line, n) => (
        <li key={line.label}><span className="key line" style={{ background: LINE_COLORS[n % LINE_COLORS.length] }} aria-hidden="true" /> {line.label}</li>
      ))}
      {!lines.length && <li>This strategy has no lines to draw on the price chart.</li>}
    </ul>
  );
}

export function EquityChart({ equity }) {
  const box = useRef(null);
  const themeV = useThemeVersion();
  useEffect(() => {
    if (!equity.length) return undefined;
    const chart = createChart(box.current, chartOptions());
    const line = token('--chart-line');
    chart.addSeries(AreaSeries, { lineColor: line, topColor: `${line}55`, bottomColor: `${line}05`, lineWidth: 2 })
      .setData(equity.map((e) => ({ time: t(e.ts), value: e.value })));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [equity, themeV]);
  return <div className="chart small" ref={box} role="img" aria-label="Line chart of your pretend money during the test" />;
}
