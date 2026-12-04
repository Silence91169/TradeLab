import { useState } from 'react';
import { api, money, pct, price, signedMoney, time } from './api.js';
import { EquityChart, PriceChart, ChartLegend } from './Chart.jsx';
import { Empty, Field, Loading, Notice, NumberField, Stat } from './ui.jsx';
import { problems } from './validate.js';
import { CANDLE_ADJ, REASONS, TERMS } from './words.js';

const GRID = { ema_cross: { fast: '5, 9, 12', slow: '21, 30, 50' },
  rsi_reversion: { period: '7, 14', oversold: '25, 30', overbought: '70, 75' },
  vwap_trend: { ema: '10, 20, 50' }, orb: { minutes: '15, 30' }, supertrend: { period: '7, 10', multiplier: '2, 3' } };

export function strategyName(meta, spec) {
  if (spec.strategy === 'custom') return 'your own rules';
  const preset = meta.presets?.find((p) => p.id === spec.preset && p.idea === spec.strategy);
  const name = preset?.name || meta.strategies.find((s) => s.id === spec.strategy)?.name || spec.strategy;
  if (!preset) return name;
  const same = Object.entries({ ...meta.strategies.find((s) => s.id === spec.strategy)?.params, ...preset.params })
    .every(([k, v]) => spec.params?.[k] === undefined || Number(spec.params[k]) === Number(v))
    && JSON.stringify(spec.filters || []) === JSON.stringify(preset.filters);
  return same ? name : `${name} (your changes)`;
}

function Headline({ r, capital, days, symbol, demo }) {
  const m = r.metrics;
  if (m.trades === 0) {
    return (
      <div className="headline neutral">
        <p className="big">Your rule did not make any trades in these {days} days, so nothing was won or lost.</p>
        {m.entries_too_small > 0
          ? <p><span aria-hidden="true">⚠ </span>Your rule wanted to buy {m.entries_too_small} time{m.entries_too_small === 1 ? '' : 's'}, but your starting money or risk per trade was too small to buy even 1 share. Raise them in step 2.</p>
          : <p>Try more days, a smaller candle size, or another strategy.</p>}
      </div>
    );
  }
  const tone = m.net_pnl > 0 ? 'good' : m.net_pnl < 0 ? 'bad' : 'neutral';
  const icon = m.net_pnl > 0 ? '▲' : m.net_pnl < 0 ? '▼' : '=';
  return (
    <div className={`headline ${tone}`} aria-live="polite">
      <p className="big">
        <span aria-hidden="true">{icon} </span>
        {m.net_pnl === 0
          ? <>In this test you would have ended with exactly the {money(capital)} you started with.</>
          : <>In this test you would have {m.net_pnl > 0 ? 'made' : 'lost'} <b>{money(Math.abs(m.net_pnl))}</b> ({pct(m.return_pct)}) on your {money(capital)}.</>}
      </p>
      <p>
        That is after {money(m.total_charges)} of estimated charges, over {m.trades} trade{m.trades === 1 ? '' : 's'} in {m.trading_days} market day{m.trading_days === 1 ? '' : 's'}.
        {' '}Just buying {symbol} and holding it would have {m.buy_hold_pct >= 0 ? 'made' : 'lost'} {pct(Math.abs(m.buy_hold_pct)).replace('+', '')}.
      </p>
      {demo && <p className="hint"><span aria-hidden="true">⚠ </span>These are made-up demo prices, so this result says nothing about the real {symbol}.</p>}
    </div>
  );
}

function ParamTest({ meta, spec, symbol, days }) {
  const current = meta.strategies.find((s) => s.id === spec.strategy);
  const [texts, setTexts] = useState({});
  const [opt, setOpt] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  if (!current) return <p className="hint">The parameter test works only with the ready-made strategies, not your own rules.</p>;

  const names = Object.keys(current.params);
  const grid = {};
  const errs = {};
  for (const n of names) {
    const raw = texts[`${spec.strategy}.${n}`] ?? GRID[spec.strategy]?.[n] ?? String(current.params[n]);
    const parts = raw.split(',').map((x) => x.trim()).filter(Boolean);
    const nums = parts.map(Number);
    if (!parts.length) errs[n] = 'Type at least one number';
    else if (nums.some((x) => !Number.isFinite(x) || x <= 0)) errs[n] = 'Use numbers above 0, separated by commas';
    grid[n] = { raw, nums };
  }
  const combos = names.reduce((a, n) => a * (grid[n].nums.length || 0), 1);
  const tooMany = combos > 100;
  const ready = !Object.keys(errs).length && !tooMany && !busy;
  const words = Object.fromEntries(Object.entries(current.param_info || {}).map(([k, v]) => [k, [v.label]]));

  async function run() {
    setBusy(true); setError('');
    try {
      setOpt(await api('/optimize', { ...spec, symbol, days,
        grid: Object.fromEntries(names.map((n) => [n, grid[n].nums])) }));
    } catch (e) { setError(e.message); setOpt(null); }
    setBusy(false);
  }

  return (
    <div className="param-test">
      <h3>Parameter test</h3>
      <p className="hint">{TERMS.grid}</p>
      <div className="form-grid">
        {names.map((n) => (
          <Field key={n} label={`${words[n]?.[0] || n}: values to try`} hint="Separate numbers with commas" error={errs[n]}>
            {(a) => <input {...a} value={grid[n].raw} onChange={(e) => setTexts({ ...texts, [`${spec.strategy}.${n}`]: e.target.value })} />}
          </Field>
        ))}
      </div>
      <div className="row">
        <button onClick={run} disabled={!ready}>{busy ? 'Testing…' : `Try ${combos || 0} combination${combos === 1 ? '' : 's'}`}</button>
        {tooMany && <span className="field-error">⚠ {combos} combinations is too many. Keep it to 100 or fewer.</span>}
      </div>
      {busy && <Loading>Trying every combination…</Loading>}
      {error && <Notice kind="error">{error}</Notice>}
      {opt && (
        <>
          {opt.skipped > 0 && <Notice kind="info">Skipped {opt.skipped} combination{opt.skipped === 1 ? '' : 's'} that make no sense (for example a short average longer than the long one).</Notice>}
          <p className="hint">Sorted by the training result. Look for rows that also do well on the unseen days; a great training result that falls apart later is luck, not skill.</p>
          <div className="table-wrap">
            <table>
              <caption className="sr-only">Parameter test results</caption>
              <thead><tr><th scope="col">Settings</th><th scope="col">Training ({opt.train_days} days)</th><th scope="col">Trades</th>
                <th scope="col">Unseen ({opt.test_days} days)</th><th scope="col">Trades</th><th scope="col">Biggest drop</th></tr></thead>
              <tbody>{opt.rows.map((r, i) => (
                <tr key={i}>
                  <td>{Object.entries(r.params).map(([k, v]) => `${words[k]?.[0] || k} ${v}`).join(', ')}</td>
                  <td>{pct(r.train_return)}</td><td>{r.train_trades}</td>
                  <td className={r.test_return > 0 ? 'up' : r.test_return < 0 ? 'down' : ''}>{pct(r.test_return)}</td>
                  <td>{r.test_trades}</td><td>{r.test_drawdown}%</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}

export default function TestStep({ meta, spec, symbol, go, test, setTest, status, days, setDays }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const issues = problems(meta, spec);
  const perDay = { '1m': 375, '5m': 75, '15m': 25, '30m': 13, '1d': 1 }[spec.interval] || 1;
  const daysError = days === '' || !Number.isInteger(days) ? 'Type a whole number of days'
    : days < 2 ? 'Use at least 2 days' : days > 750 ? 'Use 750 days or fewer'
      : days * perDay < 30 ? `That is only about ${days * perDay} candles, and a test needs 30. Use at least ${Math.ceil(30 / perDay)} days.` : '';
  const key = JSON.stringify({ spec, symbol, days });

  async function run() {
    setBusy(true); setError('');
    try {
      const [r, chart] = await Promise.all([
        api('/backtest', { ...spec, symbol, days }),
        api('/chart', { ...spec, symbol, days }),
      ]);
      setTest({ r, candles: chart.candles, lines: chart.lines, symbol, days, key, capital: Number(spec.settings.capital) });
    } catch (e) { setError(e.message); }
    setBusy(false);
  }

  const r = test?.r;
  const m = r?.metrics;
  return (
    <section className="step">
      <header className="step-head">
        <h2>Step 3 · Test it</h2>
        <p className="lead">See what your rule would have done on past prices of <b>{symbol}</b>, with pretend money.</p>
      </header>

      <p className="summary">
        Testing <b>{strategyName(meta, spec)}</b> on <b>{symbol}</b> with {CANDLE_ADJ[spec.interval] || spec.interval} candles,
        stop loss {spec.settings.stop_pct === '' ? '(not set)' : `${spec.settings.stop_pct}%`} and target {spec.settings.target_pct === '' ? '(not set)' : Number(spec.settings.target_pct) ? `${spec.settings.target_pct}%` : 'none'}.
        {' '}<button className="link" onClick={() => go('strategy')}>Change</button>
      </p>

      {issues.length > 0 && (
        <Notice kind="warn" title="Fix these first:" action={<button onClick={() => go('strategy')}>Go to step 2</button>}>
          <ul className="issues">{issues.map((x) => <li key={x}>{x}</li>)}</ul>
        </Notice>
      )}

      <div className="row end">
        <NumberField label="Days to test" hint={TERMS.days} value={days} min={2} max={750} step={1}
          error={daysError} onChange={setDays} />
        <button className="primary big-btn" disabled={busy || !!issues.length || !!daysError} onClick={run}>
          {busy ? 'Testing…' : 'Run the test'}
        </button>
      </div>

      {busy && <Loading>Testing {days} days of {symbol}… this can take a few seconds.</Loading>}
      {error && <Notice kind="error" title="The test did not run." action={<button onClick={run} disabled={busy}>Try again</button>}>{error}</Notice>}

      {!r && !busy && !error && (
        <Empty title="No test yet">Press <b>Run the test</b> to see how this rule would have done.</Empty>
      )}

      {r && (
        <div className="results" aria-busy={busy}>
          {test.key !== key && (
            <Notice kind="info" action={<button onClick={run} disabled={busy || !!issues.length || !!daysError}>Run again</button>}>
              You changed something since this test. These results are for the old settings.
            </Notice>
          )}
          {r.data_warnings?.length > 0 && (
            <Notice kind="warn" title="Problems in the price data:" action={<button onClick={() => go('data')}>Check my data</button>}>
              <ul className="issues">{r.data_warnings.map((w) => <li key={w}>{w}</li>)}</ul>
            </Notice>
          )}
          <Headline r={r} capital={test.capital} days={test.days} symbol={test.symbol} demo={status?.provider === 'demo'} />
          {m.trades > 0 && m.trades < 30 && (
            <Notice kind="warn" title={`Only ${m.trades} trade${m.trades === 1 ? '' : 's'}.`}>
              That is too few to tell skill from luck. Test more days (aim for 30 or more trades).
            </Notice>
          )}

          <div className="stats">
            <Stat label="Result" value={signedMoney(m.net_pnl)} tone={m.net_pnl > 0 ? 'up' : m.net_pnl < 0 ? 'down' : ''} hint="After estimated charges" />
            <Stat label="Trades" value={m.trades} hint={`${Math.round((m.win_rate / 100) * m.trades)} made money`} />
            <Stat label="Win rate" value={`${m.win_rate}%`} hint={TERMS.win_rate} />
            <Stat label="Biggest drop" value={`${m.max_drawdown_pct}%`} hint={TERMS.drawdown} />
          </div>

          <h3>Price chart with your trades</h3>
          {test.candles.length ? <PriceChart candles={test.candles} trades={r.trades} lines={test.lines} /> : <Empty title="No candles to draw" />}
          <ChartLegend trades lines={test.lines} />

          <h3>Your pretend money over time</h3>
          <EquityChart equity={r.equity} />

          <h3>Every trade</h3>
          {r.trades.length === 0 ? <Empty title="No trades">The rule never said BUY in this period.</Empty> : (
            <div className="table-wrap tall">
              <table>
                <caption className="sr-only">Trades in this test</caption>
                <thead><tr><th scope="col">Direction</th><th scope="col">Shares</th><th scope="col">Opened</th><th scope="col">At ₹</th>
                  <th scope="col">Closed</th><th scope="col">At ₹</th><th scope="col">Why closed</th><th scope="col">Charges</th><th scope="col">Result</th></tr></thead>
                <tbody>{r.trades.map((t, i) => (
                  <tr key={i}>
                    <td>{t.side === 'LONG' ? <><span aria-hidden="true">▲ </span>Buy</> : <><span aria-hidden="true">▼ </span>Short</>}</td>
                    <td>{t.qty}</td><td>{time(t.entry_time)}</td><td>{price(t.entry)}</td>
                    <td>{time(t.exit_time)}</td><td>{price(t.exit)}</td><td>{REASONS[t.reason] || t.reason}</td>
                    <td>{money(t.charges)}</td>
                    <td className={t.pnl > 0 ? 'up' : t.pnl < 0 ? 'down' : ''}>{signedMoney(t.pnl)}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}

          <details className="advanced">
            <summary>Advanced: all numbers</summary>
            <div className="stats">
              <Stat label="Return" value={pct(m.return_pct)} />
              <Stat label="Buy and hold" value={pct(m.buy_hold_pct)} hint={TERMS.buy_hold} />
              <Stat label="Average per trade" value={signedMoney(m.expectancy)} hint={TERMS.expectancy} />
              <Stat label="Profit factor" value={m.profit_factor ?? '–'} hint={TERMS.profit_factor} />
              <Stat label="Sharpe" value={m.sharpe ?? '–'} hint={TERMS.sharpe} />
              <Stat label="Charges paid (estimate)" value={money(m.total_charges)} hint={TERMS.charges} />
            </div>
          </details>
        </div>
      )}

      <details className="advanced">
        <summary>Advanced: parameter test</summary>
        <ParamTest meta={meta} spec={spec} symbol={symbol} days={days} />
      </details>

      <div className="next">
        <button onClick={() => go('strategy')}>← Back</button>
        <button className="primary" onClick={() => go('practise')}>Next: practise with pretend money →</button>
      </div>
    </section>
  );
}
