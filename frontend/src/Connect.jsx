import { useEffect, useState } from 'react';
import { api } from './api.js';
import { Field, Loading, Notice } from './ui.jsx';

const TOKEN_PAGE = 'https://account.upstox.com/developer/apps#analytics';
const TOKEN_DOCS = 'https://upstox.com/developer/api-documentation/analytics-token';
const REPO = 'https://github.com/Silence91169/TradeLab';
const COMMANDS = 'git clone https://github.com/Silence91169/TradeLab.git\ncd TradeLab\nbash start.sh';

function TokenSteps() {
  return (
    <ol className="steps">
      <li>Open <a href={TOKEN_PAGE} target="_blank" rel="noreferrer">Upstox Developer Apps → Analytics</a> and log in to Upstox.</li>
      <li>Press <b>Generate Token</b>, then <b>Confirm</b>.</li>
      <li>Press the <b>copy icon</b> next to the token. It is free, can only read market data (it cannot place orders) and
        works for 1 year. You can have one at a time: making a new one replaces the old one.</li>
    </ol>
  );
}

/** Copy text to the clipboard, saying so out loud for screen readers. */
function CopyButton({ text, label = 'Copy' }) {
  const [done, setDone] = useState('');
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setDone('Copied');
    } catch {
      setDone('Could not copy: select the text and copy it yourself');
    }
    setTimeout(() => setDone(''), 4000);
  }
  return (
    <span className="copy">
      <button type="button" className="small" onClick={copy}>{label}</button>
      <span role="status" aria-live="polite" className="hint">{done}</span>
    </span>
  );
}

/** Local app: paste a token, test it, use live data at once. */
export function ConnectLive({ onChanged }) {
  const [info, setInfo] = useState(null);
  const [token, setToken] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const [confirm, setConfirm] = useState(false);
  const [loadError, setLoadError] = useState('');

  const load = () => api('/connection').then((d) => { setInfo(d); setLoadError(''); }).catch((e) => setLoadError(e.message));
  useEffect(() => { load(); }, []);

  async function connect(e) {
    e.preventDefault();
    if (!token.trim()) { setResult({ ok: false, text: 'Paste your Upstox Analytics Token first.' }); return; }
    setBusy(true);
    setResult(null);
    try {
      const d = await api('/connection', { token: token.trim() });
      setInfo(d);
      setToken('');
      setResult({ ok: true, text: d.message });
      onChanged?.();
    } catch (err) {
      setResult({ ok: false, text: err.message });
    } finally {
      setBusy(false);
    }
  }

  async function disconnect() {
    setBusy(true);
    setResult(null);
    try {
      const d = await api('/connection', null, 'DELETE');
      setInfo(d);
      setConfirm(false);
      setResult({ ok: true, text: d.message });
      onChanged?.();
    } catch (err) {
      setResult({ ok: false, text: err.message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="step connect">
      <header className="step-head">
        <h2>Connect live data</h2>
        <p className="lead">Use real NSE prices from your own Upstox account. It takes a minute, and you need no restart.</p>
      </header>
      {loadError && <Notice kind="error" action={<button onClick={load}>Try again</button>}>{loadError}</Notice>}
      {!info && !loadError && <Loading>Checking the connection…</Loading>}
      {info && (
        <>
          <div className="panel-card">
            <h3>Now</h3>
            {info.source === 'app' && <p className="state-line"><span aria-hidden="true">● </span><b>Connected to Upstox.</b> TradeLab uses real NSE prices.</p>}
            {info.source === 'env' && <p className="state-line"><span aria-hidden="true">● </span><b>Connected to Upstox</b> with the token in your <code>.env</code> file. TradeLab uses real NSE prices.</p>}
            {!info.live && <p className="state-line"><span aria-hidden="true">○ </span><b>Not connected.</b> TradeLab shows made-up demo prices.</p>}
            {info.can_disconnect && !confirm && (
              <button onClick={() => setConfirm(true)} disabled={busy}>Disconnect…</button>
            )}
            {confirm && (
              <Notice kind="warn" title="Disconnect?" action={
                <><button className="danger" onClick={disconnect} disabled={busy}>Yes, disconnect and delete the token</button>{' '}
                  <button onClick={() => setConfirm(false)} disabled={busy}>Keep it</button></>}>
                TradeLab will delete the token from this computer and go back to demo prices. Upstox keeps your token
                working until it expires, so you can paste it again later.
              </Notice>
            )}
            {info.source === 'env' && (
              <p className="hint">To stop using the token in <code>.env</code>, delete the line <code>UPSTOX_ANALYTICS_TOKEN=…</code> there and restart TradeLab. A token pasted below replaces it.</p>
            )}
          </div>

          {result && <Notice kind={result.ok ? 'ok' : 'error'} title={result.ok ? 'Done.' : 'Not connected.'}>{result.text}</Notice>}

          <div className="panel-card">
            <h3>{info.live ? 'Use a different token' : 'Connect in three steps'}</h3>
            <TokenSteps />
            <form onSubmit={connect} noValidate className="token-form">
              <Field label="Upstox Analytics Token"
                hint="Paste it here. TradeLab checks it with Upstox, then keeps it in a file only you can read on this computer. It is never shown again or sent anywhere except Upstox.">
                {(a) => (
                  <input {...a} type="password" value={token} onChange={(e) => setToken(e.target.value)}
                    autoComplete="off" spellCheck={false} autoCapitalize="off" autoCorrect="off" maxLength={5000}
                    placeholder="Paste your token" disabled={busy} />
                )}
              </Field>
              <button type="submit" className="primary" disabled={busy}>{busy ? 'Checking with Upstox…' : 'Connect'}</button>
            </form>
          </div>
          <p className="hint">Prefer a settings file? <code>DATA_PROVIDER=upstox</code> and <code>UPSTOX_ANALYTICS_TOKEN=…</code> in
            <code> .env</code> still work (restart needed). A token connected here wins over <code>.env</code>.</p>
        </>
      )}
    </section>
  );
}

/** Public demo website: explain, never ask for a token. */
export function GetLive() {
  return (
    <section className="step get-live">
      <header className="step-head">
        <h2>Get live data</h2>
        <p className="lead">This website only shows made-up demo prices. For real NSE prices, run TradeLab on your own computer.
          It is free and takes about ten minutes the first time.</p>
      </header>

      <div className="panel-card">
        <h3>Why on your own computer?</h3>
        <ul>
          <li>Live prices come from <b>your own Upstox account</b>, through a token that works like a key to it.
            Upstox says: do not share this token with anyone.</li>
          <li>So this website <b>never asks for a token</b>, and refuses one if it is sent.</li>
          <li>On your computer, TradeLab keeps the token in a file only you can read and sends it only to Upstox.
            Upstox market data is also meant for your own use.</li>
        </ul>
      </div>

      <div className="panel-card">
        <h3>1. Get an Upstox Analytics Token</h3>
        <TokenSteps />
        <p className="hint">Official guide: <a href={TOKEN_DOCS} target="_blank" rel="noreferrer">Upstox: Analytics Token</a>.
          You need an Upstox account.</p>
      </div>

      <div className="panel-card">
        <h3>2. Download and start TradeLab</h3>
        <p>You need <b>Python 3.11 or newer</b> (<a href="https://www.python.org/downloads/" target="_blank" rel="noreferrer">python.org</a>) and
          {' '}<b>Node.js 22.12 or newer</b> (<a href="https://nodejs.org" target="_blank" rel="noreferrer">nodejs.org</a>).</p>
        <p><b>On a Mac, the easy way:</b> download TradeLab from <a href={REPO} target="_blank" rel="noreferrer">GitHub</a> (Code → Download ZIP),
          open the folder and double-click <b>start.command</b>. The first time, right-click it, choose <b>Open</b>, then <b>Open</b> again.
          It checks what is missing, explains it, starts TradeLab and opens your browser.</p>
        <p><b>Or in a terminal</b> (Mac or Linux):</p>
        <div className="code-copy">
          <pre aria-label="Commands to download and start TradeLab"><code>{COMMANDS}</code></pre>
          <CopyButton text={COMMANDS} label="Copy the commands" />
        </div>
        <p className="hint">TradeLab then opens at <code>http://127.0.0.1:8000</code> on your computer.</p>
      </div>

      <div className="panel-card">
        <h3>3. Connect</h3>
        <p>In TradeLab on your computer, open <b>Help → Connect live data</b>, paste the token and press <b>Connect</b>.
          TradeLab checks it with Upstox and switches to real prices straight away.</p>
      </div>
    </section>
  );
}
