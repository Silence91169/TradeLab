import { useCallback, useEffect, useRef, useState } from 'react';
import { api, money, price, time } from './api.js';
import { ChartLegend, PriceChart } from './Chart.jsx';
import { Empty, Field, Loading, Notice } from './ui.jsx';
import { problems, SYMBOL_RE } from './validate.js';
import { CANDLE_ADJ, TERMS } from './words.js';
import { RuleSays } from './Paper.jsx';
import { strategyName } from './Backtest.jsx';
import Screener from './Screener.jsx';

export default function Signals({ meta, spec, symbol, setSymbol, watchlist, setWatchlist, go, status }) {
  const [rows, setRows] = useState(null);
  const [candles, setCandles] = useState(null); // { candles, lines } or { error }
  const [auto, setAuto] = useState(true);
  const [error, setError] = useState('');
  const [updated, setUpdated] = useState('');
  const [busy, setBusy] = useState(false);
  const [alerts, setAlerts] = useState(typeof Notification !== 'undefined' ? Notification.permission : 'unsupported');
  const seen = useRef(new Set());
  const symbols = [...new Set(watchlist.split(',').map((s) => s.trim().toUpperCase()).filter(Boolean))];
  const bad = symbols.filter((s) => !SYMBOL_RE.test(s));
  const notDemo = status?.provider === 'demo' ? symbols.filter((s) => !meta.watchlist.includes(s)) : [];
  const listError = !symbols.length ? 'Type at least one stock symbol'
    : symbols.length > 30 ? `You have ${symbols.length} stocks; use 30 or fewer`
      : bad.length ? `Not a stock symbol: ${bad.slice(0, 3).join(', ')}`
        : notDemo.length ? `Demo mode has no prices for ${notDemo.slice(0, 3).join(', ')}. Use: ${meta.watchlist.join(', ')}` : '';
  const issues = problems(meta, spec);
  const key = JSON.stringify([spec, symbols, symbol]);
  const blocked = !!listError || issues.length > 0;

  const refresh = useCallback(async () => {
    if (blocked) return;
    setBusy(true);
    try {
      const [spec_, list, sym] = JSON.parse(key);
      const [scan, bars] = await Promise.all([
        api('/scan', { ...spec_, symbols: list }),
        api('/chart', { ...spec_, symbol: sym, days: spec_.interval === '1d' ? 200 : 3 }).catch((e) => ({ error: e.message })),
      ]);
      setRows(scan); setCandles(bars); setError(''); setUpdated(new Date().toLocaleTimeString());
      scan.forEach((r) => {
        const id = `${r.symbol}|${r.action}|${r.candle}`;
        if ((r.action === 'BUY' || r.action === 'SHORT') && !r.stale && !seen.current.has(id)) {
          seen.current.add(id);
          if (typeof Notification !== 'undefined' && Notification.permission === 'granted') {
            new Notification(`Your rule says ${r.action === 'BUY' ? 'BUY' : 'SELL SHORT'}: ${r.symbol}`, { body: `Price ${r.price}, stop ${r.stop}. Not advice.` });
          }
        }
      });
    } catch (e) { setError(e.message); }
    setBusy(false);
  }, [key, blocked]);

  useEffect(() => {
    const first = setTimeout(refresh, 400);
    const timer = auto ? setInterval(refresh, 30000) : null;
    return () => { clearTimeout(first); clearInterval(timer); };
  }, [refresh, auto]);

  async function enableAlerts() {
    if (typeof Notification === 'undefined') return;
    setAlerts(await Notification.requestPermission());
  }

  return (
    <section className="step">
      <header className="step-head">
        <h2>Watch signals</h2>
        <p className="lead">Checks <b>{strategyName(meta, spec)}</b> on {CANDLE_ADJ[spec.interval]} candles for each stock in your list. It only uses candles that have finished.</p>
      </header>

      {issues.length > 0 && <Notice kind="warn" action={<button onClick={() => go('strategy')}>Go to step 2</button>}>Your strategy settings need fixing before signals can be checked.</Notice>}

      <div className="row end">
        <Field label="Stocks to watch" hint="Symbols separated by commas, up to 30." error={listError} className="grow">
          {(a) => <input {...a} value={watchlist} onChange={(e) => setWatchlist(e.target.value.toUpperCase())} />}
        </Field>
        <button onClick={refresh} disabled={busy || blocked}>{busy ? 'Checking…' : 'Check now'}</button>
      </div>
      <div className="row">
        <label className="check"><input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /> Check again every 30 seconds</label>
        {alerts === 'granted' ? <span className="hint">✓ Browser alerts are on</span>
          : alerts === 'denied' ? <span className="hint">Browser alerts are blocked in your browser settings</span>
            : alerts === 'unsupported' ? null
              : <button className="small" onClick={enableAlerts}>Turn on browser alerts</button>}
        {updated && <span className="hint" aria-live="polite">Last checked {updated}</span>}
      </div>

      {error && <Notice kind="error" action={<button onClick={refresh}>Try again</button>}>{error}</Notice>}
      {!rows && !error && !blocked && <Loading>Checking your stocks…</Loading>}
      {rows && rows.length === 0 && <Empty title="No stocks to check" />}
      {rows && rows.length > 0 && (
        <ul className="signal-list" aria-label="Signals">
          {rows.map((r) => (
            <li key={r.symbol} className={`signal ${r.symbol === symbol ? 'chosen' : ''}`}>
              <button className="link stock-name" onClick={() => setSymbol(r.symbol)} aria-pressed={r.symbol === symbol}
                title="Show this stock on the chart below">{r.symbol}</button>
              <RuleSays row={r} />
              <span className="signal-price">{money(r.price)}</span>
              {r.stop != null && <span className="hint">stop {price(r.stop)}{r.target ? ` · target ${price(r.target)}` : ''} · {r.qty} shares</span>}
              {r.reason && <span className="hint">{r.reason}</span>}
              {r.candle && <span className="hint">candle {time(r.candle)}</span>}
            </li>
          ))}
        </ul>
      )}
      <TelegramStatus status={status} />
      <p className="hint">“Your rule says” is what your chosen rule shows, not advice. To act on a signal with pretend money, pick the stock and open <button className="link" onClick={() => go('practise')}>Practise</button>.</p>

      <Screener spec={spec} symbols={symbols} listError={listError} setSymbol={setSymbol} />

      <h3>{symbol} · {CANDLE_ADJ[spec.interval]} candles</h3>
      {candles?.error ? <Notice kind="error">{candles.error}</Notice>
        : candles?.candles?.length ? <><PriceChart candles={candles.candles} lines={candles.lines} /><ChartLegend lines={candles.lines} /></>
          : <Empty title="No chart yet" />}
    </section>
  );
}

function TelegramStatus({ status }) {
  const [msg, setMsg] = useState(null);
  if (!status) return null;
  const test = () => api('/alerts/test', {}).then(() => setMsg({ kind: 'ok', text: 'Test message sent. Check Telegram.' }))
    .catch((e) => setMsg({ kind: 'error', text: e.message }));
  return (
    <div className="row">
      <span className="hint">{status.public_demo ? 'Telegram alerts: available when you run TradeLab yourself.' : status.telegram
        ? '✓ Telegram alerts are on: new BUY / SELL SHORT signals and practice stop or target hits are sent to your chat.'
        : 'Telegram alerts are off. To turn them on, see “Telegram alerts” in the README.'}</span>
      {status.telegram && <button className="small" onClick={test}>Send a test message</button>}
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
    </div>
  );
}
