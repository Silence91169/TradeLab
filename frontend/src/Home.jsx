import { useCallback, useEffect, useState } from 'react';
import { api, money, pct, price, signedMoney, time } from './api.js';
import { strategyName } from './Backtest.jsx';
import { Empty, FeedChip, Loading, Notice, PriceSource } from './ui.jsx';
import { ruleSays } from './words.js';

const listOf = (text) => [...new Set(String(text || '').split(/[\s,]+/).map((s) => s.trim().toUpperCase()).filter(Boolean))].slice(0, 10);

/** The first screen: market state, watchlist, live signals, scoreboard top rows and ONE next step. */
export default function Home({ meta, spec, status, feed, watchlist, go, setSymbol }) {
  const [quotes, setQuotes] = useState(null);
  const [quoteError, setQuoteError] = useState('');
  const [scan, setScan] = useState(null);
  const [scanError, setScanError] = useState('');
  const [board, setBoard] = useState(null);
  const symbols = listOf(watchlist).filter((s) => status?.provider !== 'demo' || meta.watchlist.includes(s));
  const list = symbols.length ? symbols : meta.watchlist;
  const key = list.join(',');

  const load = useCallback(() => {
    api(`/quotes?symbols=${encodeURIComponent(key)}`).then((q) => { setQuotes(q); setQuoteError(''); })
      .catch((e) => { setQuoteError(e.message); setQuotes((old) => old || {}); });
    api('/scan', { ...spec, symbols: key.split(',') }).then((r) => { setScan(r); setScanError(''); })
      .catch((e) => { setScanError(e.message); setScan((old) => old || []); });
    api('/scoreboard?top=5').then(setBoard).catch(() => setBoard((old) => old || { running: false, rows: [] }));
  }, [key, spec]);

  useEffect(() => {
    load();
    const t = setInterval(() => { if (!document.hidden) load(); }, 30000);
    return () => clearInterval(t);
  }, [load]);

  const open = status?.market_open;
  const signals = (scan || []).filter((r) => r.action && !['WAIT', 'NO DATA'].includes(r.action));
  const next = !board ? null : board.sample
    ? { why: 'Test a strategy on past (made-up) prices, or let the Strategy Finder try them all on one stock.',
      label: 'Test a strategy', to: 'stock' }
    : !board.running
    ? { why: 'Follow up to 10 stocks live: every strategy trades pretend money from now on, and the scoreboard shows how each one does after charges.',
      label: 'Start the live scoreboard', to: 'scoreboard' }
    : open
      ? { why: 'The market is open. See how each strategy is doing today, next to buying and holding and random entries.',
        label: 'Open the live scoreboard', to: 'scoreboard' }
      : { why: 'The market is closed. A good time to test a strategy on past prices.', label: 'Test a strategy', to: 'stock' };
  const firstQuote = quotes && Object.values(quotes)[0];

  return (
    <section className="step">
      <header className="step-head">
        <h2>Home</h2>
        <p className="lead">Your market at a glance. Everything here uses pretend money; nothing is ever bought or sold.</p>
      </header>

      {next && (
        <div className="next-step">
          <div>
            <div className="label">Your next step</div>
            <p>{next.why}</p>
          </div>
          <button className="primary big-btn" onClick={() => go(next.to)}>{next.label} →</button>
        </div>
      )}

      <div className="dash">
        <div className="panel-card third market-state">
          <h3>Market</h3>
          <div className="big-word">{open ? <><span aria-hidden="true">● </span>NSE is open</> : <><span aria-hidden="true">○ </span>NSE is closed</>}</div>
          <span className="hint">Normal hours 9:15 am to 3:30 pm on trading days{status?.holidays_known === false ? ' (holidays not loaded: only weekends are known)' : ''}.</span>
          <FeedChip feed={feed} marketOpen={open} />
          {feed?.reconnects > 0 && <span className="hint">The feed reconnected {feed.reconnects} time{feed.reconnects === 1 ? '' : 's'} today; missed candles were fetched again.</span>}
        </div>

        <div className="panel-card two-thirds">
          <div className="card-head">
            <h3>Watchlist</h3>
            <button className="link" onClick={() => go('signals')}>Change the list</button>
          </div>
          {quoteError && <Notice kind="error" action={<button onClick={load}>Try again</button>}>{quoteError}</Notice>}
          {!quotes && <Loading>Getting prices…</Loading>}
          {firstQuote && <PriceSource q={firstQuote} />}
          {quotes && (
            <ul className="watch" aria-label="Watchlist prices">
              {list.map((s) => {
                const q = quotes[s];
                const change = q?.prev_close ? (q.price / q.prev_close - 1) * 100 : null;
                return (
                  <li key={s}>
                    <button className="link" onClick={() => { setSymbol(s); go('stock'); }} aria-label={`Open the chart of ${s}`}>{s}</button>
                    <span className="num">{q ? money(q.price) : 'No price'}</span>
                    <span className={`num ${change == null ? '' : change >= 0 ? 'up' : 'down'}`}>
                      {change == null ? '–' : <><span aria-hidden="true">{change >= 0 ? '▲' : '▼'}</span> {pct(change)}</>}
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        <div className="panel-card half">
          <div className="card-head">
            <h3>Live signals</h3>
            <span className="hint">Rule: {strategyName(meta, spec)}</span>
          </div>
          {scanError && <Notice kind="error">{scanError}</Notice>}
          {!scan && <Loading>Checking your rule on the watchlist…</Loading>}
          {scan && !signals.length && !scanError && (
            <Empty title="No signals right now.">Your rule says WAIT for every stock on the watchlist. Signals use finished candles only.</Empty>
          )}
          {signals.length > 0 && (
            <ul className="watch" aria-label="Signals">
              {signals.map((r) => {
                const w = ruleSays(r.action);
                return (
                  <li key={r.symbol}>
                    <b>{r.symbol}</b>
                    <span className={`says ${w.kind}`}><span aria-hidden="true">{w.icon}</span> {w.text}</span>
                    <span className="num">
                      {r.price != null ? price(r.price) : ''} {r.stale && <span className="tag warn">old candle</span>}
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
          <p className="hint">What your chosen rule shows, not advice. Candle {scan?.[0]?.candle ? time(scan[0].candle) : '–'}.</p>
        </div>

        <div className="panel-card half">
          <div className="card-head">
            <h3>{board?.sample ? 'Sample scoreboard' : 'Live scoreboard'}</h3>
            {board?.running && <button className="link" onClick={() => go('scoreboard')}>See all {board.total}</button>}
          </div>
          {board?.sample && <p className="hint"><span aria-hidden="true">⚠ </span>Made in advance on made-up prices. Not live.</p>}
          {!board && <Loading>Loading the scoreboard…</Loading>}
          {board && !board.running && <Empty title="Not started yet.">Start it to see which strategies do well from today on, with pretend money.</Empty>}
          {board?.running && (
            <div className="table-wrap">
              <table className="rank-table">
                <caption className="sr-only">Top strategies so far, after charges</caption>
                <thead><tr><th>#</th><th>Strategy</th><th className="num">Result</th><th className="num">Trades</th></tr></thead>
                <tbody>
                  {board.rows.map((r) => (
                    <tr key={r.preset}>
                      <td>{r.rank}</td>
                      <td className="wrap">{r.name}{r.too_early && <> <span className="pill early">Too early to judge</span></>}</td>
                      <td className="num">{signedMoney(r.result)}</td>
                      <td className="num">{r.trades}</td>
                    </tr>
                  ))}
                  {board.comparisons.map((c) => (
                    <tr key={c.kind} className="compare-row">
                      <td aria-label="comparison">–</td><td className="wrap">{c.name}</td>
                      <td className="num">{signedMoney(c.result)}</td><td className="num">{c.trades ?? '–'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
