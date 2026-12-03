import { useCallback, useEffect, useRef, useState } from 'react';
import { api, money, time } from './api.js';
import { PriceChart } from './Chart.jsx';

export default function Live({ spec, symbol, setSymbol, watchlist, setWatchlist }) {
  const [rows, setRows] = useState([]);
  const [candles, setCandles] = useState([]);
  const [auto, setAuto] = useState(true);
  const [error, setError] = useState('');
  const [note, setNote] = useState('');
  const [updated, setUpdated] = useState('');
  const seen = useRef(new Set());
  const symbols = watchlist.split(',').map((s) => s.trim().toUpperCase()).filter(Boolean);
  const key = JSON.stringify([spec, symbols, symbol]);

  const refresh = useCallback(async () => {
    try {
      const [spec_, list, sym] = JSON.parse(key);
      const [scan, bars] = await Promise.all([
        api('/scan', { ...spec_, symbols: list }),
        api(`/candles?symbol=${encodeURIComponent(sym)}&interval=${spec_.interval}&days=${spec_.interval === '1d' ? 200 : 3}`),
      ]);
      setRows(scan); setCandles(bars); setError(''); setUpdated(new Date().toLocaleTimeString());
      scan.forEach((r) => {
        const id = `${r.symbol}|${r.action}|${r.candle}`;
        if ((r.action === 'BUY' || r.action === 'SHORT') && !r.stale && !seen.current.has(id)) {
          seen.current.add(id);
          if (window.Notification?.permission === 'granted') {
            new Notification(`${r.action} signal: ${r.symbol}`, { body: `Price ${r.price}, stop ${r.stop}` });
          }
        }
      });
    } catch (e) { setError(e.message); }
  }, [key]);

  useEffect(() => {
    const first = setTimeout(refresh, 500);
    const timer = auto ? setInterval(refresh, 30000) : null;
    return () => { clearTimeout(first); clearInterval(timer); };
  }, [refresh, auto]);

  async function paper(r) {
    try {
      const res = await api('/paper', { symbol: r.symbol, side: r.action === 'BUY' ? 'LONG' : 'SHORT', qty: r.qty,
        stop: r.stop, target: r.target, product: spec.settings.product, source: spec.strategy });
      setNote(`Paper trade opened: ${r.symbol} at ${res.entry}`); setError('');
    } catch (e) { setError(e.message); }
  }

  return (
    <section>
      <div className="bar">
        <input className="wide" value={watchlist} onChange={(e) => setWatchlist(e.target.value)} aria-label="Watchlist" />
        <button onClick={refresh}>Refresh</button>
        <label className="check"><input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /> every 30 s</label>
        <button onClick={() => window.Notification?.requestPermission()}>Enable alerts</button>
        <span className="muted">{updated && `Updated ${updated}`}</span>
      </div>
      {error && <p className="error">{error}</p>}
      {note && <p className="warn">{note}</p>}
      <table>
        <thead><tr><th>Symbol</th><th>Signal</th><th>Price</th><th>Stop</th><th>Target</th><th>Qty</th><th>Candle</th><th></th></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.symbol} className={r.symbol === symbol ? 'selected' : ''}>
            <td><button className="link" onClick={() => setSymbol(r.symbol)}>{r.symbol}</button></td>
            <td><span className={`tag ${r.action === 'BUY' ? 'buy' : r.action === 'WAIT' ? '' : 'sell'}`}>{r.action}</span>
              {r.stale && <span className="tag stale" title="Market closed or data is old">OLD</span>}
              {r.reason && <small> {r.reason}</small>}</td>
            <td>{money(r.price)}</td><td>{r.stop ?? '–'}</td><td>{r.target ?? '–'}</td><td>{r.qty ?? '–'}</td>
            <td>{time(r.candle)}</td>
            <td>{r.qty > 0 && !r.stale && (r.action === 'BUY' || r.action === 'SHORT') && <button onClick={() => paper(r)}>Paper trade</button>}</td>
          </tr>
        ))}</tbody>
      </table>
      <h3>{symbol} · {spec.interval}</h3>
      <PriceChart candles={candles} />
    </section>
  );
}
