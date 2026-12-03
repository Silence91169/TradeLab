import { useEffect, useState } from 'react';
import { api } from './api.js';
import SpecPanel from './Spec.jsx';
import Backtest from './Backtest.jsx';
import Live from './Live.jsx';
import Paper from './Paper.jsx';
import Data from './Data.jsx';

const TABS = ['Live signals', 'Backtest', 'Paper trading', 'Data'];

export default function App() {
  const [meta, setMeta] = useState(null);
  const [status, setStatus] = useState(null);
  const [spec, setSpec] = useState(null);
  const [tab, setTab] = useState('Backtest');
  const [symbol, setSymbol] = useState('RELIANCE');
  const [watchlist, setWatchlist] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    api('/meta').then((m) => {
      setMeta(m);
      setWatchlist(m.watchlist.join(', '));
      setSpec({ strategy: 'ema_cross', params: {}, custom: {}, interval: '5m', settings: m.defaults });
    }).catch((e) => setError(e.message));
    const poll = () => api('/status').then(setStatus).catch(() => setStatus(null));
    poll();
    const t = setInterval(poll, 30000);
    return () => clearInterval(t);
  }, []);

  if (!meta || !spec) return <p className="loading">{error || 'Loading…'}</p>;

  return (
    <>
      <header>
        <h1>TradeLab</h1>
        <nav>{TABS.map((t) => <button key={t} className={t === tab ? 'active' : ''} onClick={() => setTab(t)}>{t}</button>)}</nav>
        <label>Symbol
          <input value={symbol} list="symbols" onChange={(e) => setSymbol(e.target.value.toUpperCase())} />
          <datalist id="symbols">{meta.watchlist.map((s) => <option key={s} value={s} />)}</datalist>
        </label>
        <span className="muted">{status ? `Market ${status.market_open ? 'open' : 'closed'}` : 'Backend offline'}</span>
      </header>
      {status && !status.real_data && (
        <div className="banner">
          {status.provider === 'demo'
            ? 'DEMO DATA: these prices are made up. Do not trade on anything shown here.'
            : 'CSV DATA: imported history, not live prices.'}
        </div>
      )}
      <main>
        <SpecPanel meta={meta} spec={spec} setSpec={setSpec} />
        <div className="content">
          {tab === 'Live signals' && <Live {...{ spec, symbol, setSymbol, watchlist, setWatchlist }} />}
          {tab === 'Backtest' && <Backtest spec={spec} symbol={symbol} />}
          {tab === 'Paper trading' && <Paper spec={spec} symbol={symbol} />}
          {tab === 'Data' && <Data spec={spec} symbol={symbol} provider={status?.provider} />}
        </div>
      </main>
      <footer>Signals are the mechanical output of rules you choose, not investment advice. Past results do not predict future results. No real orders are placed.</footer>
    </>
  );
}
