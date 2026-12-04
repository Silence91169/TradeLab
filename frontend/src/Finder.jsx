import { useState } from 'react';
import { pct } from './api.js';
import { Progress } from './jobs.jsx';
import { Empty, Field, Notice, NumberField } from './ui.jsx';
import { CANDLES } from './words.js';

const REASON_WORDS = {
  'lost money': 'Lost money on unseen days', 'too few trades': 'Too few trades to judge',
  'big drop': 'Too big a drop', 'one or two lucky trades': 'Carried by one or two lucky trades', 'uneven trades': 'Trades too uneven to rule out luck',
  'not better than luck': 'Not better than random luck', 'fragile settings': 'Stopped working when settings changed a little',
};

/** Tests every suitable preset on the chosen stock, judged only on days it had not seen. */
export default function FinderStep({ meta, spec, symbol, go, finder, usePreset, addToCompare, compare, days: testDays, setDays: setTestDays }) {
  const { job, error, start, stop, running } = finder;
  const [interval, setInterval_] = useState(spec.interval === '1d' ? '1d' : '5m');
  const daily = interval === '1d';
  const [days, setDays] = useState(daily ? 1000 : 60);
  const most = daily ? 2500 : 750;
  const daysError = days === '' || !Number.isInteger(days) ? 'Type a whole number of days'
    : days < 18 ? 'Use at least 18 days' : days > most ? `Use ${most} days or fewer${daily ? '' : ' with intraday candles'}` : '';
  const daysHint = daily
    ? `About 4 years (1000 days) is a good start: a strategy needs 30 trades on unseen days, and multi-day ideas trade rarely.`
    : 'More days give a fairer answer but take longer.';
  const r = job?.state === 'done' ? job.result : null;
  const presets = Object.fromEntries(meta.presets.map((p) => [p.id, p]));

  return (
    <section className="step">
      <header className="step-head">
        <h2>Find a strategy</h2>
        <p className="lead">The Strategy Finder tests every suitable strategy on <b>{symbol}</b>. It chooses on earlier days and then
          checks on later days it has not seen, again and again. It throws out anything that looks lucky. It often finds nothing, and that is useful to know.</p>
      </header>

      <div className="row end">
        <Field label="Candle size" hint="5 minutes for intraday ideas, 1 day for holding a few days.">
          {(a) => (
            <select {...a} value={interval} disabled={running} onChange={(e) => { setInterval_(e.target.value); setDays(e.target.value === '1d' ? 1000 : 60); }}>
              {['5m', '15m', '30m', '1d'].map((i) => <option key={i} value={i}>{CANDLES[i]}</option>)}
            </select>
          )}
        </Field>
        <NumberField label="Days of history" hint={daysHint} value={days} min={18} max={most} step={1}
          error={daysError} onChange={setDays} />
        <button className="primary big-btn" disabled={running || !!daysError}
          onClick={() => start('/finder', { symbol, interval, days, settings: spec.settings })}>
          {running ? 'Searching…' : `Find strategies for ${symbol}`}
        </button>
      </div>
      <p className="hint">Uses your money and safety settings from step 2 (stop loss {spec.settings.stop_pct}%, target {spec.settings.target_pct}%), with charges and slippage.</p>

      <Progress job={job} onStop={stop} what="Strategy Finder" />
      {error && <Notice kind="error" title="The Strategy Finder did not run.">{error}</Notice>}
      {job?.state === 'error' && <Notice kind="error" title="The Strategy Finder stopped.">{job.error}</Notice>}
      {job?.state === 'cancelled' && <Notice kind="info">You stopped the search. Nothing was changed. Press the button to start again.</Notice>}
      {!job && !error && <Empty title="No search yet">Pick a candle size and press the button. It takes a few seconds to a minute.</Empty>}

      {r && (
        <div className="results">
          <Notice kind="info" title={`How ${r.symbol} behaved:`}>{r.behaviour.words}</Notice>
          {r.nothing ? (
            <div className="headline neutral">
              <p className="big"><span aria-hidden="true">✋ </span>Nothing works well here.</p>
              <p>None of the {r.tested} strategies passed every check on days they had not seen. That is a common answer and it is
                good to know: these rules do not have an edge on {r.symbol} right now.</p>
            </div>
          ) : (
            <div className="headline good">
              <p className="big"><span aria-hidden="true">✓ </span>{r.shown.length} of {r.tested} strategies did well in past tests on {r.symbol}.</p>
              <p>They passed every check below. Past results do not promise future results. Test them yourself and practise before trusting them.</p>
            </div>
          )}

          {r.shown.map((s, i) => (
            <article key={s.preset} className="panel-card found">
              <h3>{i + 1}. {s.name}</h3>
              <p className="hint">{presets[s.preset]?.why}</p>
              <div className="stats">
                <div className="stat"><span className="stat-label">On unseen days</span><b className="stat-value">{pct(s.return_pct)}</b></div>
                <div className="stat"><span className="stat-label">Buy and hold</span><b className="stat-value">{pct(s.buy_hold_pct)}</b></div>
                <div className="stat"><span className="stat-label">Trades</span><b className="stat-value">{s.trades}</b></div>
                <div className="stat"><span className="stat-label">Biggest drop</span><b className="stat-value">{s.max_drop_pct}%</b></div>
              </div>
              <ul className="reasons">{s.reasons.map((x) => <li key={x}><span aria-hidden="true">✓ </span>{x}</li>)}</ul>
              <div className="row">
                <button className="primary" onClick={() => { usePreset({ ...s, interval: r.interval }); if (r.interval === '1d') setTestDays(Math.max(Number(testDays) || 0, 120)); go('test'); }}>Use this strategy and test it</button>
                <button onClick={() => addToCompare(s)} disabled={compare.length >= 4 || compare.some((c) => c.key === s.preset)}>
                  {compare.some((c) => c.key === s.preset) ? '✓ In compare list' : 'Add to compare'}
                </button>
              </div>
            </article>
          ))}

          <details className="advanced">
            <summary>How the checks were done</summary>
            <ul className="reasons plain">
              <li>Walk-forward: {r.windows.length} rounds. Each round chooses on earlier days and checks on the next days. For example,
                round 1 chose on {r.windows[0].choose[0]} to {r.windows[0].choose[1]} and checked on {r.windows[0].check[0]} to {r.windows[0].check[1]}.</li>
              <li>Luck: {r.luck.runs} random coin-flip strategies were tested on the same days. A typical random one made {pct(r.luck.median_random)}.
                In 95 of 100 tries, the luckiest of {r.luck.tested} random ones makes less than {pct(r.luck.bar)}, so a strategy must beat that.
                On prices with no pattern at all, a strategy is shown only about 1 time in 20 or less.</li>
              <li>Simply picking the top 5 on earlier days made {r.process.average == null ? 'no trades' : `${pct(r.process.average)} on average`} in
                the next period. {r.process.average != null && r.process.average <= 0 ? 'Choosing by past results did not help on this stock.' : ''}</li>
              <li>A strategy needs at least {r.min_trades} trades and a biggest drop under {r.max_drop_pct}%.</li>
            </ul>
            <h4>Thrown out ({Object.values(r.rejected_counts).reduce((a, b) => a + b, 0)})</h4>
            <ul className="reasons plain">
              {Object.entries(r.rejected_counts).filter(([, n]) => n).map(([k, n]) => <li key={k}>{REASON_WORDS[k] || k}: {n}</li>)}
            </ul>
            {r.rejected.length > 0 && (
              <div className="table-wrap">
                <table>
                  <caption className="sr-only">Strategies that made money but were thrown out</caption>
                  <thead><tr><th scope="col">Strategy</th><th scope="col">Unseen days</th><th scope="col">Why it was thrown out</th></tr></thead>
                  <tbody>{r.rejected.map((x) => <tr key={x.preset}><td>{x.name}</td><td>{pct(x.return_pct)}</td><td className="wrap">{x.reasons[0]}</td></tr>)}</tbody>
                </table>
              </div>
            )}
          </details>
        </div>
      )}
      <div className="next">
        <button onClick={() => go('strategy')}>← Pick a strategy myself</button>
        {compare.length >= 2 && <button className="primary" onClick={() => go('compare')}>Compare {compare.length} strategies →</button>}
      </div>
    </section>
  );
}
