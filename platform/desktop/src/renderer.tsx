import { StrictMode, useCallback, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import type { CommandType, DeskAPI, JournalEvent, Snapshot } from './contracts';

declare global {
  interface Window { desk: DeskAPI; }
}

const PHASES = ['search', 'shortlist', 'documents', 'review', 'submitting', 'receipt'];

function errorCode(error: unknown): string {
  return /DESK:([A-Za-z0-9_]+)/.exec(String(error))?.[1] ?? 'HOST_ERROR';
}

function merge(current: JournalEvent[], next: Snapshot): JournalEvent[] {
  const runId = next.run?.id;
  const byId = new Map<string, JournalEvent>();
  for (const event of [...current, ...next.events]) {
    if (event.runId === runId) byId.set(event.eventId, event);
  }
  return [...byId.values()].sort((a, b) => a.seq - b.seq);
}

function App() {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [events, setEvents] = useState<JournalEvent[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const apply = useCallback((next: Snapshot) => {
    setSnapshot(next);
    setEvents((current) => merge(current, next));
  }, []);

  const refresh = useCallback(async () => {
    try {
      apply(await window.desk.snapshot());
    } catch (cause) {
      setError(errorCode(cause));
    }
  }, [apply]);

  useEffect(() => {
    void refresh();
    const onFocus = () => void refresh();
    window.addEventListener('focus', onFocus);
    return () => window.removeEventListener('focus', onFocus);
  }, [refresh]);

  const run = snapshot?.run ?? null;
  const terminal = run !== null && /^(completed|cancell?ed)$/.test(run.status);
  const reconciling = run !== null && !terminal && /reconcil/.test(`${run.status} ${run.phase}`);
  const paused = run?.status === 'paused';
  const active = run !== null && !terminal && !paused && !reconciling;
  const ready = snapshot !== null && !snapshot.locked && !busy;

  async function send(type: CommandType) {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const starting = type === 'run.start';
      apply(await window.desk.command(type, starting ? null : run!.id, starting ? 0 : run!.revision));
    } catch (cause) {
      setError(errorCode(cause));
      // The view may be stale, so fetch the host's current state.
      await refresh();
    } finally {
      setBusy(false);
    }
  }

  async function reload() {
    if (!run) return;
    setBusy(true);
    setError('');
    try {
      const history = await window.desk.replay(run.id, 0);
      setEvents(history);
      setNotice(`Reloaded ${history.length} journal ${history.length === 1 ? 'event' : 'events'}.`);
    } catch (cause) {
      setError(errorCode(cause));
    } finally {
      setBusy(false);
    }
  }

  const phaseIndex = run ? PHASES.indexOf(reconciling && run.phase === 'reconciliation' ? 'submitting' : run.phase) : -1;

  return (
    <div className="shell">
      <header>
        <div>
          <p className="eyebrow">Midnight &amp; Honey</p>
          <h1>The Desk</h1>
        </div>
        <p className="badge">Local fake runtime · no external actions</p>
      </header>

      <main aria-busy={busy}>
        {snapshot?.locked && <p className="alert" role="status">The Desk is locked. Controls are disabled until the screen is unlocked.</p>}
        {error && <p className="alert danger" role="alert">The request could not be completed. Error code: {error}</p>}
        {reconciling && (
          <section className="alert danger" aria-labelledby="reconcile-title">
            <h2 id="reconcile-title">Reconciliation needed</h2>
            <p>This run was interrupted while submitting, so its outcome is treated as unknown. It will not be retried automatically. In this P1 demo nothing was sent anywhere. Cancel the run to continue.</p>
          </section>
        )}

        <section className="card" aria-labelledby="run-title">
          <h2 id="run-title">Current run</h2>
          {snapshot === null ? <p>{error ? 'Run state is unavailable.' : 'Loading…'}</p> : run === null ? (
            <p>No run yet. Start the demo to walk through a simulated application.</p>
          ) : (
            <>
              <dl role="status">
                <div><dt>Status</dt><dd>{run.status}</dd></div>
                <div><dt>Phase</dt><dd>{run.phase}</dd></div>
                <div><dt>Revision</dt><dd>{run.revision}</dd></div>
              </dl>
              <ol className="phases" aria-label="Run phases">
                {PHASES.map((phase, index) => (
                  <li key={phase} className={index < phaseIndex ? 'done' : index === phaseIndex ? 'current' : ''} aria-current={index === phaseIndex ? 'step' : undefined}>
                    {phase}
                  </li>
                ))}
              </ol>
            </>
          )}
          <div className="controls" role="group" aria-label="Run controls">
            <button className="primary" disabled={!ready || !(run === null || terminal)} onClick={() => void send('run.start')}>Start demo</button>
            <button disabled={!ready || !active} onClick={() => void send('run.advance')}>Advance step</button>
            <button disabled={!ready || !active} onClick={() => void send('run.pause')}>Pause</button>
            <button disabled={!ready || !paused || reconciling} onClick={() => void send('run.resume')}>Resume</button>
            <button className="cancel" disabled={!ready || run === null || terminal} onClick={() => void send('run.cancel')}>Cancel</button>
          </div>
        </section>

        <section className="card" aria-labelledby="journal-title">
          <div className="heading">
            <h2 id="journal-title">Event journal</h2>
            <button disabled={!run || busy} onClick={() => void reload()}>Reload history</button>
          </div>
          <p className="muted" role="status">{notice}</p>
          {events.length === 0 ? <p className="muted">No events to show.</p> : (
            <ol className="journal">
              {events.map((event) => (
                <li key={event.eventId}>
                  <span className="seq">#{event.seq}</span>
                  <strong>{event.type}</strong>
                  <time dateTime={event.timestampUtc}>{event.timestampUtc}</time>
                  {Object.keys(event.redactedBody).length > 0 && (
                    <span className="body">{Object.entries(event.redactedBody).map(([key, value]) => `${key}: ${value}`).join(' · ')}</span>
                  )}
                </li>
              ))}
            </ol>
          )}
        </section>
      </main>
    </div>
  );
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>);
