import { useCallback, useEffect, useRef, useState } from 'react';
import { api, money, pct, time } from './api.js';
import { ChartLegend, PriceChart } from './Chart.jsx';
import { Field, Loading, Notice, PriceSource } from './ui.jsx';
import { symbolError } from './validate.js';
import { CANDLES, TERMS } from './words.js';

const CHART_DAYS = { '1m': 2, '5m': 3, '15m': 5, '30m': 10, '1d': 200 };

/** Type to search; suggestions come from the data source (any NSE stock with real data). Arrow keys move. */
function StockSearch({ meta, status, onPick }) {
  const [typed, setTyped] = useState('');
  const [error, setError] = useState('');
  const [hits, setHits] = useState([]);
  const [active, setActive] = useState(-1);
  const seq = useRef(0);

  useEffect(() => {
    const q = typed.trim();
    if (!q) { setHits([]); return undefined; }
    const n = ++seq.current;
    const t = setTimeout(() => api(`/search?q=${encodeURIComponent(q)}`)
      .then((r) => { if (n === seq.current) { setHits(r); setActive(-1); } }).catch(() => setHits([])), 200);
    return () => clearTimeout(t);
  }, [typed]);

  function pick(sym) {
    const err = symbolError(sym, status?.provider === 'demo' ? meta.watchlist : null);
    setError(err);
    if (!err) { onPick(sym.trim().toUpperCase()); setTyped(''); setHits([]); }
  }
  function key(e) {
    if (!hits.length) return;
    if (e.key === 'ArrowDown') { e.preventDefault(); setActive((a) => Math.min(hits.length - 1, a + 1)); }
    if (e.key === 'ArrowUp') { e.preventDefault(); setActive((a) => Math.max(-1, a - 1)); }
    if (e.key === 'Escape') setHits([]);
  }
  return (
    <form className="row end" onSubmit={(e) => { e.preventDefault(); pick(active >= 0 ? hits[active].symbol : typed); }} noValidate>
      <Field label="Search for a stock" hint={`${TERMS.symbol} Type a few letters of the symbol or the company name.`}
        error={error} className="grow search-box">
        {(a) => (
          <>
            <input {...a} value={typed} placeholder="e.g. MARUTI" autoCapitalize="characters" maxLength={30} autoComplete="off"
              role="combobox" aria-expanded={hits.length > 0} aria-controls="stock-suggest" aria-autocomplete="list"
              aria-activedescendant={active >= 0 ? `sug-${hits[active]?.symbol}` : undefined}
              onKeyDown={key} onChange={(e) => { setTyped(e.target.value.toUpperCase()); setError(''); }} />
            {hits.length > 0 && (
              <ul className="suggest" id="stock-suggest" role="listbox" aria-label="Matching stocks">
                {hits.map((h, i) => (
                  <li key={h.symbol} role="presentation">
                    <button type="button" role="option" id={`sug-${h.symbol}`} aria-selected={i === active} tabIndex={-1}
                      onMouseDown={(e) => e.preventDefault()} onClick={() => pick(h.symbol)}>
                      <b>{h.symbol}</b><span className="name">{h.name}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </Field>
      <button type="submit">Use this stock</button>
    </form>
  );
}

/** A large chart of the chosen stock that refreshes while the market is open (finished candles only). */
function LiveChart({ symbol, spec, status }) {
  const [interval, setInterval_] = useState(spec.interval === '30m' ? '15m' : spec.interval);
  const [data, setData] = useState(null);
  const [quote, setQuote] = useState(null);
  const [error, setError] = useState('');
  const load = useCallback(() => {
    api('/chart', { strategy: spec.strategy, params: spec.params, custom: spec.custom, filters: spec.filters,
      interval, symbol, days: CHART_DAYS[interval] })
      .then((d) => { setData(d); setError(''); }).catch((e) => { setError(e.message); });
    api(`/quotes?symbols=${encodeURIComponent(symbol)}`).then((q) => setQuote(q[symbol] || null)).catch(() => setQuote(null));
  }, [symbol, interval, spec.strategy, spec.params, spec.custom, spec.filters]);
  useEffect(() => {
    setData(null);
    load();
    const t = setInterval(() => { if (!document.hidden && status?.market_open) load(); }, 30000);
    return () => clearInterval(t);
  }, [load, status?.market_open]);
  const last = data?.candles?.[data.candles.length - 1];
  const change = quote?.prev_close ? (quote.price / quote.prev_close - 1) * 100 : null;
  return (
    <div className="panel-card">
      <div className="card-head">
        <div className="quote-line">
          <h3>{symbol}</h3>
          {quote && <span className="big-number">{money(quote.price)}</span>}
          {change != null && <span className={change >= 0 ? 'up' : 'down'}><span aria-hidden="true">{change >= 0 ? '▲' : '▼'}</span> {pct(change)} today</span>}
        </div>
        <div className="chart-tools">
          <Field label="Candle size">
            {(a) => (
              <select {...a} value={interval} onChange={(e) => setInterval_(e.target.value)}>
                {['1m', '5m', '15m', '1d'].map((i) => <option key={i} value={i}>{CANDLES[i]}</option>)}
              </select>
            )}
          </Field>
        </div>
      </div>
      {quote && <PriceSource q={quote} />}
      {error && <Notice kind="error" action={<button onClick={load}>Try again</button>}>{error}</Notice>}
      {!data && !error && <Loading>Loading the chart…</Loading>}
      {data && (
        <>
          <PriceChart big candles={data.candles} lines={data.lines} label={`Price chart of ${symbol}`} />
          <ChartLegend lines={data.lines} />
          <p className="hint">
            Last candle {last ? time(last.ts) : '–'}. {status?.market_open ? 'Updates every 30 seconds while the market is open.' : 'The market is closed.'}
          </p>
          {data.data_warnings?.length > 0 && <Notice kind="warn" title="About this data:"><ul className="issues">{data.data_warnings.map((w) => <li key={w}>{w}</li>)}</ul></Notice>}
        </>
      )}
    </div>
  );
}

export default function StockStep({ meta, symbol, setSymbol, go, status, spec }) {
  const [quotes, setQuotes] = useState(null);
  const [error, setError] = useState('');

  const load = () => {
    setError('');
    api(`/quotes?symbols=${encodeURIComponent(meta.watchlist.join(','))}`)
      .then(setQuotes).catch((e) => { setError(e.message); setQuotes({}); });
  };
  useEffect(load, [meta.watchlist]);

  return (
    <section className="step">
      <header className="step-head">
        <h2>Step 1 · Pick a stock</h2>
        <p className="lead">A <b>stock</b> is a small piece of a company. Pick one to try your trading rule on.</p>
      </header>

      <StockSearch meta={meta} status={status} onPick={setSymbol} />
      {status?.provider === 'demo' && (
        <p className="hint">Demo mode only has made-up prices for the {meta.watchlist.length} stocks below. Real data (see Help → Data) works with any NSE stock.</p>
      )}

      <LiveChart symbol={symbol} spec={spec} status={status} />

      <h3>Popular stocks</h3>
      {error && <Notice kind="error" action={<button onClick={load}>Try again</button>}>{error}</Notice>}
      {!quotes && <Loading>Getting prices…</Loading>}
      {quotes && Object.values(quotes)[0] && <PriceSource q={Object.values(quotes)[0]} />}
      {quotes && (
        <ul className="stock-grid" aria-label="Popular stocks">
          {meta.watchlist.map((s) => {
            const q = quotes[s];
            const change = q?.prev_close ? (q.price / q.prev_close - 1) * 100 : null;
            return (
              <li key={s}>
                <button className={`stock ${s === symbol ? 'chosen' : ''}`} aria-pressed={s === symbol}
                  onClick={() => setSymbol(s)}>
                  <span className="stock-name">{s === symbol && <span aria-hidden="true">✓ </span>}{s}</span>
                  <span className="stock-price">{q ? money(q.price) : 'No price'}</span>
                  {change != null && (
                    <span className={`stock-change ${change >= 0 ? 'up' : 'down'}`}>
                      <span aria-hidden="true">{change >= 0 ? '▲' : '▼'}</span> {pct(change)} <span className="sr-only">since yesterday</span>
                    </span>
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      )}

      <div className="next">
        <span>You picked <b>{symbol}</b>.</span>
        <button className="primary" onClick={() => go('strategy')}>Next: pick a strategy →</button>
      </div>
    </section>
  );
}
