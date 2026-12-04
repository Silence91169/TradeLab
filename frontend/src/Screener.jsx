import { useState } from 'react';
import { api, money, time } from './api.js';
import { Empty, Field, Loading, Notice } from './ui.jsx';
import { CANDLE_ADJ } from './words.js';

const V = (value) => ({ type: 'value', value });
export const SCREENS = {
  above_vwap: ['Price is above the day’s average price (VWAP)', [{ left: { type: 'close' }, op: '>', right: { type: 'vwap' } }]],
  rsi_low: ['RSI is below 30 (fallen a lot)', [{ left: { type: 'rsi', period: 14 }, op: '<', right: V(30) }]],
  rsi_high: ['RSI is above 70 (risen a lot)', [{ left: { type: 'rsi', period: 14 }, op: '>', right: V(70) }]],
  uptrend: ['Price is above its 50-candle average', [{ left: { type: 'close' }, op: '>', right: { type: 'ema', period: 50 } }]],
  short_up: ['Short average (9) is above long average (21)', [{ left: { type: 'ema', period: 9 }, op: '>', right: { type: 'ema', period: 21 } }]],
};

/** Which watchlist stocks match a condition on their last finished candle. */
export default function Screener({ spec, symbols, listError, setSymbol }) {
  const [which, setWhich] = useState('above_vwap');
  const [rows, setRows] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const own = spec.custom?.long_entry || [];
  const conditions = which === 'own' ? own : SCREENS[which][1];
  const blocked = !!listError || !conditions.length;

  async function run() {
    setBusy(true); setError('');
    try { setRows(await api('/screen', { conditions, symbols, interval: spec.interval })); } catch (e) { setError(e.message); setRows(null); }
    setBusy(false);
  }
  const hits = rows?.filter((r) => r.match) || [];
  return (
    <section className="panel-card" aria-labelledby="scr-h">
      <h3 id="scr-h">Screener: which stocks match right now?</h3>
      <p className="hint">Checks the last finished {CANDLE_ADJ[spec.interval]} candle of each stock in your list. A match is not advice.</p>
      <div className="row end">
        <Field label="Look for stocks where" className="grow">
          {(a) => (
            <select {...a} value={which} onChange={(e) => { setWhich(e.target.value); setRows(null); }}>
              {Object.entries(SCREENS).map(([k, [w]]) => <option key={k} value={k}>{w}</option>)}
              <option value="own">My own “Buy when” rules (step 2, Advanced)</option>
            </select>
          )}
        </Field>
        <button onClick={run} disabled={busy || blocked}>{busy ? 'Checking…' : 'Check my list'}</button>
      </div>
      {which === 'own' && !own.length && <Notice kind="info">You have no “Buy when” conditions yet. Make them in step 2 under Advanced → Make your own rules.</Notice>}
      {busy && <Loading>Checking {symbols.length} stocks…</Loading>}
      {error && <Notice kind="error" action={<button onClick={run}>Try again</button>}>{error}</Notice>}
      {rows && (
        <>
          <p role="status"><b>{hits.length}</b> of {rows.length} stocks match.{rows.some((r) => r.stale) ? ' The market is closed, so this uses the last candle of the day.' : ''}</p>
          {rows.length === 0 ? <Empty title="No stocks to check" /> : (
            <ul className="signal-list" aria-label="Screener results">
              {[...rows].sort((a, b) => (b.match === true) - (a.match === true)).map((r) => (
                <li key={r.symbol} className="signal">
                  <button className="link stock-name" onClick={() => setSymbol(r.symbol)}>{r.symbol}</button>
                  <span className={`says ${r.match ? 'buy' : r.match === false ? 'wait' : 'error'}`}>
                    <span aria-hidden="true">{r.match ? '✓' : r.match === false ? '✕' : '!'}</span>{' '}
                    {r.match ? 'Matches' : r.match === false ? 'Does not match' : 'Could not check'}
                  </span>
                  <span className="signal-price">{r.price != null ? money(r.price) : ''}</span>
                  {r.reason && <span className="hint">{r.reason}</span>}
                  {r.candle && <span className="hint">candle {time(r.candle)}</span>}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}
