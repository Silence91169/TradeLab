import { useEffect, useState } from 'react';
import { api, pct, signedMoney } from './api.js';
import { Field, Loading, Notice, NumberField, Stat } from './ui.jsx';
import { problems } from './validate.js';
import { GROUPS, OP_WORDS, OPERAND_WORDS, RuleBuilder } from './Spec.jsx';
import { CANDLE_ADJ } from './words.js';

const KEY = 'tradelab.my-strategies.v1';
const ISSUES = 'https://github.com/Silence91169/TradeLab/issues/new';
const MAX_URL = 7000; // GitHub refuses very long links ("414 URI Too Long")
const MAX_RULES = 8;  // conditions per box

export function loadMine() {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) || '[]');
    return Array.isArray(v) ? v.filter((s) => s && typeof s.name === 'string' && s.custom && typeof s.custom === 'object') : [];
  } catch { return []; }
}
function storeMine(list) {
  try { localStorage.setItem(KEY, JSON.stringify(list)); return true; } catch { return false; }
}

const operand = (o) => (o.type === 'value' ? String(o.value)
  : ['ema', 'sma', 'rsi', 'atr'].includes(o.type) ? `${OPERAND_WORDS[o.type]} of ${o.period} candles` : OPERAND_WORDS[o.type] || o.type);
/** "Buy when: Average (EMA) of 9 candles crosses above Average (EMA) of 21 candles" – one line per box. */
export function rulesInWords(custom) {
  return GROUPS.filter(([k]) => custom?.[k]?.length)
    .map(([k, title]) => `${title}: ${custom[k].map((r) => `${operand(r.left)} ${OP_WORDS[r.op] || r.op} ${operand(r.right)}`).join(' AND ')}`);
}

const hasShort = (custom) => (custom?.short_entry?.length || 0) > 0;

/** The spec a test uses: your rules, stop and target; everything else from your current settings. */
function testSpec(base, s) {
  const daily = base.interval === '1d';
  return { ...base, strategy: 'custom', preset: null, params: {}, filters: [], custom: s.custom,
    settings: { ...base.settings, stop_pct: s.stop_pct, target_pct: s.target_pct,
      product: daily ? 'delivery' : 'intraday', allow_short: hasShort(s.custom) && !daily } };
}

function issueLink(s, result) {
  const words = rulesInWords(s.custom);
  const q = new URLSearchParams({
    template: 'strategy_suggestion.yml',
    title: `Strategy idea: ${s.name}`,
    name: s.name,
    description: s.description || '',
    rules: `${words.join('\n')}\n\n\`\`\`json\n${JSON.stringify(s.custom)}\n\`\`\``,
    stop: `${s.stop_pct}%`,
    target: s.target_pct ? `${s.target_pct}%` : 'none',
  });
  if (result) q.set('results', result);
  let url = `${ISSUES}?${q}`;
  if (url.length > MAX_URL) { q.set('rules', words.join('\n')); url = `${ISSUES}?${q}`; }
  return url.length > MAX_URL ? null : url;
}

const blank = (spec) => ({ name: '', description: '', custom: { long_entry: [], long_exit: [] },
  stop_pct: spec.settings.stop_pct, target_pct: spec.settings.target_pct });

/** Make a strategy from rules (no code), test it at once, keep it in this browser, suggest it on GitHub. */
export default function MyStrategy({ meta, spec, setSpec, symbol, days, status, go }) {
  const [form, setForm] = useState(() => blank(spec));
  const [mine, setMine] = useState(loadMine);
  const [msg, setMsg] = useState(null);
  const [shown, setShown] = useState(false); // show mistakes only after the first try
  const [test, setTest] = useState(null);     // { name, result, error, busy, words }
  const set = (patch) => setForm((f) => ({ ...f, ...patch }));
  useEffect(() => { if (!storeMine(mine)) setMsg({ kind: 'warn', text: 'This browser does not let TradeLab keep anything (private mode?). Your strategy works until you close the page.' }); }, [mine]);

  const tooMany = Object.values(form.custom).some((l) => l.length > MAX_RULES);
  const errors = {
    name: !form.name.trim() ? 'Give it a name' : form.name.trim().length > 60 ? 'Use 60 letters or fewer' : '',
    description: form.description.length > 500 ? 'Use 500 letters or fewer' : '',
    stop_pct: !(Number(form.stop_pct) > 0 && Number(form.stop_pct) < 100) || form.stop_pct === '' ? 'Type a stop loss above 0 and below 100' : '',
    target_pct: form.target_pct === '' || !(Number(form.target_pct) >= 0 && Number(form.target_pct) <= 1000) ? 'Type 0 (no target) or a target up to 1000' : '',
  };
  const ruleProblems = [...problems(meta, testSpec(spec, form)).filter((p) => !/Stop loss|Target/.test(p)),
    ...(tooMany ? [`Use at most ${MAX_RULES} conditions in a box`] : [])];
  const invalid = Object.values(errors).some(Boolean) || ruleProblems.length > 0;

  async function runTest(s) {
    const ts = testSpec(spec, s);
    setTest({ name: s.name, busy: true });
    try {
      const r = await api('/backtest', { ...ts, symbol, days });
      const m = r.metrics;
      const where = `${symbol}, ${days} days of ${CANDLE_ADJ[ts.interval]} candles${status?.real_data ? '' : ', DEMO (made-up) prices'}`;
      setTest({ name: s.name, result: m, where,
        words: `Tested in TradeLab on ${where}: ${m.trades} trades, ${signedMoney(m.net_pnl)} after charges (${pct(m.return_pct)}), `
          + `won ${m.win_rate}%, biggest drop ${m.max_drawdown_pct}%, buy and hold ${pct(m.buy_hold_pct)}.` });
    } catch (e) {
      setTest({ name: s.name, error: e.message });
    }
  }

  function save(e) {
    e.preventDefault();
    setShown(true);
    if (invalid) { setMsg({ kind: 'error', text: 'Fix the boxes marked ⚠ first.' }); return; }
    const s = { id: `${Date.now()}`, name: form.name.trim(), description: form.description.trim(), custom: form.custom,
      stop_pct: Number(form.stop_pct), target_pct: Number(form.target_pct) };
    setMine((list) => [s, ...list.filter((x) => x.name !== s.name)].slice(0, 50));
    setMsg({ kind: 'ok', text: `Kept “${s.name}” in this browser. Testing it now…` });
    setForm(blank(spec));
    setShown(false);
    runTest(s);
  }

  return (
    <section className="step my-strategy">
      <header className="step-head">
        <h2>Add your strategy</h2>
        <p className="lead">Describe a strategy with simple rules, no code. TradeLab tests it straight away on {symbol}.
          It stays in this browser only: nothing is saved on the server.</p>
      </header>

      <form className="panel-card" onSubmit={save} noValidate>
        <h3>Your strategy</h3>
        <div className="form-grid">
          <Field label="Name" error={shown ? errors.name : ''}>
            {(a) => <input {...a} maxLength={60} value={form.name} placeholder="e.g. Morning trend" onChange={(e) => set({ name: e.target.value })} />}
          </Field>
        </div>
        <Field label="What is the idea? (optional)" hint="One or two sentences, so others understand it." error={errors.description}>
          {(a) => <textarea {...a} rows={3} maxLength={500} value={form.description} onChange={(e) => set({ description: e.target.value })} />}
        </Field>
        <h4>Rules</h4>
        <RuleBuilder meta={meta} spec={{ custom: form.custom, settings: { allow_short: true } }} set={(p) => set(p)} />
        <p className="hint">“Sell short” rules are tested with intraday trades only.</p>
        <div className="form-grid">
          <NumberField label="Stop loss" suffix="%" min={0} value={form.stop_pct} error={shown ? errors.stop_pct : ''}
            hint="Close the trade if the price moves this far against you." onChange={(v) => set({ stop_pct: v })} />
          <NumberField label="Target" suffix="%" min={0} value={form.target_pct} error={shown ? errors.target_pct : ''}
            hint="Close the trade at this gain. 0 means no target." onChange={(v) => set({ target_pct: v })} />
        </div>
        {shown && ruleProblems.length > 0 && (
          <Notice kind="warn" title="Fix these first:"><ul className="issues">{ruleProblems.map((p) => <li key={p}>{p}</li>)}</ul></Notice>
        )}
        <button type="submit" className="primary">Keep it and test it</button>
        <p className="hint">The test uses your other settings (starting money, risk, candle size) from “Pick a strategy”.</p>
      </form>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}

      {test && (
        <div className="panel-card" aria-live="polite">
          <h3>Test of “{test.name}”</h3>
          {test.busy && <Loading>Testing on {symbol}…</Loading>}
          {test.error && <Notice kind="error">{test.error}</Notice>}
          {test.result && (
            <>
              <p className="hint">On {test.where}. Past results do not predict future results.</p>
              <div className="stats">
                <Stat label="Result after charges" value={signedMoney(test.result.net_pnl)}
                  tone={test.result.net_pnl > 0 ? 'up' : test.result.net_pnl < 0 ? 'down' : ''} hint={pct(test.result.return_pct)} />
                <Stat label="Trades" value={test.result.trades} />
                <Stat label="Won" value={`${test.result.win_rate}%`} />
                <Stat label="Biggest drop" value={`${test.result.max_drawdown_pct}%`} />
                <Stat label="Buy and hold" value={pct(test.result.buy_hold_pct)} hint="Just holding the stock" />
              </div>
              {test.result.trades === 0 && <Notice kind="warn">Your rules never traded here. Try more days or easier conditions.</Notice>}
            </>
          )}
        </div>
      )}

      <h3>Your strategies in this browser</h3>
      {mine.length === 0 ? <p className="hint">None yet. Make one above.</p> : (
        <ul className="mine-list">
          {mine.map((s) => {
            const link = issueLink(s, test?.name === s.name ? test.words : '');
            return (
              <li key={s.id} className="panel-card">
                <div className="row between">
                  <b>{s.name}</b>
                  <span className="hint">stop {s.stop_pct}% · target {s.target_pct ? `${s.target_pct}%` : 'none'}</span>
                </div>
                {s.description && <p>{s.description}</p>}
                <ul className="issues">{rulesInWords(s.custom).map((w) => <li key={w}>{w}</li>)}</ul>
                <div className="row">
                  <button onClick={() => runTest(s)}>Test again</button>
                  <button onClick={() => { setSpec(testSpec(spec, s)); go('test'); }}>Open in “Test it”</button>
                  {link
                    ? <a className="button-link" href={link} target="_blank" rel="noopener noreferrer">Suggest it to the project ↗</a>
                    : <span className="hint">Too long to suggest by link: shorten the description or rules.</span>}
                  <button className="small icon" aria-label={`Delete ${s.name}`} title="Delete"
                    onClick={() => { setMine((list) => list.filter((x) => x.id !== s.id)); if (test?.name === s.name) setTest(null); }}>✕</button>
                </div>
              </li>
            );
          })}
        </ul>
      )}
      <p className="hint">“Suggest it to the project” opens GitHub in a new tab with a form already filled in. Nothing is sent
        until you check it and press Submit there (you need a GitHub account). Only rules and settings are shared, never code.</p>
    </section>
  );
}
