export const OFFLINE = "Can't reach the TradeLab server. Check that it is running (bash start.sh), then try again.";

// Requests are numbered: an answer to a request sent BEFORE the latest failure says nothing about now,
// so it must not switch the header back to "online".
let sent = 0;
let failed = 0;

/** Call the backend. Every failure becomes an Error with a sentence a person can act on. */
export async function api(path, body, method) {
  const mine = ++sent;
  let res;
  try {
    res = await fetch('/api' + path, {
      method: method || (body ? 'POST' : 'GET'),
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    failed = Math.max(failed, mine);
    window.dispatchEvent(new Event('tradelab:offline'));
    const e = new Error(OFFLINE);
    e.offline = true;
    throw e;
  }
  if (mine > failed) window.dispatchEvent(new Event('tradelab:online'));
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const d = data?.detail;
    let msg = typeof d === 'string' ? d : Array.isArray(d) ? d.map((x) => x.msg).join('; ') : '';
    if (!msg) {
      msg = res.status >= 500
        ? 'Something went wrong on the server. Try again; if it keeps happening, check the terminal running start.sh.'
        : `The request did not work (${res.status}).`;
    }
    const e = new Error(msg);
    e.offline = res.status === 502 && !data; // a proxy in front with no backend
    throw e;
  }
  if (data === null) throw new Error('The server sent an answer TradeLab could not read. Try again.');
  return data;
}

const fmt = (n, digits = 2) => Number(n).toLocaleString('en-IN', { maximumFractionDigits: digits });
/** ₹1,234.5 – no sign. */
export const money = (n) => (n == null || n === '' || Number.isNaN(Number(n)) ? '–' : '₹' + fmt(n));
/** +₹1,234.5 / −₹50 – always signed, so gains and losses do not rely on colour. */
export const signedMoney = (n) => {
  if (n == null || Number.isNaN(Number(n))) return '–';
  const v = Number(n);
  return (v > 0 ? '+' : v < 0 ? '−' : '') + '₹' + fmt(Math.abs(v));
};
export const pct = (n) => (n == null ? '–' : `${Number(n) > 0 ? '+' : Number(n) < 0 ? '−' : ''}${fmt(Math.abs(n))}%`);
export const price = (n) => (n == null ? '–' : fmt(n));
/** 2026-12-01T09:15:00+05:30 -> "1 Dec, 09:15" (already IST from the server). */
export function time(s) {
  if (!s) return '–';
  const [d, t] = s.split('T');
  const [, m, day] = d.split('-');
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return `${Number(day)} ${months[Number(m) - 1]}${t ? ', ' + t.slice(0, 5) : ''}`;
}
