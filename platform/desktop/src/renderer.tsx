import { StrictMode, useCallback, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import type { CommandType, DeskAPI, GmailAction, GmailSnapshot, InboxItem, JournalEvent, PracticeAction, PracticeSnapshot, Provider, RuntimeAction, RuntimeConnection, RuntimeSnapshot, Snapshot } from './contracts';
import { formatWhen } from './when';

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

const PROVIDERS: { id: Provider; name: string }[] = [
  { id: 'codex', name: 'Codex' },
  { id: 'claude', name: 'Claude Code' },
];

const STATUS_LABELS: Record<RuntimeConnection['status'], string> = {
  connected: 'Connected',
  disconnected: 'Disconnected',
  limited: 'Usage limit reached',
  unavailable: 'Unavailable',
  error: 'Error',
};

/** Accepts epoch seconds or milliseconds. */
function formatReset(value: number | null | undefined): string {
  if (value === null || value === undefined) return 'Unknown';
  const date = new Date(value < 1e12 ? value * 1000 : value);
  return formatWhen(date);
}

/** A mail Date header in the Desk's format and zone; the header itself if it cannot be read. */
function shownDate(value: string): string {
  const shown = formatWhen(value);
  return shown === 'Unknown' ? value : shown;
}

function formatCount(value: number | null | undefined): string {
  return value === null || value === undefined ? 'Unknown' : value.toLocaleString();
}

function ConnectionCard({ provider, name, connection, disabled, onAction }: {
  provider: Provider;
  name: string;
  connection: RuntimeConnection | undefined;
  disabled: boolean;
  onAction: (action: RuntimeAction, provider: Provider) => void;
}) {
  const titleId = `${provider}-title`;
  const hintId = `${provider}-check-hint`;
  const used = connection?.quota?.usedPercent;
  const lastError = connection?.lastError;
  return (
    <article className="connection" aria-labelledby={titleId}>
      <div className="heading">
        <h3 id={titleId}>{name}</h3>
        <span className={`status ${connection?.status ?? ''}`} role="status">
          {connection ? STATUS_LABELS[connection.status] : 'Unknown'}
        </span>
      </div>
      {connection?.status === 'disconnected' && (
        <p>Native sign-in required. Sign in with the installed official {name} client, then choose Check connection. The Desk does not sign you in.</p>
      )}
      {connection?.status === 'limited' && (
        <p>Limit reset: {formatReset(connection.quota?.resetsAt)}. The Desk will not retry automatically.</p>
      )}
      {connection?.lastCheck === 'passed' && <p className="success" role="status">✓ Last subscription check passed.</p>}
      {lastError && <p className="failure">Last error code: {/^[A-Za-z][A-Za-z0-9_]{0,48}$/.test(lastError) ? lastError : 'RUNTIME_ERROR'}</p>}

      <dl>
        <div><dt>Plan</dt><dd>{connection?.plan ?? 'Unknown'}</dd></div>
        <div><dt>Quota used</dt><dd>{used === null || used === undefined ? 'Unknown' : `${used}%`}</dd></div>
        <div><dt>Quota resets</dt><dd>{formatReset(connection?.quota?.resetsAt)}</dd></div>
      </dl>
      <h4>Measured tokens</h4>
      <dl>
        <div><dt>Input</dt><dd>{formatCount(connection?.usage.input)}</dd></div>
        <div><dt>Cached input (included in input)</dt><dd>{formatCount(connection?.usage.cachedInput)}</dd></div>
        <div><dt>Cache write</dt><dd>{formatCount(connection?.usage.cacheWrite)}</dd></div>
        <div><dt>Output</dt><dd>{formatCount(connection?.usage.output)}</dd></div>
      </dl>

      <div className="controls" role="group" aria-label={`${name} connection controls`}>
        <button aria-label={`Check connection: ${name}`} disabled={disabled} onClick={() => onAction('refresh', provider)}>Check connection</button>
        <button aria-label={`Run subscription check: ${name}`} aria-describedby={hintId} disabled={disabled} onClick={() => onAction('check', provider)}>Run subscription check</button>
        <button className="cancel" aria-label={`Disconnect: ${name}`} disabled={disabled} onClick={() => onAction('disconnect', provider)}>Disconnect</button>
      </div>
      <p id={hintId} className="muted hint">Running a subscription check consumes some of your {name} subscription allowance.</p>
    </article>
  );
}

function Connections({ locked }: { locked: boolean }) {
  const [runtimes, setRuntimes] = useState<RuntimeSnapshot | null>(null);
  const [pending, setPending] = useState(false);
  const [actionError, setActionError] = useState('');
  const [loadError, setLoadError] = useState('');
  // Bumped when an action finishes, so that older poll replies are dropped.
  const epoch = useRef(0);
  const inFlight = useRef(false);

  const load = useCallback(async () => {
    const started = epoch.current;
    try {
      const next = await window.desk.runtimes();
      if (started !== epoch.current) return;
      setRuntimes(next);
      setLoadError('');
    } catch (cause) {
      if (started === epoch.current) setLoadError(errorCode(cause));
    }
  }, []);

  useEffect(() => {
    void load();
    const onFocus = () => void load();
    window.addEventListener('focus', onFocus);
    return () => window.removeEventListener('focus', onFocus);
  }, [load]);

  const busy = pending || runtimes?.busy === true;

  useEffect(() => {
    if (!busy) return;
    const timer = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(timer);
  }, [busy, load]);

  async function act(action: RuntimeAction, provider: Provider) {
    if (inFlight.current) return;
    inFlight.current = true;
    setPending(true);
    setActionError('');
    try {
      const next = await window.desk.runtime(action, provider);
      epoch.current += 1;
      setRuntimes(next);
      setLoadError('');
    } catch (cause) {
      epoch.current += 1;
      setActionError(errorCode(cause));
      await load();
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  return (
    <section className="card" aria-labelledby="connections-title" aria-busy={busy}>
      <h2 id="connections-title">AI connections</h2>
      <p className="muted">Uses your existing subscriptions through the installed official clients. These connections do not drive the demo workflow below.</p>
      <p className="muted" role="status">{busy ? 'A connection operation is in progress…' : ''}</p>
      {actionError && <p className="failure" role="alert">The connection request could not be completed. Error code: {actionError}</p>}
      {loadError && (
        <p className="failure" role="alert">
          {runtimes ? 'Connection details may be out of date; showing the last known state.' : 'Connection details are unavailable.'} Error code: {loadError}
        </p>
      )}
      <div className="connections">
        {PROVIDERS.map(({ id, name }) => (
          <ConnectionCard
            key={id}
            provider={id}
            name={name}
            connection={runtimes?.connections.find((item) => item.provider === id)}
            disabled={locked || busy || runtimes === null}
            onAction={(action, provider) => void act(action, provider)}
          />
        ))}
      </div>
    </section>
  );
}

const GMAIL_STATUS: Record<GmailSnapshot['status'], string> = {
  not_configured: 'Not configured', disconnected: 'Not connected', connecting: 'Waiting for Google…', saved: 'Saved (checks on next read)',
  connected: 'Connected · read only', reconnect: 'Reconnect needed', incompatible: 'Incompatible',
};
const GMAIL_NOTES: Record<string, string> = {
  GMAIL_NOT_CONFIGURED: 'This installation has no Google OAuth client configured, so Gmail stays off. Everything else works without it.',
  GMAIL_CONSENT_DENIED: 'Access was not granted in Google. Nothing was saved.',
  GMAIL_CONSENT_EXPIRED: 'The sign-in request expired before Google returned. Nothing was saved.',
  GMAIL_SCOPE_DENIED: 'Google did not grant Gmail read access. Nothing was saved.',
  GMAIL_RECONNECT_REQUIRED: 'Google no longer accepts the saved access (revoked or expired). Connect again to resume reading.',
  GMAIL_TOOLS_INCOMPATIBLE: 'The Gmail service no longer offers the read tools The Desk expects, so reading is disabled.',
  GMAIL_VAULT_UNAVAILABLE: 'No OS secret store is available to keep the Gmail credential safely.',
  GMAIL_THROTTLED: 'Gmail asked us to slow down. Try again later; nothing is retried in the background.',
  GMAIL_REVOKE_FAILED: 'Disconnected here, but Google could not confirm the revocation. You can remove access in your Google Account.',
};
const CATEGORY_LABELS: Record<InboxItem['category'], string> = {
  offer: 'Offer', assessment: 'Assessment', interview: 'Interview', recruiter_reply: 'Recruiter reply', rejection: 'Rejection', confirmation: 'Receipt', other: 'Other',
};

function Gmail({ locked }: { locked: boolean }) {
  const [state, setState] = useState<GmailSnapshot | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const load = useCallback(async () => {
    try { setState(await window.desk.gmail()); } catch (cause) { setError(errorCode(cause)); }
  }, []);
  useEffect(() => {
    void load();
    const onFocus = () => void load();
    window.addEventListener('focus', onFocus);
    return () => window.removeEventListener('focus', onFocus);
  }, [load]);
  async function act(action: GmailAction) {
    if (busy && action !== 'cancel') return;
    if (action !== 'cancel') setBusy(true);
    setError('');
    try { setState(await window.desk.gmailAction(action)); } catch (cause) { setError(errorCode(cause)); await load(); } finally { if (action !== 'cancel') setBusy(false); }
  }
  const status = state?.status ?? 'disconnected';
  const usable = state !== null && !locked && status !== 'not_configured';
  const code = error || state?.lastError || '';
  return (
    <section className="card gmail" aria-labelledby="gmail-title" aria-busy={busy}>
      <div className="heading">
        <h2 id="gmail-title">Gmail · read only</h2>
        <span className={`status ${status === 'connected' ? 'connected' : status === 'reconnect' || status === 'incompatible' ? 'error' : ''}`} role="status">{state ? GMAIL_STATUS[status] : 'Loading…'}</span>
      </div>
      <p className="muted">Optional. The Desk asks Google for read access only and has no send, draft, label or delete tool. Mail is triaged on this computer. Nothing in an email can make The Desk act: requests, links and codes are reported to you, never followed.</p>
      {code && <p className="failure" role="alert">{GMAIL_NOTES[code] ?? 'The Gmail request could not be completed.'} Error code: {code}</p>}
      {state && state.scopes.length > 0 && <p className="muted">Granted: {state.scopes.join(', ')}. Tools used: {state.tools.join(', ') || 'none'}. {state.disabledTools > 0 ? `${state.disabledTools} other tools offered by the server are disabled.` : ''}</p>}
      <div className="controls" role="group" aria-label="Gmail controls">
        {status === 'connecting' ? (
          <button onClick={() => void act('cancel')}>Cancel sign-in</button>
        ) : (
          <button className="primary" disabled={!usable || busy || ['connected', 'saved'].includes(status)} onClick={() => void act('connect')}>{status === 'reconnect' ? 'Reconnect Gmail' : 'Connect Gmail'}</button>
        )}
        <button disabled={!usable || busy || !['connected', 'saved'].includes(status)} onClick={() => void act('read')}>Read recent job mail</button>
        <button className="cancel" disabled={state === null || busy || !['connected', 'saved', 'reconnect', 'incompatible'].includes(status)} onClick={() => void act('disconnect')}>Disconnect</button>
        <button className="cancel" disabled={state === null || busy || !['connected', 'saved', 'incompatible'].includes(status)} onClick={() => void act('revoke')}>Disconnect and revoke access</button>
      </div>
      {status === 'connecting' && <p className="muted" role="status">Finish in the browser window that opened. The Desk is waiting for Google; nothing is saved until you allow read access.</p>}
      {state?.items && (
        state.items.length === 0 ? <p className="muted">No job-related mail in the last 14 days.</p> : (
          <ul className="inbox" aria-label="Recent job mail">
            {state.items.map((item) => (
              <li key={item.id} className={item.suspicious ? 'suspicious' : ''}>
                <strong>{CATEGORY_LABELS[item.category]}</strong> · {item.subject || '(no subject)'}
                <span className="muted"> — {item.from}{item.received ? ` · ${shownDate(item.received)}` : ''}</span>
                <div>Deadline: {item.deadline ?? 'none stated'}{item.flags.includes('assessment_link') ? ' · Assessment link: open it yourself; The Desk never opens it' : ''}</div>
                {item.suspicious && <div className="failure" role="note">Possible scam or manipulation: it asks for {item.flags.filter((f) => f !== 'link' && f !== 'assessment_link').map((f) => f.replaceAll('_', ' ')).join(', ')}. Reported only; nothing was done.</div>}
              </li>
            ))}
          </ul>
        )
      )}
    </section>
  );
}

/** Plain-language notes for the controller's codes. The code itself is always shown too. */
const PRACTICE_NOTES: Record<string, string> = {
  SITE_UPLOAD_NOT_COMPLETED: 'The practice portal says the CV upload did not complete. Review the new request to attach it again.',
  SITE_VALIDATION_ERROR: 'The practice portal reported a problem with the form.',
  HUMAN_CHECK_REQUIRED: 'The portal asks a person to confirm this application. Take control to complete it yourself; the agent never does.',
  POLICY_BLOCK: 'The guardrail policy blocks this write. Nothing was sent, whatever was approved.',
  APPROVAL_REQUIRED: 'The policy no longer finds a matching approval. Nothing was sent.',
  STALE_PAYLOAD: 'The request changed after you saw it (for example the CV file). Nothing was recorded or sent.',
  FINAL_MISMATCH: 'The portal no longer shows what you approved. Submit was not clicked and the reservation was released.',
  SUBMIT_UNCONFIRMED: 'The submit outcome is unknown. It will not be retried. Check the portal record to settle it.',
  PRACTICE_UNRESOLVED: 'An earlier practice submit has an unknown outcome. It will not be retried. Check the portal record to settle it before starting again.',
  NOT_SUBMITTED: 'The portal record shows no submission. Nothing was recorded in the tracker.',
  PRACTICE_PDF_UNAVAILABLE: 'The CV could not be built as a PDF. Install the Python requirements in tools/requirements.txt.',
  PRACTICE_BROWSER_UNAVAILABLE: 'The practice browser is not installed. Install the P0 Playwright Chromium.',
};

function Practice({ locked }: { locked: boolean }) {
  const [state, setState] = useState<PracticeSnapshot | null>(null);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState('');
  const [loadError, setLoadError] = useState('');
  // Bumped around each action, so that older state replies are dropped.
  const epoch = useRef(0);
  const inFlight = useRef(false);

  // Read only: loading the state never starts the browser.
  const load = useCallback(async () => {
    const started = epoch.current;
    try {
      const next = await window.desk.practiceState();
      if (started !== epoch.current) return;
      setState(next);
      setLoadError('');
    } catch (cause) {
      if (started === epoch.current) setLoadError(errorCode(cause));
    }
  }, []);

  useEffect(() => {
    void load();
    const onFocus = () => void load();
    window.addEventListener('focus', onFocus);
    return () => window.removeEventListener('focus', onFocus);
  }, [load]);

  async function act(action: PracticeAction, fingerprint?: string) {
    if (inFlight.current || !state) return;
    inFlight.current = true;
    epoch.current += 1;
    setBusy(true);
    setActionError('');
    try {
      const next = await window.desk.practice(action, state.revision, fingerprint);
      epoch.current += 1;
      setState(next);
      setLoadError('');
    } catch (cause) {
      epoch.current += 1;
      setActionError(errorCode(cause));
      // The view may be stale, so fetch the host's current state. Nothing is retried.
      await load();
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  /** The second click of a double-click must not trigger whatever appeared under the pointer. */
  function onClick(action: PracticeAction, fingerprint?: string) {
    return (event: { detail: number }) => {
      if (event.detail <= 1) void act(action, fingerprint);
    };
  }

  const pending = state?.pending ?? null;
  const closed = state !== null && (/^(idle|closed)$/i.test(state.phase)
    || (state.frame === null && pending === null && state.receipt === null && state.error === null && state.owner === 'agent'));
  const ready = state !== null && !locked && !busy;
  const open = ready && !closed;
  const human = state?.owner === 'human';
  const complete = state !== null && state.receipt !== null;
  const final = state !== null && pending !== null && /final|submi/i.test(state.phase);
  const frame = state?.frame?.startsWith('data:image/') ? state.frame : null;
  // Continue means: the agent's next allowed step, the person's own security check, or settling an unknown submit.
  const phase = state?.phase ?? '';
  // A run that ended or stopped has nothing left to pause: only Close remains (the controller refuses it too).
  const ended = complete || ['submitting', 'reconciliation', 'complete', 'reconciled', 'stopped', 'blocked', 'error'].includes(phase);
  const canAdvance = human ? phase === 'human-check' : ['ready', 'reconciliation'].includes(phase);
  const advanceLabel = human ? 'Complete security check (you)' : phase === 'reconciliation' ? 'Check the portal record' : 'Continue practice';

  return (
    <section className="card practice" aria-labelledby="practice-title" aria-busy={busy}>
      <div className="heading">
        <h2 id="practice-title">Practice application</h2>
        <span className="status">Local practice portal · fictional data</span>
      </div>
      <p className="muted">A rehearsal against a practice portal on this computer, using made-up applicant details. Nothing is sent to a real employer.</p>
      <p className="muted" role="status">{busy ? 'A practice action is in progress…' : ''}</p>
      {actionError && <p className="failure" role="alert">The practice action could not be completed. Check the current state before trying again. Error code: {actionError}</p>}
      {loadError && (
        <p className="failure" role="alert">
          {state ? 'Practice details may be out of date; showing the last known state.' : 'Practice state is unavailable.'} Error code: {loadError}
        </p>
      )}
      {state?.error && (
        <p className="failure" role="alert">
          {PRACTICE_NOTES[state.error] ?? 'The practice stopped.'} Practice session error: {state.error}
        </p>
      )}

      {state === null ? (
        <p>{loadError ? <button onClick={() => void load()}>Retry</button> : 'Loading…'}</p>
      ) : (
        <dl role="status">
          <div><dt>Phase</dt><dd>{state.phase}</dd></div>
          <div><dt>Owner</dt><dd>{human ? 'You (execution paused)' : 'Agent'}</dd></div>
          <div><dt>Revision</dt><dd>{state.revision}</dd></div>
        </dl>
      )}

      {human && (
        <p className="alert">
          You have control and execution is paused. This is a supervised fixture handoff, not automated one-time-code entry. The screenshot below is display only. Handing back cancels any earlier consent and creates a fresh review.
        </p>
      )}

      {frame && (
        <figure className="frame">
          <img src={frame} alt="Screenshot of the local practice portal" />
          <figcaption className="muted">Screenshot only; clicking or typing on it does nothing.</figcaption>
        </figure>
      )}

      {pending && (
        // Keyed so that focus on an approve button never carries over to a different payload.
        <div key={pending.fingerprint} className="alert approval" role="group" aria-labelledby="approval-title">
          <h3 id="approval-title">{final ? 'Approve final submission' : 'Your approval is needed'}</h3>
          <p>{pending.summary}</p>
          <h4>Exact payload</h4>
          <pre tabIndex={0}>{JSON.stringify(pending.payload, null, 2)}</pre>
          <h4>Fingerprint</h4>
          <code>{pending.fingerprint}</code>
          <div className="controls">
            <button className="primary" disabled={!open || human} onClick={onClick('approve', pending.fingerprint)}>
              {final ? 'Approve final submission' : 'Approve application'}
            </button>
            <button disabled={!open || human} onClick={onClick('skip')}>Skip application</button>
          </div>
        </div>
      )}

      {state?.receipt && (
        <div className="receipt" role="status">
          <h3>Practice receipt</h3>
          <p>{state.receipt}</p>
        </div>
      )}

      <div className="controls" role="group" aria-label="Practice controls">
        <button className="primary" disabled={!ready || !closed} onClick={onClick('start')}>Start practice</button>
        <button disabled={!open || pending !== null || complete || !canAdvance} onClick={onClick('advance')}>{advanceLabel}</button>
        <button disabled={!open || human || ended} onClick={onClick('take')}>Take control</button>
        <button disabled={!open || !human} onClick={onClick('handback')}>Hand back</button>
        <button className="cancel" disabled={!open} onClick={onClick('close')}>Close practice</button>
      </div>
    </section>
  );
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
        <p className="badge">Demo workflow · fake runtime</p>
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

        <Connections locked={snapshot?.locked ?? false} />

        <Gmail locked={snapshot?.locked ?? false} />

        <Practice locked={snapshot?.locked ?? false} />

        <section className="card" aria-labelledby="run-title">
          <h2 id="run-title">Current run (demo)</h2>
          <p className="muted">Simulated by a local fake runtime. It takes no external actions; live workflow automation is not available yet.</p>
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
