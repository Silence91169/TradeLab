import { useEffect, useRef } from 'react';
import {
  createChart, createSeriesMarkers, CandlestickSeries, LineSeries, AreaSeries,
} from 'lightweight-charts';

// Charts have no timezone support, so shift timestamps to show IST clock time.
const t = (iso) => Math.floor(Date.parse(iso) / 1000) + 19800;
const options = {
  autoSize: true,
  layout: { background: { color: 'transparent' }, textColor: '#9aa4b2' },
  grid: { vertLines: { color: '#1e2633' }, horzLines: { color: '#1e2633' } },
  timeScale: { timeVisible: true },
};

export function PriceChart({ candles, trades = [] }) {
  const box = useRef(null);
  useEffect(() => {
    if (!candles.length) return undefined;
    const chart = createChart(box.current, options);
    const series = chart.addSeries(CandlestickSeries, {});
    series.setData(candles.map((c) => ({ time: t(c.ts), open: c.open, high: c.high, low: c.low, close: c.close })));
    [['ema9', '#f5b942'], ['ema21', '#5aa9ff'], ['vwap', '#c084fc']].forEach(([key, color]) => {
      const data = candles.filter((c) => c[key] != null).map((c) => ({ time: t(c.ts), value: c[key] }));
      if (data.length) chart.addSeries(LineSeries, { color, lineWidth: 1, title: key }).setData(data);
    });
    const marks = trades.flatMap((x) => {
      const long = x.side === 'LONG';
      return [
        { time: t(x.entry_time), position: long ? 'belowBar' : 'aboveBar', color: long ? '#26a69a' : '#ef5350',
          shape: long ? 'arrowUp' : 'arrowDown', text: long ? 'B' : 'S' },
        { time: t(x.exit_time), position: long ? 'aboveBar' : 'belowBar', color: '#9aa4b2', shape: 'circle', text: 'X' },
      ];
    }).sort((a, b) => a.time - b.time);
    createSeriesMarkers(series, marks);
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [candles, trades]);
  return <div className="chart" ref={box} />;
}

export function EquityChart({ equity }) {
  const box = useRef(null);
  useEffect(() => {
    const chart = createChart(box.current, options);
    chart.addSeries(AreaSeries, { lineColor: '#26a69a', topColor: '#26a69a55', bottomColor: '#26a69a05' })
      .setData(equity.map((e) => ({ time: t(e.ts), value: e.value })));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [equity]);
  return <div className="chart small" ref={box} />;
}
