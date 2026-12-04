import { useEffect, useState } from 'react';
import { api, money, signedMoney } from './api.js';
import { Empty, Loading, Notice, NumberField } from './ui.jsx';

/** Daily loss limit and trades per day. 0 means off. */
export function RulesPanel({ book, onSaved }) {
  const [form, setForm] = useState(null);
  const [msg, setMsg] = useState(null);
  useEffect(() => { if (book && !form) setForm({ ...book.rules }); }, [book, form]);
  if (!book || !form) return null;
  const errors = {
    daily_loss_limit: form.daily_loss_limit === '' || !(Number(form.daily_loss_limit) >= 0) ? 'Type 0 (off) or an amount in rupees'
      : form.daily_loss_limit > 1e10 ? 'That is too big' : '',
    max_trades: form.max_trades === '' || !Number.isInteger(form.max_trades) || form.max_trades < 0 ? 'Type 0 (off) or a whole number'
      : form.max_trades > 1000 ? 'Use 1000 or fewer' : '',
  };
  const bad = errors.daily_loss_limit || errors.max_trades;
  async function save(e) {
    e.preventDefault();
    if (bad) return;
    try {
      const r = await api('/paper/rules', { daily_loss_limit: Number(form.daily_loss_limit), max_trades: Number(form.max_trades) }, 'PUT');
      setForm({ ...r });
      setMsg({ kind: 'ok', text: 'Saved. TradeLab will stop new pretend trades when a limit is reached.' });
      onSaved();
    } catch (err) { setMsg({ kind: 'error', text: err.message }); }
  }
  const r = book.rules;
  return (
    <form className="panel-card" onSubmit={save} noValidate aria-labelledby="rules-h">
      <h3 id="rules-h">Your safety limits</h3>
      <p className="hint">Real traders stop for the day after a set loss or number of trades. Practise the same habit. 0 means off.</p>
      <p>Today: <b>{book.opened_today}</b> trade{book.opened_today === 1 ? '' : 's'} opened{r.max_trades ? ` of ${r.max_trades}` : ''},
        {' '}result so far <b>{signedMoney(book.today_total)}</b>{r.daily_loss_limit ? ` (limit −${money(r.daily_loss_limit)})` : ''}.</p>
      <div className="form-grid">
        <NumberField label="Daily loss limit" suffix="₹" hint="Stop opening trades after losing this much in a day." value={form.daily_loss_limit} min={0}
          error={errors.daily_loss_limit} onChange={(v) => { setForm({ ...form, daily_loss_limit: v }); setMsg(null); }} />
        <NumberField label="Most trades per day" hint="Stop after this many trades in a day." value={form.max_trades} min={0} step={1}
          error={errors.max_trades} onChange={(v) => { setForm({ ...form, max_trades: v }); setMsg(null); }} />
      </div>
      <button type="submit" disabled={!!bad}>Save limits</button>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
    </form>
  );
}

/** How many shares so that hitting the stop loses about your chosen risk. */
export function SizeCalc({ spec, now, side, onUse }) {
  const d = side === 'SHORT' ? -1 : 1;
  const stopDefault = now ? Number((now * (1 - d * (Number(spec.settings.stop_pct) || 1) / 100)).toFixed(2)) : '';
  const [f, setF] = useState({ capital: Number(spec.settings.capital) || 100000, risk_pct: Number(spec.settings.risk_pct) || 1, entry: now || '', stop: stopDefault });
  const [out, setOut] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => { if (now && f.entry === '') setF((x) => ({ ...x, entry: now, stop: stopDefault })); }, [now]); // eslint-disable-line react-hooks/exhaustive-deps
  const num = (v) => v !== '' && Number.isFinite(Number(v));
  const errors = {
    capital: !num(f.capital) || f.capital <= 0 ? 'Must be more than 0' : '',
    risk_pct: !num(f.risk_pct) || f.risk_pct <= 0 ? 'Must be more than 0' : f.risk_pct > 100 ? 'Must be 100 or less' : '',
    entry: !num(f.entry) || f.entry <= 0 ? 'Must be more than 0' : '',
    stop: !num(f.stop) || f.stop <= 0 ? 'Must be more than 0' : Number(f.stop) === Number(f.entry) ? 'Must differ from the entry price' : '',
  };
  const bad = Object.values(errors).some(Boolean);
  const set = (k) => (v) => { setF({ ...f, [k]: v }); setOut(null); };
  async function work(e) {
    e.preventDefault();
    if (bad) return;
    setError('');
    try { setOut(await api('/size', { ...f, leverage: Number(spec.settings.leverage) || 1 })); } catch (err) { setError(err.message); }
  }
  return (
    <form className="panel-card" onSubmit={work} noValidate aria-labelledby="size-h">
      <h3 id="size-h">Position size: how much to buy?</h3>
      <p className="hint">Pick how much you are willing to lose if the stop loss is hit. TradeLab works out the number of shares.</p>
      <div className="form-grid">
        <NumberField label="Your money" suffix="₹" value={f.capital} min={0} error={errors.capital} onChange={set('capital')} />
        <NumberField label="Risk on this trade" suffix="%" hint="1% is a common choice for beginners." value={f.risk_pct} min={0} error={errors.risk_pct} onChange={set('risk_pct')} />
        <NumberField label="Entry price" suffix="₹" value={f.entry} min={0} error={errors.entry} onChange={set('entry')} />
        <NumberField label="Stop loss price" suffix="₹" hint="Below the entry for a buy, above it for a short." value={f.stop} min={0} error={errors.stop} onChange={set('stop')} />
      </div>
      <button type="submit" disabled={bad}>Work it out</button>
      {error && <Notice kind="error">{error}</Notice>}
      {out && (
        <Notice kind={out.qty ? 'info' : 'warn'} action={out.qty > 0 && onUse ? <button type="button" onClick={() => onUse(out.qty, Number(f.stop), out.side)}>Use {out.qty} shares and this stop below</button> : null}>
          <b>{out.qty} shares</b> ({out.side === 'LONG' ? 'buy' : 'sell short'}). Costs about {money(out.cost)}. {out.note}
        </Notice>
      )}
    </form>
  );
}

function Table({ title, rows }) {
  return (
    <div className="table-wrap">
      <table>
        <caption className="sr-only">{title}</caption>
        <thead><tr><th scope="col">{title}</th><th scope="col">Trades</th><th scope="col">Made money</th><th scope="col">Result</th></tr></thead>
        <tbody>{rows.map((g) => (
          <tr key={g.group}><td>{g.group}</td><td>{g.trades}</td><td>{g.win_rate}%</td>
            <td className={g.pnl > 0 ? 'up' : g.pnl < 0 ? 'down' : ''}>{signedMoney(g.pnl)}</td></tr>
        ))}</tbody>
      </table>
    </div>
  );
}

/** What your closed practice trades say about you: by strategy, time of day and weekday. */
export function Insights({ refresh }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => { api('/paper/insights').then(setData).catch((e) => setError(e.message)); }, [refresh]);
  return (
    <section aria-labelledby="ins-h">
      <h3 id="ins-h">What your journal says</h3>
      {error && <Notice kind="error">{error}</Notice>}
      {!data && !error && <Loading>Reading your journal…</Loading>}
      {data && data.trades === 0 && <Empty title="No closed trades yet">Close a few pretend trades and patterns will show up here.</Empty>}
      {data && data.trades > 0 && (
        <>
          {data.notes.map((n) => <Notice key={n} kind="info">{n}</Notice>)}
          <div className="insights">
            <Table title="Strategy" rows={data.by_strategy} />
            <Table title="Time of day" rows={data.by_hour} />
            <Table title="Weekday" rows={data.by_weekday} />
          </div>
        </>
      )}
    </section>
  );
}
