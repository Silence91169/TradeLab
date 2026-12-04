import { useEffect, useRef, useState } from 'react';
import { createChart, LineSeries } from 'lightweight-charts';
import { api, pct, signedMoney } from './api.js';
import { chartOptions, LINE_COLORS } from './Chart.jsx';
import { useThemeVersion } from './theme.js';
import { Progress } from './jobs.jsx';
import { Empty, Field, Loading, Notice, NumberField } from './ui.jsx';
import { problems, SYMBOL_RE } from './validate.js';
import { CANDLE_ADJ, TERMS } from './words.js';
import { strategyName } from './Backtest.jsx';

const t = (iso) => Math.floor(Date.parse(iso) / 1000) + 19800;

function EquityLines({ items }) {
  const box = useRef(null);
  const themeV = useThemeVersion();
  useEffect(() => {
    const chart = createChart(box.current, chartOptions());
    items.forEach((it, n) => chart.addSeries(LineSeries, { color: LINE_COLORS[n], lineWidth: 2, lastValueVisible: false, priceLineVisible: false })
      .setData(it.equity.map((e) => ({ time: t(e.ts), value: e.value }))));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [items, themeV]);
  return <div className="chart small" ref={box} role="img" aria-label={`Pretend money over time for ${items.map((i) => i.name).join(', ')}`} />;
}

function SideBySide({ meta, spec, symbol, days, compare, setCompare }) {
  const [out, setOut] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [pick, setPick] = useState('');
  const currentName = strategyName(meta, spec);
  const add = (item) => setCompare((c) => (c.length >= 4 || c.some((x) => x.key === item.key) ? c : [...c, item]));
  const issues = problems(meta, spec);

  async function run() {
    setBusy(true); setError('');
    try {
      setOut(await api('/compare', { symbol, days, interval: spec.interval, settings: spec.settings,
        items: compare.map(({ name, strategy, params, filters, custom }) => ({ name, strategy, params, filters, custom })) }));
    } catch (e) { setError(e.message); setOut(null); }
    setBusy(false);
  }

  return (
    <section className="panel-card" aria-labelledby="cmp-h">
      <h3 id="cmp-h">Compare 2 to 4 strategies side by side</h3>
      <p className="hint">All of them are tested on the same {days} days of {symbol} with {CANDLE_ADJ[spec.interval]} candles and your money settings.</p>
      {compare.length === 0 ? <Empty title="Nothing to compare yet">Add your current strategy, pick from the list, or use “Add to compare” in the Strategy Finder.</Empty> : (
        <ol className="compare-list">
          {compare.map((c, n) => (
            <li key={c.key}>
              <span className="key line" style={{ background: LINE_COLORS[n] }} aria-hidden="true" /> <span className="grow">{c.name}</span>
              <button className="small icon" aria-label={`Remove ${c.name} from the compare list`} onClick={() => setCompare(compare.filter((x) => x.key !== c.key))}>✕</button>
            </li>
          ))}
        </ol>
      )}
      <div className="row end">
        <button disabled={compare.length >= 4 || issues.length > 0 || compare.some((x) => x.key === JSON.stringify(spec))}
          onClick={() => add({ key: JSON.stringify(spec), name: currentName, strategy: spec.strategy, params: spec.params, filters: spec.filters, custom: spec.custom })}>
          + Add my current strategy
        </button>
        <Field label="Or add a ready-made one" className="grow">
          {(a) => (
            <select {...a} value={pick} disabled={compare.length >= 4} onChange={(e) => {
              const p = meta.presets.find((x) => x.id === e.target.value);
              if (p) add({ key: p.id, name: p.name, strategy: p.idea, params: p.params, filters: p.filters });
              setPick('');
            }}>
              <option value="">Choose…</option>
              {meta.presets.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          )}
        </Field>
      </div>
      {compare.length >= 4 && <p className="hint">The list is full (4). Remove one to add another.</p>}
      <button className="primary" disabled={busy || compare.length < 2} onClick={run}>
        {busy ? 'Comparing…' : compare.length < 2 ? 'Add at least 2 to compare' : `Compare ${compare.length} strategies`}
      </button>
      {busy && <Loading>Testing {compare.length} strategies…</Loading>}
      {error && <Notice kind="error" action={<button onClick={run}>Try again</button>}>{error}</Notice>}
      {out && (
        <>
          <div className="table-wrap">
            <table>
              <caption className="sr-only">Side-by-side results</caption>
              <thead><tr><th scope="col">Strategy</th><th scope="col">Result</th><th scope="col">Return</th><th scope="col">Trades</th>
                <th scope="col">Win rate</th><th scope="col">Biggest drop</th><th scope="col">Charges</th></tr></thead>
              <tbody>
                {out.items.map((it, n) => (
                  <tr key={n}>
                    <td><span className="key line" style={{ background: LINE_COLORS[n] }} aria-hidden="true" /> {it.name}</td>
                    <td>{signedMoney(it.metrics.net_pnl)}</td><td>{pct(it.metrics.return_pct)}</td><td>{it.metrics.trades}</td>
                    <td>{it.metrics.win_rate}%</td><td>{it.metrics.max_drawdown_pct}%</td><td>{signedMoney(-it.metrics.total_charges)}</td>
                  </tr>
                ))}
                <tr><td>Just buying and holding {symbol}</td><td>–</td><td>{pct(out.buy_hold_pct)}</td><td>1</td><td>–</td><td>–</td><td>–</td></tr>
              </tbody>
            </table>
          </div>
          {out.items.some((i) => i.metrics.trades < 30) && <Notice kind="warn">Some of these made fewer than 30 trades. That is too few to tell skill from luck. Test more days.</Notice>}
          <h4>Pretend money over time</h4>
          <EquityLines items={out.items} />
        </>
      )}
    </section>
  );
}

function ManyStocks({ meta, spec, days, watchlist, setWatchlist, across, status }) {
  const { job, error, start, stop, running } = across;
  const symbols = [...new Set(watchlist.split(',').map((s) => s.trim().toUpperCase()).filter(Boolean))];
  const bad = symbols.filter((s) => !SYMBOL_RE.test(s));
  const notDemo = status?.provider === 'demo' ? symbols.filter((s) => !meta.watchlist.includes(s)) : [];
  const listError = !symbols.length ? 'Type at least one stock symbol' : symbols.length > 30 ? 'Use 30 stocks or fewer'
    : bad.length ? `Not a stock symbol: ${bad.slice(0, 3).join(', ')}`
      : notDemo.length ? `Demo mode has no prices for ${notDemo.slice(0, 3).join(', ')}` : '';
  const issues = problems(meta, spec);
  const r = job?.state === 'done' ? job.result : null;
  const rows = r ? [...r.rows].sort((a, b) => (b.return_pct ?? -1e9) - (a.return_pct ?? -1e9)) : [];
  return (
    <section className="panel-card" aria-labelledby="many-h">
      <h3 id="many-h">Test {strategyName(meta, spec)} on many stocks</h3>
      <p className="hint">A rule that only works on one stock is probably luck. See how your current strategy does on each stock in a list.</p>
      <Field label="Stocks" hint="Symbols separated by commas, up to 30." error={listError}>
        {(a) => <input {...a} value={watchlist} disabled={running} onChange={(e) => setWatchlist(e.target.value.toUpperCase())} />}
      </Field>
      {issues.length > 0 && <Notice kind="warn">Your strategy settings need fixing in step 2 first.</Notice>}
      <button className="primary" disabled={running || !!listError || issues.length > 0}
        onClick={() => start('/across', { ...spec, symbols, days })}>
        {running ? 'Testing…' : `Test on ${symbols.length} stock${symbols.length === 1 ? '' : 's'} (${days} days each)`}
      </button>
      <Progress job={job} onStop={stop} what="Many-stock test" />
      {error && <Notice kind="error">{error}</Notice>}
      {job?.state === 'error' && <Notice kind="error">{job.error}</Notice>}
      {job?.state === 'cancelled' && <Notice kind="info">You stopped the test. Press the button to start again.</Notice>}
      {r && (
        <>
          <Notice kind="info">{r.summary}</Notice>
          <div className="table-wrap">
            <table>
              <caption className="sr-only">Results per stock</caption>
              <thead><tr><th scope="col">Stock</th><th scope="col">Return</th><th scope="col">Buy and hold</th><th scope="col">Trades</th><th scope="col">Biggest drop</th></tr></thead>
              <tbody>{rows.map((x) => x.error
                ? <tr key={x.symbol}><td>{x.symbol}</td><td colSpan={4} className="wrap">⚠ {x.error}</td></tr>
                : <tr key={x.symbol}><td>{x.symbol}</td><td>{pct(x.return_pct)}</td><td>{pct(x.buy_hold_pct)}</td><td>{x.trades}</td><td>{x.max_drawdown_pct}%</td></tr>)}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}

export default function CompareStep(props) {
  const { days, setDays, go } = props;
  const daysError = days === '' || !Number.isInteger(days) ? 'Type a whole number of days' : days < 2 ? 'Use at least 2 days' : days > 750 ? 'Use 750 days or fewer' : '';
  return (
    <section className="step">
      <header className="step-head">
        <h2>Compare</h2>
        <p className="lead">Put strategies next to each other, or try one strategy on many stocks. Results are from past prices only.</p>
      </header>
      <NumberField label="Days to test" hint={TERMS.days} value={days} min={2} max={750} step={1} error={daysError} onChange={setDays} />
      {!daysError && <SideBySide {...props} />}
      {!daysError && <ManyStocks {...props} />}
      <div className="next">
        <button onClick={() => go('finder')}>← Find a strategy</button>
        <button className="primary" onClick={() => go('test')}>Test my current strategy →</button>
      </div>
    </section>
  );
}
