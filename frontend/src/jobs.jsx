import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from './api.js';

/** Start a long run on the server, follow its progress, and stop it on request. */
export function useJob(initial = null) {
  const [job, setJob] = useState(initial); // { id, state, done, total, message, result, error }
  const [error, setError] = useState('');
  const timer = useRef(null);

  const follow = useCallback((id) => {
    clearTimeout(timer.current);
    const tick = () => api(`/jobs/${encodeURIComponent(id)}`).then((v) => {
      setJob(v);
      if (v.state === 'running') timer.current = setTimeout(tick, 600);
    }).catch((e) => { setError(e.message); setJob((j) => (j ? { ...j, state: 'lost' } : j)); });
    tick();
  }, []);

  useEffect(() => {
    if (initial?.state === 'running') follow(initial.id);
    return () => clearTimeout(timer.current);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const start = useCallback(async (path, body) => {
    setError('');
    try {
      const { job: id } = await api(path, body);
      setJob({ id, state: 'running', done: 0, total: 0, message: 'Starting…' });
      follow(id);
    } catch (e) { setError(e.message); }
  }, [follow]);

  const stop = useCallback(async () => {
    if (!job?.id) return;
    try { setJob(await api(`/jobs/${encodeURIComponent(job.id)}`, null, 'DELETE')); follow(job.id); } catch (e) { setError(e.message); }
  }, [job, follow]);

  return { job, error, start, stop, running: job?.state === 'running' };
}

export function Progress({ job, onStop, what }) {
  if (!job || job.state !== 'running') return null;
  const pct = job.total ? Math.round((job.done / job.total) * 100) : 0;
  return (
    <div className="progress-box" role="status" aria-live="polite">
      <div className="row between">
        <span>{what}: {job.message} {job.total ? `(${pct}%)` : ''}</span>
        <button onClick={onStop}>Stop</button>
      </div>
      <progress max={job.total || 1} value={job.done || 0} aria-label={`${what} progress`} />
    </div>
  );
}
