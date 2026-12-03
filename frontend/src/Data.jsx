import { useState } from 'react';
import { api } from './api.js';

export default function Data({ symbol, spec, provider }) {
  const [message, setMessage] = useState('');
  async function upload(e) {
    const file = e.target.files[0];
    if (!file) return;
    try {
      const r = await api('/import', { symbol, interval: spec.interval, text: await file.text() });
      setMessage(`Imported ${r.rows} candles for ${symbol} (${spec.interval}).`);
    } catch (err) { setMessage(err.message); }
    e.target.value = '';
  }
  return (
    <section>
      <p>Current data source: <b>{provider}</b></p>
      <p>Import your own candles for <b>{symbol}</b> at <b>{spec.interval}</b>. Columns: ts,open,high,low,close,volume.
        Imported data is used when <code>DATA_PROVIDER=csv</code>.</p>
      <input type="file" accept=".csv" onChange={upload} />
      {message && <p className="warn">{message}</p>}
    </section>
  );
}
