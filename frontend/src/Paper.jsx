import { useCallback, useEffect, useState } from 'react';
import { api, money, price, signedMoney, time } from './api.js';
import { Empty, Field, Loading, Notice, NumberField, RunItYourself, Stat, PriceSource } from './ui.jsx';
import { problems } from './validate.js';
import { ruleSays, TERMS } from './words.js';
import { strategyName } from './Backtest.jsx';
import { Insights, RulesPanel, SizeCalc } from './Safety.jsx';

const ALERTS = { 'STOP HIT': 'Stop loss reached: close it?', 'TARGET HIT': 'Target reached: close it?',
  'SQUARE OFF': 'Intraday time is up: close it' };
const blank = { side: 'LONG', qty: 1, stop: '', target: '', note: '' };

export function RuleSays({ row }) {
  const w = ruleSays(row.action);
  return (
    <span className={`says ${w.kind}`}>
      <span aria-hidden="true">{w.icon}</span> {w.text}
      {row.stale && <span className="tag" title={TERMS.stale}><span aria-hidden="true">⏱ </span>old data</span>}
    </span>
  );
}

export default function PractiseStep({ meta, spec, symbol, go, status }) {
  const pub = !!status?.public_demo; // the public demo keeps no trades
  const [book, setBook] = useState(null);
  const [bookError, setBookError] = useState('');
  const [rule, setRule] = useState(null);
  const [ruleError, setRuleError] = useState('');
  const [quote, setQuote] = useState(null);
  const [form, setForm] = useState(blank);
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const issues = problems(meta, spec);

  const loadBook = useCallback(() => api('/paper').then((b) => { setBook(b); setBookError(''); })
    .catch((e) => setBookError(e.message)), []);
  const loadRule = useCallback(() => {
    setRuleError('');
    api(`/quotes?symbols=${encodeURIComponent(symbol)}`).then((q) => setQuote(q[symbol] || null)).catch(() => setQuote(null));
    if (issues.length) { setRule(null); return; }
    api('/scan', { ...spec, symbols: [symbol] }).then((rows) => setRule(rows[0])).catch((e) => setRuleError(e.message));
  }, [symbol, JSON.stringify(spec)]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { if (pub) return undefined; loadBook(); const t = setInterval(loadBook, 15000); return () => clearInterval(t); }, [loadBook, pub]);
  useEffect(() => { loadRule(); }, [loadRule]);

  const set = (k) => (v) => { setForm((f) => ({ ...f, [k]: v })); setMsg(null); };
  const now = quote?.price;
  const d = form.side === 'LONG' ? 1 : -1;
  const shortBlocked = form.side === 'SHORT' && spec.settings.product === 'delivery';
  const errors = {
    qty: form.qty === '' || !Number.isInteger(form.qty) ? 'Type a whole number of shares'
      : form.qty < 1 ? 'Use at least 1 share' : form.qty > 1e6 ? 'Use 1,000,000 shares or fewer' : '',
    stop: form.stop === '' ? '' : form.stop <= 0 ? 'Use a price above 0'
      : now && (now - form.stop) * d <= 0 ? `Must be ${d === 1 ? 'below' : 'above'} the current price (${price(now)})` : '',
    target: form.target === '' ? '' : form.target <= 0 ? 'Use a price above 0'
      : now && (form.target - now) * d <= 0 ? `Must be ${d === 1 ? 'above' : 'below'} the current price (${price(now)})` : '',
  };
  const invalid = Object.values(errors).some(Boolean) || shortBlocked;
  const capital = Number(spec.settings.capital) || 0;
  const riskLimit = capital * (Number(spec.settings.risk_pct) || 1) / 100;
  const riskNow = now && form.stop !== '' && !errors.stop && !errors.qty ? Math.abs(now - form.stop) * form.qty : null;
  const formWarnings = [
    form.stop === '' && !errors.qty ? 'No stop loss: one bad move could cost a lot. Add a stop price, or use the calculator above.' : '',
    riskNow != null && riskNow > riskLimit
      ? `If the stop is hit you would lose about ${money(riskNow)}, more than your ${spec.settings.risk_pct}% risk per trade (${money(riskLimit)}).` : '',
    now && !errors.qty && form.qty * now > capital * (Number(spec.settings.leverage) || 1)
      ? `This trade costs about ${money(form.qty * now)}, more than your starting money of ${money(capital)}.` : '',
  ].filter(Boolean);
  const pctHint = (p, up) => (now ? `e.g. ${price(now * (1 + (up ? p : -p) / 100))} is ${p}% ${up ? 'above' : 'below'} now. ` : '');

  async function open(body, label) {
    setBusy(true); setMsg(null);
    try {
      const r = await api('/paper', body);
      setMsg({ kind: 'ok', text: `${label} at ${money(r.entry)}. It is pretend: nothing was really bought or sold.` });
      setForm(blank);
      await loadBook();
    } catch (e) { setMsg({ kind: 'error', text: e.message }); }
    setBusy(false);
  }
  const submit = (e) => {
    e.preventDefault();
    if (invalid) { setMsg({ kind: 'error', text: 'Fix the boxes marked ⚠ first.' }); return; }
    open({ symbol, side: form.side, qty: form.qty, stop: form.stop === '' ? null : form.stop,
      target: form.target === '' ? null : form.target, product: spec.settings.product, note: form.note.trim() },
    `Opened a pretend ${form.side === 'LONG' ? 'buy' : 'short'} of ${form.qty} ${symbol}`);
  };
  const close = async (t) => {
    setMsg(null);
    try {
      const r = await api(`/paper/${t.id}/close`, null, 'POST');
      setMsg({ kind: 'ok', text: `Closed ${t.symbol}: ${signedMoney(r.pnl)} after ${money(r.charges)} of charges.` });
    } catch (e) { setMsg({ kind: 'error', text: e.message }); }
    loadBook();
  };

  const canFollow = rule && !rule.stale && (rule.action === 'BUY' || rule.action === 'SHORT') && rule.qty > 0;
  return (
    <section className="step">
      <header className="step-head">
        <h2>Step 4 · Practise with pretend money</h2>
        <p className="lead">{TERMS.paper} You can see how your choices would work out in real time.</p>
      </header>

      <div className="panel-card">
        <div className="row between">
          <div>
            <span className="hint">{symbol} now</span>
            <div className="big-number">{now ? money(now) : '–'}</div>
            <PriceSource q={quote} />
          </div>
          <button onClick={loadRule}>Check again</button>
        </div>
        <p>Using <b>{strategyName(meta, spec)}</b>:</p>
        {issues.length > 0 && <Notice kind="warn" action={<button onClick={() => go('strategy')}>Go to step 2</button>}>Your strategy settings need fixing before the rule can be checked.</Notice>}
        {ruleError && <Notice kind="error" action={<button onClick={loadRule}>Try again</button>}>{ruleError}</Notice>}
        {!rule && !ruleError && !issues.length && <Loading>Checking your rule…</Loading>}
        {rule && (
          <div className="rule-result">
            <RuleSays row={rule} />
            {rule.reason && <p className="hint">{rule.reason}</p>}
            {rule.stale && <p className="hint">{TERMS.stale} Signals only count while the market is open (9:15 am to 3:30 pm).</p>}
            {rule.candle && <p className="hint">Based on the candle that started {time(rule.candle)}.</p>}
            {canFollow && !pub && (
              <button className="primary" disabled={busy} onClick={() => open({ symbol, side: rule.action === 'BUY' ? 'LONG' : 'SHORT', qty: rule.qty,
                stop: rule.stop, target: rule.target, product: spec.settings.product, source: strategyName(meta, spec).slice(0, 60) },
              `Followed your rule: pretend ${rule.action === 'BUY' ? 'buy' : 'short'} of ${rule.qty} ${symbol}`)}>
                Practise it: {rule.action === 'BUY' ? 'buy' : 'sell short'} {rule.qty} shares (stop {price(rule.stop)}{rule.target ? `, target ${price(rule.target)}` : ''})
              </button>
            )}
          </div>
        )}
      </div>

      <SizeCalc spec={spec} now={now} side={form.side}
        onUse={pub ? null : (qty, stop, side) => { setForm((f) => ({ ...f, qty, stop, side })); setMsg(null); }} />

      {pub ? (
        <RunItYourself go={go}>Pretend trades, your journal and your safety limits are kept on your own computer.
          Here you can still check what your rule says and size a trade.</RunItYourself>
      ) : <>
      <form className="panel-card" onSubmit={submit} noValidate>
        <h3>Or make your own pretend trade in {symbol}</h3>
        <fieldset className="side-pick">
          <legend>Direction</legend>
          <label className={`choice small ${form.side === 'LONG' ? 'chosen' : ''}`}>
            <input type="radio" name="side" checked={form.side === 'LONG'} onChange={() => set('side')('LONG')} />
            <span className="choice-title"><span aria-hidden="true">▲ </span>Buy</span>
            <span className="choice-text">You win if the price goes up</span>
          </label>
          <label className={`choice small ${form.side === 'SHORT' ? 'chosen' : ''}`}>
            <input type="radio" name="side" checked={form.side === 'SHORT'} onChange={() => set('side')('SHORT')} />
            <span className="choice-title"><span aria-hidden="true">▼ </span>Sell short</span>
            <span className="choice-text">You win if the price goes down</span>
          </label>
        </fieldset>
        {shortBlocked && <Notice kind="warn">You cannot sell short with Delivery. Switch the product to Intraday in step 2 (Advanced) or choose Buy.</Notice>}
        <div className="form-grid">
          <NumberField label="Shares" hint={TERMS.qty} value={form.qty} min={1} step={1} error={errors.qty} onChange={set('qty')} />
          <NumberField label="Stop loss price (optional)" hint={pctHint(Number(spec.settings.stop_pct) || 1, d !== 1) + TERMS.stop_price}
            value={form.stop} min={0} suffix="₹" error={errors.stop} onChange={set('stop')} />
          <NumberField label="Target price (optional)" hint={pctHint(Number(spec.settings.target_pct) || 2, d === 1) + TERMS.target_price}
            value={form.target} min={0} suffix="₹" error={errors.target} onChange={set('target')} />
          <Field label="Why are you taking this trade? (optional)" hint="Writing it down helps you learn later.">
            {(a) => <input {...a} maxLength={500} value={form.note} onChange={(e) => set('note')(e.target.value)} />}
          </Field>
        </div>
        {formWarnings.map((w) => <Notice key={w} kind="warn">{w}</Notice>)}
        {book?.warnings?.length > 0 && (
          <Notice kind="warn" title="Careful:">
            <ul className="issues">{book.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
          </Notice>
        )}
        <button type="submit" className="primary" disabled={busy}>{busy ? 'Opening…' : 'Open pretend trade'}</button>
      </form>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}

      <h3>Your pretend trades</h3>
      {bookError && <Notice kind="error" action={<button onClick={loadBook}>Try again</button>}>{bookError}</Notice>}
      {!book && !bookError && <Loading>Loading your trades…</Loading>}
      {book && (
        <>
          <div className="stats">
            <Stat label="Open trades now" value={signedMoney(book.unrealised)} tone={book.unrealised > 0 ? 'up' : book.unrealised < 0 ? 'down' : ''} hint="If you closed them all now" />
            <Stat label="Closed today" value={signedMoney(book.today)} tone={book.today > 0 ? 'up' : book.today < 0 ? 'down' : ''} />
            <Stat label="All closed trades" value={signedMoney(book.realised)} tone={book.realised > 0 ? 'up' : book.realised < 0 ? 'down' : ''} hint="After estimated charges" />
          </div>

          <h4>Open</h4>
          {book.open.length === 0 ? <Empty title="No open trades">Open one above to start practising.</Empty> : (
            <ul className="trade-list">
              {book.open.map((t) => (
                <li key={t.id} className="trade">
                  <div className="trade-main">
                    <b>{t.side === 'LONG' ? '▲ Bought' : '▼ Sold short'} {t.qty} {t.symbol}</b>
                    <span className="hint">at {money(t.entry)} · now {money(t.ltp)} · stop {t.stop ? money(t.stop) : 'none'} · target {t.target ? money(t.target) : 'none'}</span>
                    {t.alert && <span className="tag warn"><span aria-hidden="true">⚠ </span>{ALERTS[t.alert] || t.alert}</span>}
                  </div>
                  <span className={`trade-pnl ${t.pnl > 0 ? 'up' : t.pnl < 0 ? 'down' : ''}`}>{t.pnl == null ? 'No price' : signedMoney(t.pnl)}</span>
                  <button onClick={() => close(t)} disabled={t.ltp == null} aria-label={`Close trade ${t.side === 'LONG' ? 'buy' : 'short'} ${t.qty} ${t.symbol}`}>Close trade</button>
                </li>
              ))}
            </ul>
          )}

          <h4>Journal (closed trades)</h4>
          {book.closed.length === 0 ? <Empty title="No closed trades yet">When you close a trade it appears here, with your note.</Empty> : (
            <div className="table-wrap tall">
              <table>
                <caption className="sr-only">Closed pretend trades</caption>
                <thead><tr><th scope="col">Stock</th><th scope="col">Direction</th><th scope="col">Shares</th><th scope="col">In ₹</th>
                  <th scope="col">Out ₹</th><th scope="col">Closed</th><th scope="col">Note</th><th scope="col">Result</th></tr></thead>
                <tbody>{book.closed.map((t) => (
                  <tr key={t.id}><td>{t.symbol}</td><td>{t.side === 'LONG' ? '▲ Buy' : '▼ Short'}</td><td>{t.qty}</td>
                    <td>{price(t.entry)}</td><td>{price(t.exit)}</td><td>{time(t.exit_ts)}</td><td>{t.note || '–'}</td>
                    <td className={t.pnl > 0 ? 'up' : t.pnl < 0 ? 'down' : ''}>{signedMoney(t.pnl)}</td></tr>
                ))}</tbody>
              </table>
            </div>
          )}
          <Insights refresh={book.closed.length} />
          <RulesPanel book={book} onSaved={loadBook} />
        </>
      )}
      </>}
    </section>
  );
}
