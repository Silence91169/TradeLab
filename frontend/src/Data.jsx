import { useEffect, useState } from 'react';
import { api, time } from './api.js';
import { clock, Field, FeedChip, Loading, Notice, RunItYourself } from './ui.jsx';
import { CANDLE_ADJ, CANDLES } from './words.js';

const SOURCES = {
  demo: 'Demo: made-up prices so you can learn safely.',
  csv: 'CSV: prices you imported yourself. Not live.',
  upstox: 'Upstox: real NSE prices.',
};
const MAX = 20_000_000;

export default function Data({ symbol, spec, provider, status, go }) {
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  async function upload(e) {
    const input = e.target;
    const file = input.files[0];
    if (!file) return;
    setMsg(null);
    if (!/\.csv$/i.test(file.name)) { setMsg({ kind: 'error', text: 'Pick a .csv file.' }); input.value = ''; return; }
    if (file.size === 0) { setMsg({ kind: 'error', text: 'That file is empty. Pick a CSV with candle rows.' }); input.value = ''; return; }
    if (file.size > MAX) { setMsg({ kind: 'error', text: 'That file is bigger than 20 MB. Split it into smaller files.' }); input.value = ''; return; }
    setBusy(true);
    try {
      const r = await api('/import', { symbol, interval: spec.interval, text: await file.text() });
      setMsg({ kind: 'ok', text: `Imported ${r.rows} candles for ${symbol} (${CANDLES[spec.interval]}).${r.notes?.length ? ' ' + r.notes.join(' ') : ''}` });
    } catch (err) { setMsg({ kind: 'error', text: err.message }); }
    setBusy(false);
    input.value = '';
  }
  return (
    <section className="step">
      <header className="step-head">
        <h2>Data</h2>
        <p className="lead">Where the prices come from.</p>
      </header>
      <div className="panel-card">
        <p>Now using: <b>{SOURCES[provider] || provider || 'unknown (server offline)'}</b></p>
        {status?.public_demo
          ? <p className="hint">This public demo only has made-up prices. <button className="link" onClick={() => go('getlive')}>How to get live data</button></p>
          : <p className="hint">To use real NSE prices, <button className="link" onClick={() => go('connect')}>connect live data</button> with your Upstox token.</p>}
      </div>
      <FeedPanel marketOpen={status?.market_open} />
      <DataCheck symbol={symbol} interval={spec.interval} />
      <div className="panel-card">
        <h3>Import your own candles</h3>
        <p>For <b>{symbol}</b> with <b>{CANDLE_ADJ[spec.interval]}</b> candles. The file needs these columns:</p>
        <pre className="code">ts,open,high,low,close,volume{'\n'}2026-12-01 09:15,100,101,99.5,100.5,12000</pre>
        <p className="hint">Times without a time zone are read as India time. Imported data is used only when DATA_PROVIDER=csv.</p>
        {status?.public_demo ? <RunItYourself go={go}>Importing files is switched off on the public demo.</RunItYourself> : (
          <Field label="Choose a CSV file">
            {(a) => <input {...a} type="file" accept=".csv,text/csv" onChange={upload} disabled={busy} />}
          </Field>
        )}
        {busy && <Loading>Importing…</Loading>}
        {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
      </div>
    </section>
  );
}

const MARK = { true: ['✓', 'ok', 'OK'], false: ['✕', 'bad', 'Problem'], null: ['?', 'unknown', 'Not known'] };

/** Step-by-step check of the data source. Shows no secrets. */
function DataCheck({ symbol, interval }) {
  const [r, setR] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function run() {
    setBusy(true); setError('');
    try { setR(await api(`/data-check?symbol=${encodeURIComponent(symbol)}&interval=${interval}&days=5`)); } catch (e) { setError(e.message); setR(null); }
    setBusy(false);
  }
  return (
    <section className="panel-card" aria-labelledby="check-h">
      <h3 id="check-h">Check my data</h3>
      <p className="hint">Checks where prices come from, the last price and its time, the last 5 days of {CANDLE_ADJ[interval]} candles of {symbol},
        holidays and signs of splits. It never shows your token.</p>
      <button className="primary" onClick={run} disabled={busy}>{busy ? 'Checking…' : 'Check my data'}</button>
      {busy && <Loading>Checking the data source…</Loading>}
      {error && <Notice kind="error" action={<button onClick={run}>Try again</button>}>{error}</Notice>}
      {r && (
        <>
          <ul className="check-list" aria-label="Data check results">
            {r.steps.map((s) => {
              const [icon, cls, word] = MARK[String(s.ok)];
              return (
                <li key={s.name} className={cls}>
                  <span className="check-icon" aria-hidden="true">{icon}</span>
                  <span><b>{s.name}:</b> {s.words}<span className="sr-only"> ({word})</span></span>
                </li>
              );
            })}
          </ul>
          {r.issues.length > 0 && (
            <Notice kind="warn" title="What the data check found:">
              <ul className="issues">{r.issues.map((i) => <li key={i.kind}>{i.words}</li>)}</ul>
            </Notice>
          )}
          {r.calendar?.special_sessions?.length > 0 && (
            <p className="hint">Special sessions: {r.calendar.special_sessions.map((s) => `${s.name} on ${s.date} (${s.start}–${s.end})`).join('; ')}.</p>
          )}
          {r.requests && <p className="hint">Upstox requests this run: {r.requests.made}. TradeLab stays under {r.requests.limits['1s']} a second and {r.requests.limits['60s']} a minute.</p>}
          <p className="hint">Checked {time(r.checked_at)}. To compare prices with your broker by hand, follow DATA_CHECK.md.</p>
        </>
      )}
    </section>
  );
}

/** The live price feed: connected or not, last tick, reconnects. */
function FeedPanel({ marketOpen }) {
  const [f, setF] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const load = () => api('/feed').then((x) => { setF(x); setError(''); }).catch((e) => setError(e.message));
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, []);
  return (
    <section className="panel-card" aria-labelledby="feed-h">
      <h3 id="feed-h">Live price feed</h3>
      {error && <Notice kind="error">{error}</Notice>}
      {!f && !error && <Loading>Checking the feed…</Loading>}
      {f && (
        <>
          <FeedChip feed={f} marketOpen={marketOpen} />
          {['demo', 'csv'].includes(f.state) ? (
            <p className="hint">There is no live feed with {f.state === 'demo' ? 'demo' : 'imported'} data. With real data TradeLab
              follows your stocks through the Upstox WebSocket and falls back to asking every 30 seconds when it drops.</p>
          ) : (
            <ul className="issues">
              <li>Connection: <b>{f.state}</b> ({f.mode}).</li>
              <li>Last tick received {clock(f.last_tick_at)}; newest trade time {clock(f.last_trade_at)}.</li>
              <li>{f.ticks} ticks, {f.minutes_built ?? 0} one-minute candles built; {f.reconnects} reconnects, {f.silences} silent spells.</li>
              <li>{f.late_ticks} late and {f.duplicate_ticks} repeated ticks ignored. Stocks in sync: {f.in_sync?.length ? f.in_sync.join(', ') : 'none yet'}.</li>
              {f.last_error && <li>Last problem: {f.last_error}</li>}
            </ul>
          )}
          <p className="hint">A price is called live only while the feed is connected, NSE is open and the tick is under a minute old.</p>
        </>
      )}
    </section>
  );
}
