import { useCallback, useEffect, useState } from 'react';
import { api } from './api.js';
import { FeedChip, Loading, Notice, Tabs } from './ui.jsx';
import { useTheme } from './theme.js';
import Home from './Home.jsx';
import Scoreboard from './Scoreboard.jsx';
import StockStep from './Stock.jsx';
import StrategyStep from './Spec.jsx';
import TestStep from './Backtest.jsx';
import PractiseStep from './Paper.jsx';
import Signals from './Live.jsx';
import Data from './Data.jsx';
import FinderStep from './Finder.jsx';
import CompareStep from './Compare.jsx';
import { useJob } from './jobs.jsx';
import Learn from './Learn.jsx';
import { ConnectLive, GetLive } from './Connect.jsx';
import MyStrategy from './MyStrategy.jsx';

// Four places in the menu; each has a few pages. The numbered steps are the guided path.
export const GROUPS = [
  { id: 'home', label: 'Home', icon: '⌂', tabs: [{ id: 'home', label: 'Home' }] },
  { id: 'research', label: 'Research', icon: '◎', tabs: [
    { id: 'stock', step: 1, label: 'Pick a stock' },
    { id: 'strategy', step: 2, label: 'Pick a strategy' },
    { id: 'test', step: 3, label: 'Test it' },
    { id: 'finder', label: 'Find a strategy' },
    { id: 'compare', label: 'Compare' },
    { id: 'mine', label: 'Add your strategy' },
  ] },
  { id: 'practise', label: 'Practise', icon: '▶', tabs: [
    { id: 'scoreboard', label: 'Live scoreboard' },
    { id: 'practise', step: 4, label: 'Practise trades' },
    { id: 'signals', label: 'Watch signals' },
  ] },
  { id: 'help', label: 'Help', icon: '?', tabs: [
    { id: 'learn', label: 'Learn' },
    { id: 'connect', label: 'Connect live data' },
    { id: 'data', label: 'Data' },
  ] },
];
// The public demo website never takes a token: it explains how to run TradeLab at home instead.
// Its scoreboard is a ready-made sample, so the tab says so.
const PUBLIC_GROUPS = GROUPS.map((g) => ({ ...g, tabs: g.tabs.map((t) => (
  t.id === 'connect' ? { id: 'getlive', label: 'Get live data' }
    : t.id === 'scoreboard' ? { ...t, label: 'Sample scoreboard' } : t)) }));
const groupsFor = (status) => (status?.public_demo ? PUBLIC_GROUPS : GROUPS);
const groupOf = (tab, groups = GROUPS) => groups.find((g) => g.tabs.some((t) => t.id === tab)) || groups[0];

const SAVED = 'tradelab.choices.v1';

/** What the user chose last time, checked against what this server offers (anything odd is dropped). */
function remembered(meta) {
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(SAVED) || '{}') || {}; } catch { saved = {}; }
  const fresh = { strategy: 'ema_cross', preset: 'ema_cross', params: {}, filters: [], custom: {}, interval: '5m', settings: meta.defaults };
  const s = saved.spec && typeof saved.spec === 'object' ? saved.spec : {};
  const known = s.strategy === 'custom' || meta.strategies.some((x) => x.id === s.strategy);
  const spec = known ? {
    ...fresh,
    strategy: s.strategy,
    preset: meta.presets.some((p) => p.id === s.preset && p.idea === s.strategy) ? s.preset : (s.strategy === 'custom' ? null : s.strategy),
    params: s.params && typeof s.params === 'object' ? s.params : {},
    filters: Array.isArray(s.filters) ? s.filters.filter((f) => f && meta.filters.some((x) => x.id === f.type)) : [],
    custom: s.custom && typeof s.custom === 'object' ? s.custom : {},
    interval: meta.intervals.includes(s.interval) ? s.interval : '5m',
    settings: { ...meta.defaults, ...Object.fromEntries(Object.entries(s.settings || {}).filter(([k]) => k in meta.defaults)) },
  } : fresh;
  return {
    spec,
    symbol: typeof saved.symbol === 'string' && saved.symbol ? saved.symbol : 'RELIANCE',
    watchlist: typeof saved.watchlist === 'string' ? saved.watchlist : meta.watchlist.join(', '),
    days: Number.isInteger(saved.days) ? saved.days : 20,
  };
}

export default function App() {
  const [meta, setMeta] = useState(null);
  const [startError, setStartError] = useState('');
  const [status, setStatus] = useState(null);
  const [offline, setOffline] = useState(false);
  const [spec, setSpec] = useState(null);
  const [tab, setTab] = useState('home');
  const [feed, setFeed] = useState(null);
  const [theme, toggleTheme] = useTheme();
  const [symbol, setSymbol] = useState('RELIANCE');
  const [watchlist, setWatchlist] = useState('');
  const [test, setTest] = useState(null); // last backtest, kept when switching tabs
  const [days, setDays] = useState(20);
  const finder = useJob();
  const across = useJob();
  const [compare, setCompare] = useState([]);

  const start = useCallback(() => {
    setStartError('');
    api('/meta').then((m) => {
      const r = remembered(m);
      setMeta(m);
      setWatchlist(r.watchlist);
      setSymbol(r.symbol);
      setDays(r.days);
      setSpec(r.spec);
      api('/status').then((s) => {
        setStatus(s);
        // demo data only has the watchlist: never start on a stock it cannot show
        if (s.provider === 'demo' && !m.watchlist.includes(r.symbol)) setSymbol(m.watchlist[0]);
      }).catch(() => {});
    }).catch((e) => setStartError(e.message));
  }, []);

  useEffect(() => {
    const off = () => setOffline(true);
    const on = () => setOffline(false);
    window.addEventListener('tradelab:offline', off);
    window.addEventListener('tradelab:online', on);
    return () => { window.removeEventListener('tradelab:offline', off); window.removeEventListener('tradelab:online', on); };
  }, []);

  const poll = useCallback(() => {
    api('/status').then((s) => { setStatus(s); setOffline(false); })
      .catch((e) => { if (e.offline) setOffline(true); });
    api('/feed').then(setFeed).catch(() => setFeed(null));
  }, []);
  useEffect(() => {
    start();
    poll();
    const t = setInterval(poll, 10000);
    return () => clearInterval(t);
  }, [start, poll]);

  useEffect(() => {
    if (!spec) return;
    try { localStorage.setItem(SAVED, JSON.stringify({ spec, symbol, watchlist, days })); } catch { /* private mode: nothing saved */ }
  }, [spec, symbol, watchlist, days]);

  const go = (id) => { setTab(id); window.scrollTo({ top: 0 }); };

  if (!meta || !spec) {
    return (
      <main className="start">
        <h1 className="logo">TradeLab</h1>
        {startError
          ? <Notice kind="error" title="TradeLab could not start." action={<button className="primary" onClick={start}>Try again</button>}>{startError}</Notice>
          : <Loading>Loading TradeLab…</Loading>}
      </main>
    );
  }

  const shared = { meta, spec, setSpec, symbol, setSymbol, go, status, days, setDays };
  // a Finder result comes with the candle size it was found on; daily candles need the Delivery product
  const usePreset = (s) => setSpec((old) => ({ ...old, strategy: s.idea, preset: s.preset, params: { ...s.params },
    filters: s.filters.map((f) => ({ ...f })), interval: s.interval || old.interval,
    settings: s.interval === '1d' ? { ...old.settings, product: 'delivery', allow_short: false } : old.settings }));
  const addToCompare = (s) => setCompare((c) => (c.length >= 4 || c.some((x) => x.key === s.preset) ? c
    : [...c, { key: s.preset, name: s.name, strategy: s.idea, params: s.params, filters: s.filters }]));
  const groups = groupsFor(status);
  // a page that does not exist in this mode (e.g. Connect on the public demo) falls back to its partner
  const shown = status?.public_demo && tab === 'connect' ? 'getlive' : !status?.public_demo && tab === 'getlive' ? 'connect' : tab;
  const group = groupOf(shown, groups);
  const liveTab = status?.public_demo ? 'getlive' : 'connect';
  return (
    <>
      <a className="skip" href="#panel">Skip to content</a>
      <header className="top">
        <div className="brand">
          <h1 className="logo"><span className="logo-mark" aria-hidden="true">T</span>TradeLab</h1>
          <span className="tagline">Test trading rules with pretend money</span>
        </div>
        <nav className="groups" aria-label="Main menu">
          {groups.map((g) => (
            <button key={g.id} className="group-btn" aria-current={g.id === group.id ? 'page' : undefined}
              onClick={() => go(g.tabs[0].id)}>
              <span className="gi" aria-hidden="true">{g.icon}</span>{g.label}
            </button>
          ))}
        </nav>
        <div className="status-row">
          <span className="chip" title="The stock you are working with">Stock: <b>{symbol}</b></span>
          <span className={`chip ${offline ? 'bad' : ''}`} role="status">
            {offline ? '⚠ Server offline' : status ? (status.market_open ? '● Market open' : '○ Market closed') : '…'}
          </span>
          {!offline && <FeedChip feed={feed} marketOpen={status?.market_open} />}
          <button className="small theme-btn" onClick={toggleTheme}
            aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}>
            <span aria-hidden="true">{theme === 'dark' ? '☀' : '☾'}</span>
          </button>
        </div>
      </header>
      {status && !status.real_data && (
        <div className="banner" role="note">
          <span aria-hidden="true">⚠ </span>
          {status?.provider === 'csv'
            ? <><b>CSV DATA:</b> imported history, not live prices.</>
            : <><b>DEMO DATA:</b> these prices are made up. Do not trade on anything shown here.</>}
          {shown !== liveTab && (
            <button className="link-btn" onClick={() => go(liveTab)}>
              {status.public_demo ? 'How to get live data →' : 'Connect live data →'}
            </button>
          )}
        </div>
      )}
      {offline && (
        <div className="banner bad" role="alert">
          <span aria-hidden="true">⚠ </span>Can’t reach the TradeLab server. Check that it is running (bash start.sh). TradeLab will reconnect by itself.
        </div>
      )}
      {group.tabs.length > 1 && <Tabs tabs={group.tabs} value={shown} onChange={go} label={group.label} />}
      <main id="panel" role={group.tabs.length > 1 ? 'tabpanel' : undefined}
        aria-labelledby={group.tabs.length > 1 ? `tab-${shown}` : undefined} tabIndex={-1}>
        {tab === 'home' && <Home {...shared} feed={feed} watchlist={watchlist} />}
        {tab === 'scoreboard' && <Scoreboard {...shared} watchlist={watchlist} />}
        {tab === 'stock' && <StockStep {...shared} />}
        {tab === 'strategy' && <StrategyStep {...shared} />}
        {tab === 'test' && <TestStep {...shared} test={test} setTest={setTest} />}
        {tab === 'practise' && <PractiseStep {...shared} />}
        {tab === 'finder' && <FinderStep {...shared} finder={finder} usePreset={usePreset} addToCompare={addToCompare} compare={compare} />}
        {tab === 'compare' && <CompareStep {...shared} compare={compare} setCompare={setCompare} across={across}
          watchlist={watchlist} setWatchlist={setWatchlist} />}
        {tab === 'mine' && <MyStrategy {...shared} />}
        {tab === 'learn' && <Learn go={go} />}
        {tab === 'signals' && <Signals {...shared} watchlist={watchlist} setWatchlist={setWatchlist} />}
        {tab === 'data' && <Data {...shared} provider={status?.provider} />}
        {shown === 'connect' && <ConnectLive onChanged={poll} />}
        {shown === 'getlive' && <GetLive />}
      </main>
      <footer>
        Signals are the mechanical output of rules you choose, not investment advice. Past results do not predict
        future results. Charges are estimates. No real orders are placed.
      </footer>
    </>
  );
}
