import { useEffect, useState } from 'react';
import { api, money, time } from './api.js';

export default function Paper({ symbol, spec }) {
  const [book, setBook] = useState(null);
  const [form, setForm] = useState({ side: 'LONG', qty: 1, stop: '', target: '', note: '' });
  const [error, setError] = useState('');
  const load = () => api('/paper').then(setBook).catch((e) => setError(e.message));
  useEffect(() => { load(); const t = setInterval(load, 15000); return () => clearInterval(t); }, []);

  const act = async (fn) => { try { setError(''); await fn(); await load(); } catch (e) { setError(e.message); } };
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const open = () => act(() => api('/paper', { symbol, side: form.side, qty: Number(form.qty),
    stop: form.stop ? Number(form.stop) : null, target: form.target ? Number(form.target) : null,
    product: spec.settings.product, note: form.note }));

  return (
    <section>
      <div className="bar">
        <b>{symbol}</b>
        <select value={form.side} onChange={set('side')}><option>LONG</option><option>SHORT</option></select>
        <label>Qty <input type="number" min="1" value={form.qty} onChange={set('qty')} /></label>
        <label>Stop <input type="number" value={form.stop} onChange={set('stop')} /></label>
        <label>Target <input type="number" value={form.target} onChange={set('target')} /></label>
        <input className="wide" placeholder="Why are you taking this trade?" value={form.note} onChange={set('note')} />
        <button className="primary" onClick={open}>Open paper trade</button>
      </div>
      {error && <p className="error">{error}</p>}
      {book && (
        <>
          <div className="cards">
            <div className="card"><span>Today</span><b>{money(book.today)}</b></div>
            <div className="card"><span>All closed</span><b>{money(book.realised)}</b></div>
            <div className="card"><span>Open P&L</span><b>{money(book.unrealised)}</b></div>
          </div>
          <h3>Open</h3>
          <table>
            <thead><tr><th>Symbol</th><th>Side</th><th>Qty</th><th>Entry</th><th>Now</th><th>Stop</th><th>Target</th><th>P&L</th><th>Alert</th><th></th></tr></thead>
            <tbody>{book.open.map((t) => (
              <tr key={t.id}><td>{t.symbol}</td><td>{t.side}</td><td>{t.qty}</td><td>{t.entry}</td><td>{t.ltp ?? '–'}</td>
                <td>{t.stop ?? '–'}</td><td>{t.target ?? '–'}</td><td className={t.pnl > 0 ? 'up' : 'down'}>{t.pnl ?? '–'}</td>
                <td>{t.alert && <span className="tag sell">{t.alert}</span>}</td>
                <td><button onClick={() => act(() => api(`/paper/${t.id}/close`, null, 'POST'))}>Close</button></td></tr>
            ))}</tbody>
          </table>
          <h3>Journal</h3>
          <table>
            <thead><tr><th>Symbol</th><th>Side</th><th>Qty</th><th>Entry</th><th>Exit</th><th>Closed at</th><th>Source</th><th>Note</th><th>P&L</th></tr></thead>
            <tbody>{book.closed.map((t) => (
              <tr key={t.id}><td>{t.symbol}</td><td>{t.side}</td><td>{t.qty}</td><td>{t.entry}</td><td>{t.exit}</td>
                <td>{time(t.exit_ts)}</td><td>{t.source}</td><td>{t.note}</td><td className={t.pnl > 0 ? 'up' : 'down'}>{t.pnl}</td></tr>
            ))}</tbody>
          </table>
        </>
      )}
    </section>
  );
}
