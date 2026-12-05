import { time } from './api.js';
import { useId, useRef } from 'react';

/** A labelled form control with a one-line explanation and an error message. */
export function Field({ label, hint, error, children, className = '' }) {
  const id = useId();
  const hintId = hint ? `${id}-hint` : undefined;
  const errId = error ? `${id}-err` : undefined;
  const describedBy = [hintId, errId].filter(Boolean).join(' ') || undefined;
  const control = typeof children === 'function'
    ? children({ id, 'aria-describedby': describedBy, 'aria-invalid': error ? true : undefined })
    : children;
  return (
    <div className={`field ${error ? 'has-error' : ''} ${className}`}>
      <label htmlFor={id}>{label}</label>
      {control}
      {hint && <small id={hintId} className="hint">{hint}</small>}
      {error && <small id={errId} className="field-error"><span aria-hidden="true">⚠ </span>{error}</small>}
    </div>
  );
}

/** Number box that keeps what the user typed ('' when empty), so mistakes can be explained. */
export function NumberField({ label, hint, error, value, onChange, min, max, step = 'any', suffix }) {
  return (
    <Field label={label} hint={hint} error={error}>
      {(a) => (
        <div className="with-suffix">
          <input {...a} type="number" inputMode="decimal" min={min} max={max} step={step}
            value={value ?? ''} onChange={(e) => onChange(e.target.value === '' ? '' : Number(e.target.value))} />
          {suffix && <span className="suffix" aria-hidden="true">{suffix}</span>}
        </div>
      )}
    </Field>
  );
}

const ICONS = { error: '⚠', warn: '⚠', info: 'ℹ', ok: '✓' };
/** Coloured box that also has an icon and words, so it never relies on colour alone. */
export function Notice({ kind = 'info', title, children, action }) {
  return (
    <div className={`notice ${kind}`} role={kind === 'error' ? 'alert' : 'status'}>
      <span className="notice-icon" aria-hidden="true">{ICONS[kind]}</span>
      <div>
        {title && <b>{title} </b>}
        {children}
        {action && <div className="notice-action">{action}</div>}
      </div>
    </div>
  );
}

export function Loading({ children = 'Loading…' }) {
  return <p className="loading" role="status" aria-live="polite"><span className="spinner" aria-hidden="true" />{children}</p>;
}

export function Empty({ title, children }) {
  return <div className="empty"><b>{title}</b>{children && <p>{children}</p>}</div>;
}

/** Tabs with arrow-key support (WAI-ARIA tabs pattern). */
export function Tabs({ tabs, value, onChange, label = 'Pages' }) {
  const refs = useRef([]);
  function key(e, i) {
    const d = { ArrowRight: 1, ArrowLeft: -1, Home: -i, End: tabs.length - 1 - i }[e.key];
    if (d === undefined) return;
    e.preventDefault();
    const j = (i + d + tabs.length) % tabs.length;
    onChange(tabs[j].id);
    refs.current[j]?.focus();
  }
  return (
    <nav className="tabs" role="tablist" aria-label={label}>
      {tabs.map((t, i) => (
        <button key={t.id} ref={(el) => { refs.current[i] = el; }} role="tab" id={`tab-${t.id}`}
          aria-selected={t.id === value} aria-controls="panel" tabIndex={t.id === value ? 0 : -1}
          className={`tab ${t.id === value ? 'active' : ''} ${t.step ? '' : 'extra'}`}
          onClick={() => onChange(t.id)} onKeyDown={(e) => key(e, i)}>
          {t.step && <span className="step-no" aria-hidden="true">{t.step}</span>}
          <span>{t.label}</span>
        </button>
      ))}
    </nav>
  );
}

export function Stat({ label, value, hint, tone }) {
  return (
    <div className={`stat ${tone || ''}`}>
      <span className="stat-label">{label}</span>
      <b className="stat-value">{value}</b>
      {hint && <small className="hint">{hint}</small>}
    </div>
  );
}

const SOURCE_WORDS = { demo: 'Demo price (made up)', csv: 'Your imported data', upstox: 'Upstox' };

/** Where a price came from and when. Never calls old or demo data live. */
export function PriceSource({ q }) {
  if (!q || !q.source) return null;
  return (
    <span className={`price-source ${q.live ? 'live' : 'not-live'}`}>
      <span aria-hidden="true">{q.live ? '● ' : '○ '}</span>
      Prices: {SOURCE_WORDS[q.source] || q.source} · {q.time_kind} {time(q.as_of)} · <b>{q.live ? 'live' : 'not live'}</b>
    </span>
  );
}

/** Clock time of an ISO string (already IST from the server). */
export function clock(iso) {
  return iso ? iso.split('T')[1]?.slice(0, 8) || '–' : '–';
}

/** The live feed in words, with an icon, so meaning never depends on colour. */
export function feedWords(f, marketOpen) {
  if (!f) return { icon: '…', text: 'Checking the price feed…', tone: '' };
  switch (f.state) {
    case 'demo': return { icon: '○', text: 'Demo prices · not live', tone: 'warn' };
    case 'csv': return { icon: '○', text: 'Imported candles · not live', tone: 'warn' };
    case 'live':
      if (!marketOpen) return { icon: '○', text: `Feed connected · market closed · last tick ${clock(f.last_tick_at)}`, tone: '' };
      if (f.seconds_since_tick != null && f.seconds_since_tick > 60) {
        return { icon: '⚠', text: `No tick for ${Math.round(f.seconds_since_tick)} s · not live`, tone: 'warn' };
      }
      return { icon: '●', text: `Live · last tick ${clock(f.last_tick_at)}`, tone: 'live' };
    case 'silent': return { icon: '⚠', text: 'Feed went quiet · reconnecting · not live', tone: 'warn' };
    case 'connecting': return { icon: '…', text: 'Connecting to the live feed · not live yet', tone: 'warn' };
    case 'reconnecting': return { icon: '↻', text: 'Reconnecting · prices every 30 s meanwhile · not live', tone: 'warn' };
    default: return { icon: '○', text: 'Live feed off · prices every 30 s · not live', tone: 'warn' };
  }
}

export function FeedChip({ feed, marketOpen }) {
  const w = feedWords(feed, marketOpen);
  return (
    <span className={`chip feed-chip ${w.tone}`} title={feed?.last_error || undefined}>
      <span aria-hidden="true">{w.icon} </span>{w.text}
    </span>
  );
}

/** Public demo: a feature that saves something is switched off. Says why and how to get it. */
export function RunItYourself({ children, go }) {
  return (
    <Notice kind="info" title="Available when you run it yourself."
      action={go ? <button onClick={() => go('getlive')}>How to run TradeLab yourself</button> : null}>
      {children} This public demo is shared by everyone, so it does not save anything.
    </Notice>
  );
}
