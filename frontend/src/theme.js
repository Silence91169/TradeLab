import { useEffect, useState } from 'react';

const KEY = 'tradelab.theme';

/** Light or dark. Starts from the computer's setting, then remembers the user's choice. */
export function useTheme() {
  const [theme, setTheme] = useState(() => {
    try {
      const saved = localStorage.getItem(KEY);
      if (saved === 'light' || saved === 'dark') return saved;
    } catch { /* private mode */ }
    return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  });
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem(KEY, theme); } catch { /* private mode */ }
    window.dispatchEvent(new Event('tradelab:theme'));
  }, [theme]);
  return [theme, () => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))];
}

/** Read a colour token from the stylesheet (charts cannot use CSS variables directly). */
export function token(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || '#888';
}

/** Re-render charts when the theme changes. */
export function useThemeVersion() {
  const [v, setV] = useState(0);
  useEffect(() => {
    const on = () => setV((x) => x + 1);
    window.addEventListener('tradelab:theme', on);
    return () => window.removeEventListener('tradelab:theme', on);
  }, []);
  return v;
}
