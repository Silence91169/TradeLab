import { useEffect, useMemo, useState } from 'react';
import { api } from './api.js';
import { Field } from './ui.jsx';

const PAGE = 12;
const FAV_KEY = 'tradelab.favourites.v1';
const FAMILY_WORDS = { trend: 'Trend', momentum: 'Momentum', bounce: 'Bounce back', breakout: 'Breakout',
  volume: 'Volume', candles: 'Candle patterns', levels: 'Day levels' };
const HORIZON_WORDS = { intraday: 'Intraday', 'multi-day': 'A few days', both: 'Intraday or days' };

function loadFavs() {
  try { const v = JSON.parse(localStorage.getItem(FAV_KEY) || '[]'); return Array.isArray(v) ? v : []; } catch { return []; }
}

const examples = new Map(); // preset id -> promise of the example, shared by every card

/** A tiny line of made-up prices with ▲ where the rule would buy and ▼ where it would sell short. */
function MiniChart({ id }) {
  const [ex, setEx] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    if (!examples.has(id)) examples.set(id, api(`/example/${encodeURIComponent(id)}`));
    examples.get(id).then((e) => live && setEx(e)).catch(() => { examples.delete(id); if (live) setFailed(true); });
    return () => { live = false; };
  }, [id]);
  if (failed) return <div className="mini empty-mini">No picture</div>;
  if (!ex) return <div className="mini empty-mini" aria-hidden="true" />;
  const { closes, buys, shorts } = ex;
  const lo = Math.min(...closes); const hi = Math.max(...closes);
  const W = 160; const H = 44;
  const x = (i) => (i / Math.max(closes.length - 1, 1)) * W;
  const y = (v) => H - 4 - ((v - lo) / (hi - lo || 1)) * (H - 8);
  const words = `Example on made-up prices: ${buys.length} buy${buys.length === 1 ? '' : 's'}${shorts.length ? `, ${shorts.length} short sell${shorts.length === 1 ? '' : 's'}` : ''}`;
  return (
    <figure className="mini">
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
        <polyline fill="none" stroke="var(--muted)" strokeWidth="1.2" points={closes.map((c, i) => `${x(i)},${y(c)}`).join(' ')} />
        {buys.map((i) => <text key={`b${i}`} x={x(i)} y={Math.min(H, y(closes[i]) + 11)} className="mk up" textAnchor="middle">▲</text>)}
        {shorts.map((i) => <text key={`s${i}`} x={x(i)} y={Math.max(8, y(closes[i]) - 4)} className="mk down" textAnchor="middle">▼</text>)}
      </svg>
      <figcaption className="hint">{words}</figcaption>
    </figure>
  );
}

function PresetCard({ preset, idea, chosen, fav, onPick, onFav, group }) {
  return (
    // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions
    <div className={`choice preset ${chosen ? 'chosen' : ''}`}
      onClick={(e) => { if (!chosen && !e.target.closest('button, input, label')) onPick(preset); }}>
      <label className="preset-pick">
        <input type="radio" name={`strategy-${group}`} value={preset.id} checked={chosen} onChange={() => onPick(preset)} />
        <span className="choice-title">{preset.name}</span>
        <span className="choice-text">{idea.what}{preset.id !== idea.id && <> <b>This version:</b> {preset.why}.</>}</span>
      </label>
      <MiniChart id={preset.id} />
      <ul className="tags" aria-label="About this strategy">
        <li className="tag">{FAMILY_WORDS[idea.family] || idea.family}</li>
        <li className="tag">{HORIZON_WORDS[idea.horizon]}</li>
        <li className="tag" title="The kind of market it is meant for">For: {idea.market === 'any' ? 'most markets' : `${idea.market} stocks`}</li>
        <li className="tag" title="Candles it needs before its first signal">{idea.day_based ? 'Needs yesterday’s prices' : `Needs ${idea.needs}+ candles`}</li>
        {preset.filters.length > 0 && <li className="tag">+ {preset.filters.length} extra check{preset.filters.length === 1 ? '' : 's'}</li>}
      </ul>
      <button type="button" className="fav icon small" aria-pressed={fav} onClick={() => onFav(preset.id)}
        aria-label={`${fav ? 'Remove' : 'Add'} ${preset.name} ${fav ? 'from' : 'to'} favourites`} title={fav ? 'Remove from favourites' : 'Add to favourites'}>
        {fav ? '★' : '☆'}
      </button>
    </div>
  );
}

/** Search, filter and pick a preset. Shows a short "start here" list; never all 100+ cards at once. */
export default function Library({ meta, spec, onPick }) {
  const ideas = useMemo(() => Object.fromEntries(meta.strategies.map((s) => [s.id, s])), [meta]);
  const [favs, setFavs] = useState(loadFavs);
  const [browse, setBrowse] = useState(false);
  const [q, setQ] = useState('');
  const [family, setFamily] = useState('');
  const [horizon, setHorizon] = useState('');
  const [market, setMarket] = useState('');
  const [onlyFavs, setOnlyFavs] = useState(false);
  const [shown, setShown] = useState(PAGE);

  useEffect(() => { try { localStorage.setItem(FAV_KEY, JSON.stringify(favs)); } catch { /* nothing saved */ } }, [favs]);
  useEffect(() => setShown(PAGE), [q, family, horizon, market, onlyFavs]);
  const toggleFav = (id) => setFavs((f) => (f.includes(id) ? f.filter((x) => x !== id) : [...f, id]));

  const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const matches = meta.presets.filter((p) => {
    const idea = ideas[p.idea];
    const text = `${p.name} ${p.why} ${idea.what} ${FAMILY_WORDS[idea.family]} ${idea.market}`.toLowerCase();
    return words.every((w) => text.includes(w))
      && (!family || idea.family === family)
      && (!horizon || idea.horizon === horizon || (idea.horizon === 'both'))
      && (!market || idea.market === market || idea.market === 'any')
      && (!onlyFavs || favs.includes(p.id));
  });
  const byId = Object.fromEntries(meta.presets.map((p) => [p.id, p]));
  const start = meta.start_here.map((id) => byId[id]).filter(Boolean);
  const current = spec.preset && byId[spec.preset];
  const card = (p, group) => (
    <PresetCard key={p.id} group={group} preset={p} idea={ideas[p.idea]} chosen={spec.preset === p.id && spec.strategy === p.idea}
      fav={favs.includes(p.id)} onPick={onPick} onFav={toggleFav} />
  );

  return (
    <div className="library">
      <p className="hint">
        TradeLab has <b>{meta.counts.ideas} different base ideas</b> and <b>{meta.counts.presets} ready-made versions</b> of them
        (other settings or extra checks). Versions of one idea are not new ideas.
      </p>
      <h3 id="start-here">Start here</h3>
      <fieldset className="cards-choice" aria-labelledby="start-here">
        {start.map((p) => card(p, 'start'))}
      </fieldset>
      {current && !meta.start_here.includes(current.id) && (
        <>
          <h3 id="your-choice">Your choice</h3>
          <fieldset className="cards-choice" aria-labelledby="your-choice">{card(current, 'mine')}</fieldset>
        </>
      )}
      {favs.length > 0 && !browse && (
        <p className="hint">You have {favs.length} favourite{favs.length === 1 ? '' : 's'}. Open the full list and tick “Only favourites” to see them.</p>
      )}
      <button type="button" aria-expanded={browse} onClick={() => setBrowse(!browse)}>
        {browse ? 'Hide the full list' : `Browse all ${meta.counts.presets} strategies`}
      </button>
      {browse && (
        <section className="browse" aria-label="All strategies">
          <div className="filters-row">
            <Field label="Search" className="grow">
              {(a) => <input {...a} type="search" value={q} placeholder="e.g. breakout, RSI, gap" onChange={(e) => setQ(e.target.value)} />}
            </Field>
            <Field label="Family">
              {(a) => (
                <select {...a} value={family} onChange={(e) => setFamily(e.target.value)}>
                  <option value="">All families</option>
                  {Object.keys(meta.families).map((f) => <option key={f} value={f}>{FAMILY_WORDS[f] || f}</option>)}
                </select>
              )}
            </Field>
            <Field label="Holding time">
              {(a) => (
                <select {...a} value={horizon} onChange={(e) => setHorizon(e.target.value)}>
                  <option value="">Any</option>
                  <option value="intraday">Intraday (same day)</option>
                  <option value="multi-day">A few days</option>
                </select>
              )}
            </Field>
            <Field label="Market it is meant for">
              {(a) => (
                <select {...a} value={market} onChange={(e) => setMarket(e.target.value)}>
                  <option value="">Any</option>
                  {Object.entries(meta.markets).filter(([m]) => m !== 'any').map(([m, w]) => <option key={m} value={m}>{m[0].toUpperCase() + m.slice(1)}: {w}</option>)}
                </select>
              )}
            </Field>
            <label className="check"><input type="checkbox" checked={onlyFavs} onChange={(e) => setOnlyFavs(e.target.checked)} /> Only favourites</label>
          </div>
          <p className="hint" role="status">{matches.length === 0 ? 'Nothing matches. Clear the search or pick “All families”.'
            : `Showing ${Math.min(shown, matches.length)} of ${matches.length}.`}</p>
          <fieldset className="cards-choice">
            <legend className="sr-only">Matching strategies</legend>
            {matches.slice(0, shown).map((p) => card(p, 'all'))}
          </fieldset>
          {matches.length > shown && <button type="button" onClick={() => setShown(shown + PAGE)}>Show {Math.min(PAGE, matches.length - shown)} more</button>}
        </section>
      )}
    </div>
  );
}
