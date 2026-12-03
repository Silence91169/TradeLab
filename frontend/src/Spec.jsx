import { useEffect, useState } from 'react';
import { api } from './api.js';

const GROUPS = [['long_entry', 'Buy when'], ['long_exit', 'Sell when'],
  ['short_entry', 'Short when'], ['short_exit', 'Cover when']];
const newRule = () => ({ left: { type: 'ema', period: 9 }, op: 'crosses_above', right: { type: 'ema', period: 21 } });

function Operand({ value, onChange, operands }) {
  const needsPeriod = ['ema', 'sma', 'rsi', 'atr'].includes(value.type);
  return (
    <>
      <select value={value.type} onChange={(e) => onChange({ type: e.target.value, period: 14, value: 0 })}>
        {operands.map((o) => <option key={o}>{o}</option>)}
      </select>
      {needsPeriod && <input type="number" min="1" value={value.period}
        onChange={(e) => onChange({ ...value, period: Number(e.target.value) })} />}
      {value.type === 'value' && <input type="number" value={value.value}
        onChange={(e) => onChange({ ...value, value: Number(e.target.value) })} />}
    </>
  );
}

const SETTINGS = [['capital', 'Capital ₹'], ['risk_pct', 'Risk per trade %'], ['stop_pct', 'Stop loss %'],
  ['target_pct', 'Target % (0 = none)'], ['leverage', 'Leverage'], ['slippage_bps', 'Slippage (bps)']];

export default function SpecPanel({ meta, spec, setSpec }) {
  const [saved, setSaved] = useState([]);
  const [name, setName] = useState('');
  const [error, setError] = useState('');
  const reload = () => api('/strategies').then(setSaved).catch((e) => setError(e.message));
  useEffect(() => { reload(); }, []);

  const set = (patch) => setSpec((s) => ({ ...s, ...patch }));
  const setting = (k, v) => set({ settings: { ...spec.settings, [k]: v } });
  const current = meta.strategies.find((s) => s.id === spec.strategy);
  const rules = (key) => spec.custom[key] || [];
  const setRules = (key, list) => set({ custom: { ...spec.custom, [key]: list } });

  return (
    <aside className="panel">
      <label>Strategy
        <select value={spec.strategy} onChange={(e) => set({ strategy: e.target.value, params: {} })}>
          {meta.strategies.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
          <option value="custom">Custom rules</option>
        </select>
      </label>
      {current && Object.entries(current.params).map(([k, v]) => (
        <label key={k}>{k}
          <input type="number" value={spec.params[k] ?? v}
            onChange={(e) => set({ params: { ...spec.params, [k]: Number(e.target.value) } })} />
        </label>
      ))}
      {spec.strategy === 'custom' && GROUPS.map(([key, title]) => (
        <fieldset key={key}>
          <legend>{title} (all true)</legend>
          {rules(key).map((r, i) => {
            const update = (patch) => setRules(key, rules(key).map((x, j) => (j === i ? { ...x, ...patch } : x)));
            return (
              <div className="rule" key={i}>
                <Operand value={r.left} operands={meta.operands} onChange={(left) => update({ left })} />
                <select value={r.op} onChange={(e) => update({ op: e.target.value })}>
                  {meta.operators.map((o) => <option key={o}>{o}</option>)}
                </select>
                <Operand value={r.right} operands={meta.operands} onChange={(right) => update({ right })} />
                <button onClick={() => setRules(key, rules(key).filter((_, j) => j !== i))}>×</button>
              </div>
            );
          })}
          <button onClick={() => setRules(key, [...rules(key), newRule()])}>+ condition</button>
        </fieldset>
      ))}

      <label>Candle
        <select value={spec.interval} onChange={(e) => {
          const interval = e.target.value;
          set({ interval, settings: { ...spec.settings, product: interval === '1d' ? 'delivery' : spec.settings.product } });
        }}>
          {meta.intervals.map((i) => <option key={i}>{i}</option>)}
        </select>
      </label>
      <label>Product
        <select value={spec.settings.product} onChange={(e) => setting('product', e.target.value)}>
          <option value="intraday">intraday</option>
          <option value="delivery">delivery</option>
        </select>
      </label>
      {SETTINGS.map(([k, title]) => (
        <label key={k}>{title}
          <input type="number" step="any" value={spec.settings[k]}
            onChange={(e) => setting(k, e.target.value === '' ? '' : Number(e.target.value))} />
        </label>
      ))}
      <label className="check">
        <input type="checkbox" checked={spec.settings.allow_short}
          onChange={(e) => setting('allow_short', e.target.checked)} /> Allow short selling
      </label>

      <fieldset>
        <legend>Saved strategies</legend>
        <div className="rule">
          <input placeholder="name" value={name} onChange={(e) => setName(e.target.value)} />
          <button disabled={!name.trim()} onClick={() => api('/strategies', { ...spec, name: name.trim() })
            .then(reload).catch((e) => setError(e.message))}>Save</button>
        </div>
        {saved.map((s) => (
          <div className="rule" key={s.name}>
            <button onClick={() => { const { name: _, ...rest } = s; setSpec((old) => ({ ...old, ...rest, custom: rest.custom || {} })); }}>
              Load {s.name}
            </button>
            <button onClick={() => api(`/strategies/${encodeURIComponent(s.name)}`, null, 'DELETE').then(reload)}>×</button>
          </div>
        ))}
        {error && <p className="error">{error}</p>}
      </fieldset>
    </aside>
  );
}
