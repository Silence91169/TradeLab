import { useCallback, useEffect, useMemo, useState } from 'react';
import { api, money, pct, signedMoney, time } from './api.js';
import { Empty, Field, Loading, Notice, RunItYourself } from './ui.jsx';
import { CANDLE_ADJ, CANDLES, TERMS } from './words.js';

const INTERVALS = ['1m', '5m', '15m'];
const SHOWN = 20;

/** The live scoreboard: presets trade pretend money on live candles from the moment they start. */
export default function Scoreboard({ meta, spec, status, watchlist, go }) {
  const pub = !!status?.public_demo; // the public demo shows a ready-made sample instead
  const [view, setView] = useState(null);
  const [error, setError] = useState('');
  const [editing, setEditing] = useState(false);

  const load = useCallback(() => api('/scoreboard').then((v) => { setView(v); setError(''); })
    .catch((e) => setError(e.message)), []);
  useEffect(() => {
    load();
    const t = setInterval(() => { if (!document.hidden) load(); }, 15000);
    return () => clearInterval(t);
  }, [load]);

  if (error && !view) return <Notice kind="error" action={<button onClick={load}>Try again</button>}>{error}</Notice>;
  if (!view) return <Loading>Loading the scoreboard…</Loading>;
  return (
    <section className="step">
      <header className="step-head">
        <h2>{pub ? 'Sample scoreboard' : 'Live scoreboard'}</h2>
        {pub ? (
          <p className="lead">
            At home, the live scoreboard lets every strategy trade <b>pretend money</b> on live prices from the moment you
            start it. This is a sample of it: each strategy traded candle by candle on made-up prices, with a stop loss,
            target, the 3:15 pm close, slippage and charges.
          </p>
        ) : <p className="lead">
          Each strategy trades <b>pretend money</b> on live prices from the moment you start it: it buys at the next
          candle’s open after its rule says so, with your stop loss, target, the 3:15 pm close, slippage and charges.
          Nothing from before the start is counted, and nothing is ever really traded.
        </p>}
      </header>
      {error && <Notice kind="error">{error}</Notice>}
      {view.sample && (
        <Notice kind="warn" title="Not live.">{view.sample.words} Stocks: {view.sample.stocks.join(', ')}.</Notice>
      )}
      {pub && <RunItYourself go={go}>Starting your own live scoreboard, changing it and resetting it are switched off here.</RunItYourself>}
      {pub ? (view.running && <Board view={view} reload={load} sample />) : (!view.running || editing)
        ? <Setup meta={meta} spec={spec} status={status} watchlist={watchlist} current={view.running ? view.settings : null}
          onDone={(v) => { setView(v); setEditing(false); }} onCancel={view.running ? () => setEditing(false) : null} />
        : <Board view={view} reload={load} onEdit={() => setEditing(true)} />}
    </section>
  );
}

function Setup({ meta, spec, status, watchlist, current, onDone, onCancel }) {
  const demo = status?.provider === 'demo';
  const start = current?.symbols || String(watchlist || '').split(/[\s,]+/).map((s) => s.trim().toUpperCase())
    .filter((s) => s && (!demo || meta.watchlist.includes(s))).slice(0, 5);
  const [symbols, setSymbols] = useState(start.length ? start : meta.watchlist.slice(0, 5));
  const [typed, setTyped] = useState('');
  const [interval, setInterval_] = useState(current?.interval || '5m');
  const [mode, setMode] = useState(current ? 'pick' : 'all');
  const [picked, setPicked] = useState(new Set(current?.presets || []));
  const [find, setFind] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  // presets that can trade intraday on this candle size (same rule as the server)
  const usable = useMemo(() => {
    const ideas = Object.fromEntries(meta.strategies.map((s) => [s.id, s]));
    return meta.presets.filter((p) => ideas[p.idea] && ideas[p.idea].horizon !== 'multi-day');
  }, [meta]);
  const shown = usable.filter((p) => !find || `${p.name} ${p.why}`.toLowerCase().includes(find.toLowerCase()));
  const all = [...new Set([...meta.watchlist, ...symbols])];

  const toggle = (s) => setSymbols((list) => (list.includes(s) ? list.filter((x) => x !== s) : list.length >= 10 ? list : [...list, s]));
  const togglePreset = (id) => setPicked((set) => { const n = new Set(set); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  function add(e) {
    e.preventDefault();
    const s = typed.trim().toUpperCase();
    if (!s) return;
    if (demo && !meta.watchlist.includes(s)) { setError(`Demo mode has made-up prices only for ${meta.watchlist.join(', ')}.`); return; }
    if (symbols.length >= 10) { setError('Follow at most 10 stocks.'); return; }
    if (!symbols.includes(s)) setSymbols([...symbols, s]);
    setTyped(''); setError('');
  }

  async function go() {
    setBusy(true); setError('');
    try {
      onDone(await api('/scoreboard', { symbols, interval, presets: mode === 'all' ? null : [...picked],
        settings: current ? current.settings : { ...spec.settings, product: 'intraday' } }));
    } catch (e) { setError(e.message); }
    setBusy(false);
  }

  const problem = !symbols.length ? 'Pick at least one stock.' : mode === 'pick' && !picked.size ? 'Pick at least one strategy, or choose all.' : '';
  return (
    <div className="results">
      <fieldset className="group">
        <legend>1 · Stocks to follow ({symbols.length} of 10)</legend>
        <div className="pick-list">
          {all.map((s) => (
            <label key={s} className="check"><input type="checkbox" checked={symbols.includes(s)} onChange={() => toggle(s)}
              disabled={!symbols.includes(s) && symbols.length >= 10} /> {s}</label>
          ))}
        </div>
        <form className="row end" onSubmit={add} noValidate>
          <Field label="Add another stock" hint={TERMS.symbol} className="grow">
            {(a) => <input {...a} value={typed} maxLength={30} placeholder="e.g. MARUTI" onChange={(e) => setTyped(e.target.value.toUpperCase())} />}
          </Field>
          <button type="submit">Add</button>
        </form>
      </fieldset>

      <fieldset className="group">
        <legend>2 · Candle size</legend>
        <Field label="Each strategy decides once per candle" hint={`${TERMS.candle} ${current ? 'Fixed once started (reset to change it).' : ''}`}>
          {(a) => (
            <select {...a} value={interval} disabled={!!current} onChange={(e) => setInterval_(e.target.value)}>
              {INTERVALS.map((i) => <option key={i} value={i}>{CANDLES[i]}</option>)}
            </select>
          )}
        </Field>
      </fieldset>

      <fieldset className="group">
        <legend>3 · Strategies</legend>
        <label className="check"><input type="radio" name="sb-mode" checked={mode === 'all'} onChange={() => setMode('all')} />
          All {usable.length} strategies that can trade intraday (recommended)</label>
        <label className="check"><input type="radio" name="sb-mode" checked={mode === 'pick'} onChange={() => setMode('pick')} />
          Let me choose ({picked.size} chosen)</label>
        {mode === 'pick' && (
          <>
            <Field label="Search strategies">
              {(a) => <input {...a} value={find} onChange={(e) => setFind(e.target.value)} placeholder="e.g. breakout" />}
            </Field>
            <div className="preset-pick-list" role="group" aria-label="Strategies to follow">
              {shown.map((p) => (
                <label key={p.id} className="check"><input type="checkbox" checked={picked.has(p.id)} onChange={() => togglePreset(p.id)} />
                  <span>{p.name} <span className="hint">· {p.why}</span></span></label>
              ))}
              {!shown.length && <span className="hint">No strategy matches “{find}”.</span>}
            </div>
          </>
        )}
        <p className="hint">A coin-flip strategy (random entries) and buy-and-hold are always added for comparison.</p>
      </fieldset>

      {!current && <p className="hint">
        Pretend money: {money(spec.settings.capital)} for each strategy on each stock, risk {spec.settings.risk_pct}% a trade,
        stop {spec.settings.stop_pct}%, target {spec.settings.target_pct ? `${spec.settings.target_pct}%` : 'none'}
        {spec.settings.allow_short ? ', short selling on' : ', buying only'} (from your settings in Pick a strategy).
      </p>}
      {error && <Notice kind="error">{error}</Notice>}
      {problem && <Notice kind="warn">{problem}</Notice>}
      <div className="next">
        {onCancel && <button onClick={onCancel}>Cancel</button>}
        <button className="primary big-btn" disabled={busy || !!problem} onClick={go}>
          {busy ? 'Starting…' : current ? 'Save changes' : 'Start the scoreboard'}
        </button>
      </div>
    </div>
  );
}

function Board({ view, reload, onEdit, sample = false }) {
  const [all, setAll] = useState(false);
  const [daily, setDaily] = useState(null);
  const [confirm, setConfirm] = useState(false);
  const [msg, setMsg] = useState('');
  const s = view.settings;
  const rows = all ? view.rows : view.rows.slice(0, SHOWN);
  const enough = view.rows.filter((r) => !r.too_early).length;

  async function reset() {
    try { await api('/scoreboard', null, 'DELETE'); setConfirm(false); reload(); } catch (e) { setMsg(e.message); }
  }
  const showDaily = () => api('/scoreboard/daily').then(setDaily).catch((e) => setMsg(e.message));

  return (
    <div className="results">
      <p className="summary">
        {sample ? 'This sample followed' : 'Following'} <b>{s.symbols.join(', ')}</b> on {CANDLE_ADJ[s.interval]} candles {sample ? 'from' : 'since'} {time(s.started)}.
        {view.last_step ? ` Last ${sample ? 'candle' : 'checked'} ${time(view.last_step)}.` : ' Waiting for the first finished candle.'}
      </p>
      <Notice kind="info" title="How to read this.">
        A strategy needs at least {view.min_days} market days and {view.min_trades} trades before its result means much;
        until then it says “Too early to judge”. {enough ? `${enough} ${enough === 1 ? 'has' : 'have'} enough so far.` : 'None has enough yet.'}
        {' '}Results so far do not promise future results.
      </Notice>
      {Object.keys(view.errors || {}).length > 0 && (
        <Notice kind="warn" title="Some stocks could not be updated:">
          <ul className="issues">{Object.entries(view.errors).map(([k, v]) => <li key={k}><b>{k}</b>: {v}</li>)}</ul>
        </Notice>
      )}
      {view.gaps.length > 0 && (
        <Notice kind="warn" title="Gaps:">
          <ul className="issues">
            {view.gaps.map((g) => <li key={g.start}>{g.words} from {time(g.start)} to {time(g.end)}. No new trades were opened in this gap; stops and targets still counted.</li>)}
          </ul>
        </Notice>
      )}
      {msg && <Notice kind="error">{msg}</Notice>}

      {!view.rows.length ? <Empty title="No strategies yet." /> : (
        <div className="table-wrap">
          <table className="rank-table">
            <caption className="sr-only">Strategies ranked by result after charges</caption>
            <thead>
              <tr>
                <th>#</th><th>Strategy</th><th className="num" title="After charges, including open trades at the last price">Result after charges</th>
                <th className="num">Trades</th><th className="num opt" title={TERMS.win_rate}>Won</th>
                <th className="num opt" title={TERMS.drawdown}>Biggest drop</th><th className="num opt">Days</th><th className="opt">So far</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.preset}>
                  <td>{r.rank}</td>
                  <td className="wrap">{r.name}<span className="only-phone"><br /><span className={`pill ${r.too_early ? 'early' : ''}`}>{r.too_early ? 'Too early to judge' : r.verdict}</span></span></td>
                  <td className="num">{signedMoney(r.result)} <span className="hint">({pct(r.return_pct)})</span></td>
                  <td className="num">{r.trades}{r.open_trades ? <span className="hint"> +{r.open_trades} open</span> : ''}</td>
                  <td className="num opt">{r.win_rate == null ? '–' : `${r.win_rate}%`}</td>
                  <td className="num opt">{r.biggest_drop_pct}%</td>
                  <td className="num opt">{r.days_running}</td>
                  <td className="verdict opt">{r.too_early ? <span className="pill early">{r.verdict}</span> : r.verdict}</td>
                </tr>
              ))}
              {view.comparisons.map((c) => (
                <tr key={c.kind} className="compare-row">
                  <td aria-label="comparison">–</td>
                  <td className="wrap">{c.name}</td>
                  <td className="num">{signedMoney(c.result)} <span className="hint">({pct(c.return_pct)})</span></td>
                  <td className="num">{c.trades ?? '–'}</td>
                  <td className="num opt">{c.win_rate == null ? '–' : `${c.win_rate}%`}</td>
                  <td className="num opt">{c.biggest_drop_pct == null ? '–' : `${c.biggest_drop_pct}%`}</td>
                  <td className="num opt">{c.days_running ?? '–'}</td>
                  <td className="verdict opt">{c.kind === 'random' ? 'For comparison: entries by coin flip' : c.verdict}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {view.rows.length > SHOWN && (
        <button onClick={() => setAll(!all)}>{all ? `Show the top ${SHOWN} only` : `Show all ${view.rows.length}`}</button>
      )}

      <div className="row">
        <button onClick={showDaily}>Show the daily summary</button>
        <a className="button-link" href="/api/scoreboard/daily.csv" download>Download the daily summary (CSV)</a>
        {!sample && <button onClick={onEdit}>Change stocks or strategies</button>}
        {sample ? null : !confirm ? <button onClick={() => setConfirm(true)}>Reset…</button> : (
          <span className="row">
            <span>Delete every scoreboard trade and start again?</span>
            <button onClick={reset}>Yes, reset</button><button onClick={() => setConfirm(false)}>No</button>
          </span>
        )}
      </div>
      {daily && (daily.length ? (
        <div className="table-wrap tall">
          <table>
            <caption className="sr-only">Daily summary</caption>
            <thead><tr><th>Date</th><th>Strategy</th><th className="num">Trades</th><th className="num">Result after charges</th><th className="num">Charges</th></tr></thead>
            <tbody>
              {daily.map((d) => (
                <tr key={`${d.date}${d.preset}`}><td>{d.date}</td><td>{d.name}</td><td className="num">{d.trades}</td>
                  <td className="num">{signedMoney(d.result)}</td><td className="num">{money(d.charges)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <Empty title="No closed trades yet." />)}
      <p className="hint">{view.note}</p>
    </div>
  );
}
