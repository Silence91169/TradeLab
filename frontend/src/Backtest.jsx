import { useState } from 'react';
import { api, money, time } from './api.js';
import { PriceChart, EquityChart } from './Chart.jsx';

const CARDS = [['net_pnl', 'Net P&L', money], ['return_pct', 'Return %'], ['buy_hold_pct', 'Buy & hold %'],
  ['trades', 'Trades'], ['win_rate', 'Win rate %'], ['profit_factor', 'Profit factor'],
  ['expectancy', 'Avg per trade', money], ['max_drawdown_pct', 'Max drawdown %'], ['sharpe', 'Sharpe'],
  ['total_charges', 'Charges paid', money]];

export default function Backtest({ spec, symbol }) {
  const [days, setDays] = useState(20);
  const [result, setResult] = useState(null);
  const [grid, setGrid] = useState('{"fast": [5, 9, 12], "slow": [21, 30, 50]}');
  const [opt, setOpt] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function go(fn) {
    setBusy(true); setError('');
    try { await fn(); } catch (e) { setError(e.message); }
    setBusy(false);
  }
  const body = () => ({ ...spec, symbol, days });
  const run = () => go(async () => {
    const [r, candles] = await Promise.all([
      api('/backtest', body()),
      api(`/candles?symbol=${encodeURIComponent(symbol)}&interval=${spec.interval}&days=${days}`),
    ]);
    setResult({ ...r, candles, symbol });
  });
  const optimise = () => go(async () => setOpt(await api('/optimize', { ...body(), grid: JSON.parse(grid) })));

  return (
    <section>
      <div className="bar">
        <label>Trading days <input type="number" min="2" max="750" value={days}
          onChange={(e) => setDays(Number(e.target.value))} /></label>
        <button className="primary" disabled={busy} onClick={run}>{busy ? 'Working…' : `Backtest ${symbol}`}</button>
      </div>
      {error && <p className="error">{error}</p>}
      {result && (
        <>
          <div className="cards">
            {CARDS.map(([k, title, fmt]) => (
              <div className="card" key={k}><span>{title}</span><b>{fmt ? fmt(result.metrics[k]) : result.metrics[k] ?? '–'}</b></div>
            ))}
          </div>
          {result.metrics.trades < 30 && <p className="warn">Fewer than 30 trades: too few to judge this strategy. Use more days.</p>}
          <h3>{result.symbol} with entries and exits</h3>
          <PriceChart candles={result.candles} trades={result.trades} />
          <h3>Equity curve</h3>
          <EquityChart equity={result.equity} />
          <h3>Trades</h3>
          <div className="scroll">
            <table>
              <thead><tr><th>Side</th><th>Qty</th><th>Entry time</th><th>Entry</th><th>Exit time</th><th>Exit</th><th>Why</th><th>Charges</th><th>P&L</th></tr></thead>
              <tbody>{result.trades.map((t, i) => (
                <tr key={i}><td>{t.side}</td><td>{t.qty}</td><td>{time(t.entry_time)}</td><td>{t.entry}</td>
                  <td>{time(t.exit_time)}</td><td>{t.exit}</td><td>{t.reason}</td><td>{t.charges}</td>
                  <td className={t.pnl > 0 ? 'up' : 'down'}>{t.pnl}</td></tr>
              ))}</tbody>
            </table>
          </div>
        </>
      )}
      <h3>Parameter test (train on first 70%, check on last 30%)</h3>
      <div className="bar">
        <input className="wide" value={grid} onChange={(e) => setGrid(e.target.value)} aria-label="Parameter grid" />
        <button disabled={busy || spec.strategy === 'custom'} onClick={optimise}>Run</button>
      </div>
      {opt && (
        <table>
          <thead><tr><th>Parameters</th><th>Train %</th><th>Train trades</th><th>Unseen %</th><th>Unseen trades</th><th>Unseen drawdown %</th></tr></thead>
          <tbody>{opt.rows.map((r, i) => (
            <tr key={i}><td>{JSON.stringify(r.params)}</td><td>{r.train_return}</td><td>{r.train_trades}</td>
              <td className={r.test_return > 0 ? 'up' : 'down'}>{r.test_return}</td><td>{r.test_trades}</td><td>{r.test_drawdown}</td></tr>
          ))}</tbody>
        </table>
      )}
    </section>
  );
}
