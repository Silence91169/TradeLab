import { useEffect, useState } from 'react';
import { api } from './api.js';
import { Field, NumberField, Notice, RunItYourself } from './ui.jsx';
import { fieldError, filterError, paramError, problems, SETTING_RULES } from './validate.js';
import { CANDLES, TERMS } from './words.js';
import Library from './Library.jsx';

export const GROUPS = [['long_entry', 'Buy when'], ['long_exit', 'Sell (exit a buy) when'],
  ['short_entry', 'Sell short when'], ['short_exit', 'Buy back (exit a short) when']];
export const OPERAND_WORDS = { close: 'Price (close)', open: 'Open price', high: 'High price', low: 'Low price',
  volume: 'Volume', vwap: 'Day’s average price (VWAP)', ema: 'Average (EMA)', sma: 'Simple average (SMA)',
  rsi: 'RSI', atr: 'Average move (ATR)', value: 'A number' };
export const OP_WORDS = { '>': 'is above', '<': 'is below', crosses_above: 'crosses above', crosses_below: 'crosses below' };
const newRule = () => ({ left: { type: 'ema', period: 9 }, op: 'crosses_above', right: { type: 'ema', period: 21 } });

function Operand({ value, onChange, operands, label }) {
  const needsPeriod = ['ema', 'sma', 'rsi', 'atr'].includes(value.type);
  return (
    <span className="operand">
      <select aria-label={`${label}: what to compare`} value={value.type}
        onChange={(e) => onChange({ type: e.target.value, period: 14, value: 0 })}>
        {operands.map((o) => <option key={o} value={o}>{OPERAND_WORDS[o] || o}</option>)}
      </select>
      {needsPeriod && <input type="number" min="1" max="500" aria-label={`${label}: length in candles`} value={value.period ?? ''}
        onChange={(e) => onChange({ ...value, period: e.target.value === '' ? '' : Number(e.target.value) })} />}
      {value.type === 'value' && <input type="number" aria-label={`${label}: number`} value={value.value ?? ''}
        onChange={(e) => onChange({ ...value, value: e.target.value === '' ? '' : Number(e.target.value) })} />}
    </span>
  );
}

export function RuleBuilder({ meta, spec, set }) {
  const rules = (key) => spec.custom?.[key] || [];
  const setRules = (key, list) => set({ custom: { ...spec.custom, [key]: list } });
  return (
    <div className="rules">
      <p className="hint">Every condition in a box must be true at the same time. The test acts at the next candle’s open.</p>
      {GROUPS.map(([key, title]) => {
        const short = key.startsWith('short');
        return (
          <fieldset key={key} className="rule-group">
            <legend>{title}</legend>
            {short && !spec.settings.allow_short && <p className="hint">Used only when short selling is on.</p>}
            {rules(key).length === 0 && <p className="hint">No conditions yet.</p>}
            {rules(key).map((r, i) => {
              const update = (patch) => setRules(key, rules(key).map((x, j) => (j === i ? { ...x, ...patch } : x)));
              const n = `${title}, condition ${i + 1}`;
              return (
                <div className="rule" key={i}>
                  <Operand label={`${n}, left`} value={r.left} operands={meta.operands} onChange={(left) => update({ left })} />
                  <select aria-label={`${n}: comparison`} value={r.op} onChange={(e) => update({ op: e.target.value })}>
                    {meta.operators.map((o) => <option key={o} value={o}>{OP_WORDS[o] || o}</option>)}
                  </select>
                  <Operand label={`${n}, right`} value={r.right} operands={meta.operands} onChange={(right) => update({ right })} />
                  <button type="button" className="icon" aria-label={`Remove ${n}`} title="Remove"
                    onClick={() => setRules(key, rules(key).filter((_, j) => j !== i))}>✕</button>
                </div>
              );
            })}
            <button type="button" className="small" onClick={() => setRules(key, [...rules(key), newRule()])}>+ Add condition</button>
          </fieldset>
        );
      })}
    </div>
  );
}

function Saved({ spec, setSpec }) {
  const [saved, setSaved] = useState([]);
  const [name, setName] = useState('');
  const [msg, setMsg] = useState(null);
  const reload = () => api('/strategies').then(setSaved).catch((e) => setMsg({ kind: 'error', text: e.message }));
  useEffect(() => { reload(); }, []);
  const act = (p, ok) => p.then(() => { setMsg({ kind: 'ok', text: ok }); return reload(); })
    .catch((e) => setMsg({ kind: 'error', text: e.message }));
  const save = (e) => {
    e.preventDefault();
    if (!name.trim()) { setMsg({ kind: 'error', text: 'Type a name first' }); return; }
    act(api('/strategies', { ...spec, name: name.trim() }), `Saved “${name.trim()}”.`).then(() => setName(''));
  };
  return (
    <fieldset className="group">
      <legend>Saved setups</legend>
      <form className="row" onSubmit={save} noValidate>
        <Field label="Name this setup" className="grow">
          {(a) => <input {...a} maxLength={60} value={name} placeholder="e.g. My first rule" onChange={(e) => setName(e.target.value)} />}
        </Field>
        <button type="submit">Save</button>
      </form>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
      {saved.length === 0 ? <p className="hint">Nothing saved yet.</p> : (
        <ul className="saved">
          {saved.map((s) => (
            <li key={s.name}>
              <span className="grow">{s.name}</span>
              <button className="small" onClick={() => {
                const { name: _, ...rest } = s;
                setSpec((old) => ({ ...old, ...rest, params: rest.params || {}, custom: rest.custom || {},
                  settings: { ...old.settings, ...rest.settings } }));
                setMsg({ kind: 'ok', text: `Loaded “${s.name}”.` });
              }}>Load</button>
              <button className="small icon" aria-label={`Delete ${s.name}`} title="Delete"
                onClick={() => act(api(`/strategies/${encodeURIComponent(s.name)}`, null, 'DELETE'), `Deleted “${s.name}”.`)}>✕</button>
            </li>
          ))}
        </ul>
      )}
    </fieldset>
  );
}

/** Extra checks that only ever remove entries, e.g. "only with the long-term trend". */
function Filters({ meta, spec, set }) {
  const list = spec.filters || [];
  const daily = spec.interval === '1d';
  const on = (id) => list.find((f) => f.type === id);
  const toggle = (f, checked) => set({ filters: checked
    ? [...list, { type: f.id, ...Object.fromEntries(Object.entries(f.params).map(([k, v]) => [k, v.default])) }]
    : list.filter((x) => x.type !== f.id) });
  const change = (id, k, v) => set({ filters: list.map((x) => (x.type === id ? { ...x, [k]: v } : x)) });
  return (
    <fieldset className="group">
      <legend>Extra checks (filters)</legend>
      <p className="hint">An extra check only removes trades: the rule must agree AND the check must pass. Exits are never blocked.</p>
      {meta.filters.map((f) => {
        const cur = on(f.id);
        const blocked = f.intraday_only && daily;
        return (
          <div key={f.id} className="filter">
            <label className="check">
              <input type="checkbox" checked={!!cur} disabled={blocked && !cur} onChange={(e) => toggle(f, e.target.checked)} />
              {f.name}
            </label>
            <small className="hint">{f.what}{blocked ? ' Needs intraday candles.' : ''}</small>
            {cur && Object.keys(f.params).length > 0 && (
              <div className="form-grid">
                {Object.entries(f.params).map(([k, info]) => (
                  <NumberField key={k} label={info.label} hint={info.hint} value={cur[k]} step={info.whole ? 1 : 'any'} min={0}
                    error={filterError(f, k, cur[k], cur)} onChange={(v) => change(f.id, k, v)} />
                ))}
              </div>
            )}
          </div>
        );
      })}
    </fieldset>
  );
}

export default function StrategyStep({ meta, spec, setSpec, go, status }) {
  const [advanced, setAdvanced] = useState(spec.strategy === 'custom');
  const set = (patch) => setSpec((s) => ({ ...s, ...patch }));
  const setting = (k) => (v) => setSpec((s) => ({ ...s, settings: { ...s.settings, [k]: v } }));
  const current = meta.strategies.find((s) => s.id === spec.strategy);
  const allParams = current ? { ...current.params, ...spec.params } : {};
  const issues = problems(meta, spec);
  const num = (k, label, extra = {}) => (
    <NumberField key={k} label={label} hint={TERMS[k]} value={spec.settings[k]} onChange={setting(k)}
      error={fieldError(SETTING_RULES[k], spec.settings[k]).replace(/^[^:]*: /, '')} {...extra} />
  );

  return (
    <section className="step">
      <header className="step-head">
        <h2>Step 2 · Pick a strategy</h2>
        <p className="lead">A <b>strategy</b> is a fixed rule that decides when to buy and when to sell. The computer follows it exactly.</p>
      </header>

      <Notice kind="info" action={<button onClick={() => go('finder')}>Open the Strategy Finder</button>}>
        Don’t know which to pick? The <b>Strategy Finder</b> tests them all on your stock and throws out the lucky-looking ones.
      </Notice>
      <Library meta={meta} spec={spec}
        onPick={(p) => set({ strategy: p.idea, params: { ...p.params }, filters: p.filters.map((f) => ({ ...f })), preset: p.id })} />
      {spec.strategy === 'custom' && (
        <Notice kind="info">You are using <b>your own rules</b>. Edit them under Advanced below, or pick a card above.</Notice>
      )}

      {current && (
        <fieldset className="group">
          <legend>{current.name} settings</legend>
          <div className="form-grid">
            {Object.entries(current.params).map(([k, def]) => {
              const { label, hint } = current.param_info[k];
              return (
                <NumberField key={k} label={label} hint={`${hint.replace(/\.$/, '')}. Normal: ${def}.`} value={allParams[k]}
                  step={(current.whole || []).includes(k) ? 1 : 'any'} min={0}
                  error={paramError(current, k, allParams[k], allParams).replace(/^[^:]*: /, '')}
                  onChange={(v) => set({ params: { ...spec.params, [k]: v } })} />
              );
            })}
          </div>
        </fieldset>
      )}

      <fieldset className="group">
        <legend>Money and safety</legend>
        <div className="form-grid">
          {num('capital', 'Starting money', { suffix: '₹', min: 1 })}
          {num('stop_pct', 'Stop loss', { suffix: '%', min: 0 })}
          {num('target_pct', 'Target', { suffix: '%', min: 0 })}
        </div>
      </fieldset>

      <details className="advanced" open={advanced} onToggle={(e) => setAdvanced(e.currentTarget.open)}>
        <summary>Advanced settings</summary>
        <div className="form-grid">
          <Field label="Candle size" hint={TERMS.candle}>
            {(a) => (
              <select {...a} value={spec.interval} onChange={(e) => {
                const interval = e.target.value;
                set({ interval, settings: { ...spec.settings, product: interval === '1d' ? 'delivery' : spec.settings.product } });
              }}>
                {meta.intervals.map((i) => <option key={i} value={i}>{CANDLES[i] || i}</option>)}
              </select>
            )}
          </Field>
          <Field label="Product" hint={TERMS.product}
            error={spec.interval === '1d' && spec.settings.product === 'intraday' ? 'Daily candles need Delivery' : ''}>
            {(a) => (
              <select {...a} value={spec.settings.product} onChange={(e) => setting('product')(e.target.value)}>
                <option value="intraday">Intraday (close by 3:15 pm)</option>
                <option value="delivery">Delivery (hold for days)</option>
              </select>
            )}
          </Field>
          {num('risk_pct', 'Risk per trade', { suffix: '%', min: 0 })}
          {num('leverage', 'Leverage', { suffix: '×', min: 0 })}
          {num('slippage_bps', 'Slippage', { suffix: 'bp', min: 0 })}
          <div className="field">
            <label className="check">
              <input type="checkbox" checked={!!spec.settings.allow_short} disabled={spec.settings.product === 'delivery'}
                onChange={(e) => setting('allow_short')(e.target.checked)} /> Allow short selling
            </label>
            <small className="hint">{TERMS.allow_short}{spec.settings.product === 'delivery' && ' Not possible with Delivery.'}</small>
          </div>
        </div>

        <Filters meta={meta} spec={spec} set={set} />

        <fieldset className="group">
          <legend>Make your own rules</legend>
          <label className="check">
            <input type="checkbox" checked={spec.strategy === 'custom'}
              onChange={(e) => set({ strategy: e.target.checked ? 'custom' : 'ema_cross', params: {}, preset: e.target.checked ? null : 'ema_cross' })} />
            Use my own rules instead of a ready-made strategy
          </label>
          {spec.strategy === 'custom' && <RuleBuilder meta={meta} spec={spec} set={set} />}
        </fieldset>

        {status?.public_demo ? (
          <fieldset className="group">
            <legend>Saved setups</legend>
            <RunItYourself go={go}>Saving setups on the server is switched off here.
              {' '}To keep your own rules in this browser, use <button className="link" onClick={() => go('mine')}>Add your strategy</button>.</RunItYourself>
          </fieldset>
        ) : <Saved spec={spec} setSpec={setSpec} />}
      </details>

      {issues.length > 0 && (
        <Notice kind="warn" title="Fix these before testing:">
          <ul className="issues">{issues.map((m) => <li key={m}>{m}</li>)}</ul>
        </Notice>
      )}
      <div className="next">
        <button onClick={() => go('stock')}>← Back</button>
        <button className="primary" onClick={() => go('test')}>Next: test it →</button>
      </div>
    </section>
  );
}
