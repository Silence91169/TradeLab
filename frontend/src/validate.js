// Client-side checks that mirror the backend, so mistakes are explained before anything is sent.

const isNum = (v) => v !== '' && v != null && Number.isFinite(Number(v));

export const SETTING_RULES = {
  capital: ['Starting money', (v) => v > 0 || 'must be more than 0', (v) => v <= 1e10 || 'is too big'],
  stop_pct: ['Stop loss %', (v) => v > 0 || 'must be more than 0', (v) => v < 100 || 'must be below 100'],
  target_pct: ['Target %', (v) => v >= 0 || 'cannot be negative (use 0 for no target)', (v) => v <= 1000 || 'is too big'],
  risk_pct: ['Risk per trade %', (v) => v > 0 || 'must be more than 0', (v) => v <= 100 || 'must be 100 or less'],
  leverage: ['Leverage', (v) => v > 0 || 'must be more than 0', (v) => v <= 5 || 'must be 5 or less'],
  slippage_bps: ['Slippage', (v) => v >= 0 || 'cannot be negative', (v) => v <= 1000 || 'is too big'],
};

export function fieldError(rules, value) {
  const [label, ...checks] = rules;
  if (!isNum(value)) return `${label}: type a number`;
  for (const c of checks) {
    const r = c(Number(value));
    if (r !== true) return `${label} ${r}`;
  }
  return '';
}

/** `idea` is one entry of meta.strategies: it carries the labels, limits and whole-number settings. */
export function paramError(idea, key, value, all) {
  const info = idea?.param_info?.[key] || {};
  const label = info.label || key;
  if (!isNum(value)) return `${label}: type a number`;
  const v = Number(value);
  if (v <= 0) return `${label} must be more than 0`;
  if ((idea?.whole || []).includes(key) && !Number.isInteger(v)) return `${label} must be a whole number`;
  const max = info.max ?? 500;
  if (v > max) return `${label} must be ${max} or less`;
  if (info.under != null && v >= info.under) return `${label} must be below ${info.under}`;
  if (info.over != null && v <= info.over) return `${label} must be above ${info.over}`;
  for (const [a, b, msg] of idea?.order || []) {
    if (key === b && isNum(all[a]) && Number(all[a]) >= v) return msg;
  }
  return '';
}

/** `f` is one entry of meta.filters. Returns '' when the value is fine. */
export function filterError(f, key, value, all) {
  const info = f.params[key];
  if (!isNum(value)) return 'Type a number';
  const v = Number(value);
  if (info.whole && !Number.isInteger(v)) return 'Must be a whole number';
  if (f.id === 'time' && key === 'start' ? v < 0 : v <= 0) return 'Must be more than 0';
  if (v > info.max) return `Must be ${info.max} or less`;
  if (f.id === 'time' && key === 'end' && isNum(all.start) && Number(all.start) >= v) return 'Must be after the start';
  return '';
}

/** Every problem with the current setup, as plain sentences. Empty list = ready to test. */
export function problems(meta, spec) {
  const out = [];
  const st = meta.strategies.find((s) => s.id === spec.strategy);
  if (st) {
    const all = { ...st.params, ...spec.params };
    for (const k of Object.keys(st.params)) {
      const e = paramError(st, k, all[k], all);
      if (e) out.push(e);
    }
  } else if (spec.strategy === 'custom') {
    const n = ['long_entry', 'short_entry'].reduce((a, k) => a + (spec.custom?.[k]?.length || 0), 0);
    if (!n) out.push('Your own rules need at least one “Buy when” condition');
    for (const list of Object.values(spec.custom || {})) {
      for (const r of list) {
        for (const side of [r.left, r.right]) {
          if (['ema', 'sma', 'rsi', 'atr'].includes(side.type) && !(isNum(side.period) && Number.isInteger(Number(side.period)) && side.period >= 1 && side.period <= 500)) {
            out.push('Each average or RSI in your rules needs a whole-number length from 1 to 500');
          }
          if (side.type === 'value' && !isNum(side.value)) out.push('Each number in your rules must be filled in');
        }
      }
    }
  }
  for (const flt of spec.filters || []) {
    const f = meta.filters?.find((x) => x.id === flt.type);
    if (!f) continue;
    for (const k of Object.keys(f.params)) {
      const e = filterError(f, k, flt[k], flt);
      if (e) out.push(`${f.name}: ${f.params[k].label.toLowerCase()} ${e.toLowerCase()}`);
    }
    if (f.intraday_only && spec.interval === '1d') out.push(`“${f.name}” needs intraday candles. Turn it off or pick a smaller candle size.`);
  }
  for (const [k, rules] of Object.entries(SETTING_RULES)) {
    const e = fieldError(rules, spec.settings[k]);
    if (e) out.push(e);
  }
  if (spec.interval === '1d' && spec.settings.product === 'intraday') {
    out.push('Daily candles need the “Delivery” product, because intraday trades close the same day');
  }
  return [...new Set(out)];
}

export const SYMBOL_RE = /^[A-Z0-9][A-Z0-9&-]{0,29}$/;
/** `demoList` is the watchlist when the app runs on demo data: only those stocks have prices. */
export function symbolError(s, demoList) {
  const v = s.trim().toUpperCase();
  if (!v) return 'Type a stock symbol, for example RELIANCE';
  if (!SYMBOL_RE.test(v)) return 'Use letters and numbers only, for example TCS';
  if (demoList && !demoList.includes(v)) return `Demo mode only has made-up prices for ${demoList.join(', ')}. Pick one of those.`;
  return '';
}
