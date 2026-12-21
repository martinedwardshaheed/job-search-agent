import { StrictMode, useCallback, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import type { ApiAction, ApiSnapshot, CalendarAction, CalendarSnapshot, CommandType, DeskAPI, PhoneAction, PhoneSnapshot, DraftLogEntry, DraftsAction, DraftsSnapshot, DriveAction, DriveSnapshot, GmailAction, GmailSnapshot, InboxItem, JournalEvent, PracticeAction, PracticeHistory, PracticeRecord, CalendarEvent, PracticeSnapshot, Provider, RuntimeAction, RuntimeConnection, RuntimeSnapshot, Snapshot, StoreBackup, StoreSnapshot } from './contracts';
import { decisionHistory, deriveToday, unsettled, type Screen, type TodayItem, eventDetail, eventSubject } from './today';
import { formatDay, formatTime, formatWhen } from './when';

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
        <h4 id={titleId}>{name}</h4>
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
      <h5>Measured tokens</h5>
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

const PHONE_NOTES: Record<string, string> = {
  PHONE_NO_NETWORK: 'This computer has no private network address (home or office Wi-Fi), so the phone view cannot start.',
  PHONE_LISTEN_FAILED: 'The phone view could not listen on this network. A firewall may be blocking it.',
  PHONE_VAULT_UNAVAILABLE: 'No OS secret store is available to keep the phone view’s keys safely.',
  PHONE_OFF: 'Turn the phone view on first.',
};

const API_NOTES: Record<string, string> = {
  API_KEY_FORMAT: 'That does not look like an Anthropic API key (it starts with sk-ant-).',
  API_KEY_INVALID: 'Anthropic did not accept this key.',
  API_FORBIDDEN: 'This key is not allowed to do that.',
  API_RATE_LIMITED: 'Anthropic asked us to slow down. Nothing is retried automatically.',
  API_REJECTED: 'Anthropic rejected the request, for example because the account has no credit.',
  API_UNAVAILABLE: 'Anthropic could not be reached.',
  API_CAP_REQUIRED: 'Set a monthly cap before any paid call.',
  API_CAP_REACHED: 'This call could take the month past your cap, so it was not made.',
  API_MODEL_UNPRICED: 'The Desk has no price for that model, so it will not call it.',
  API_REFUSED: 'The model declined the request. Its usage was still metered.',
  API_VAULT_UNAVAILABLE: 'No OS secret store is available to keep the key safely.',
};
const usd = (n: number) => `$${n < 0.01 && n > 0 ? n.toFixed(6) : n.toFixed(2)}`;

function ApiKey({ locked }: { locked: boolean }) {
  const [state, setState] = useState<ApiSnapshot | null>(null);
  const [key, setKey] = useState('');
  const [cap, setCap] = useState('');
  const [model, setModel] = useState('claude-opus-5-5');
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const load = useCallback(async () => { try { setState(await window.desk.api()); } catch (cause) { setError(errorCode(cause)); } }, []);
  useEffect(() => { void load(); }, [load]);
  async function act(action: ApiAction, arg?: string | number) {
    if (busy) return;
    setBusy(true); setError(''); setConfirm(false);
    try { setState(await window.desk.apiAction(action, arg)); if (action === 'save') setKey(''); } catch (cause) { setError(errorCode(cause)); await load(); } finally { setBusy(false); }
  }
  const code = error || state?.lastError || '';
  const has = !!state && state.status !== 'none';
  const row = state?.prices.models.find((m) => m.id === model);
  return (
    <section className="card api" aria-labelledby="api-title" aria-busy={busy}>
      <div className="heading">
        <h3 id="api-title">Anthropic API · pay per use</h3>
        <span className="status" role="status">{!state ? 'Loading…' : state.status === 'none' ? 'No key' : state.status === 'checked' ? `Key ${state.keyHint} · checked` : `Key ${state.keyHint} · saved`}</span>
      </div>
      <p className="muted">Optional. The Desk normally uses your Claude or ChatGPT subscription. An API key is billed per token by Anthropic. The key is kept in this computer’s secret store and never shown again. Only the diagnostic below costs money, and only when you press it.</p>
      {code && <p className="failure" role="alert">{API_NOTES[code] ?? 'The API request could not be completed.'} Error code: {code}</p>}
      {!has ? (
        <form className="compose" aria-label="Save an API key" onSubmit={(e) => { e.preventDefault(); void act('save', key); }}>
          <label>API key <input type="password" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="off" spellCheck={false} /></label>
          <button className="primary" type="submit" disabled={busy || locked || !key}>Save key</button>
        </form>
      ) : (
        <div className="controls" role="group" aria-label="API key controls">
          <button disabled={busy || locked} onClick={() => void act('check')}>Check key (free)</button>
          <button className="cancel" disabled={busy} onClick={() => void act('forget')}>Forget key</button>
        </div>
      )}
      {state && (
        <>
          <dl className="meter">
            <dt>This month (estimate)</dt><dd>{usd(state.spentThisMonth)}{state.unpricedThisMonth ? ` + ${state.unpricedThisMonth} unpriced` : ''}</dd>
            <dt>Monthly cap</dt><dd>{state.cap === null ? 'Not set: no paid calls' : usd(state.cap)}</dd>
          </dl>
          <form className="inline" aria-label="Monthly cap" onSubmit={(e) => { e.preventDefault(); void act('cap', Number(cap)); }}>
            <label>Cap in USD <input inputMode="decimal" value={cap} onChange={(e) => setCap(e.target.value)} placeholder="5.00" /></label>
            <button type="submit" disabled={busy || locked || cap.trim() === '' || Number.isNaN(Number(cap))}>Set cap</button>
          </form>
        </>
      )}
      {has && state && (
        <div className="approval" role="region" aria-label="Paid diagnostic">
          <label>Model <select value={model} onChange={(e) => { setModel(e.target.value); setConfirm(false); }}>
            {state.prices.models.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
          </select></label>
          {row && <p className="muted">Prices per million tokens: input ${row.input}, output ${row.output}, cache write ${row.write5m} (5 min) / ${row.write1h} (1 h), cache read ${row.cacheRead}. From the Claude pricing page ({state.prices.source}), copied {state.prices.retrieved}. Estimates only; your Anthropic bill is authoritative.</p>}
          {confirm ? (
            <div className="controls">
              <button className="primary" disabled={busy || locked} onClick={() => void act('diagnostic', model)}>Yes, make one paid call</button>
              <button disabled={busy} onClick={() => setConfirm(false)}>Cancel</button>
            </div>
          ) : <button disabled={busy || locked || state.cap === null} onClick={() => setConfirm(true)}>Run paid diagnostic…</button>}
          {confirm && <p className="alert" role="status">This sends one short request (at most 1,024 output tokens) and is billed to your Anthropic account.</p>}
        </div>
      )}
      {state && state.recent.length > 0 && (
        <>
          <h4>Metered calls</h4>
          <table className="usage" aria-label="Metered calls">
            <thead><tr><th>When</th><th>Model</th><th>Input</th><th>Cache write</th><th>Cache read</th><th>Output</th><th>Estimate</th></tr></thead>
            <tbody>{state.recent.map((r) => (
              <tr key={r.stamp + r.model}><td>{formatWhen(r.stamp)}</td><td>{r.model}</td><td>{r.input}</td><td>{r.write5m + r.write1h}</td><td>{r.cacheRead}</td><td>{r.output}</td><td>{r.usd === null ? 'no price' : usd(r.usd)}</td></tr>
            ))}</tbody>
          </table>
        </>
      )}
    </section>
  );
}

function PhoneView({ locked }: { locked: boolean }) {
  const [state, setState] = useState<PhoneSnapshot | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const load = useCallback(async () => { try { setState(await window.desk.phone()); } catch (cause) { setError(errorCode(cause)); } }, []);
  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 5000);        // devices pairing and codes expiring
    return () => window.clearInterval(timer);
  }, [load]);
  async function act(action: PhoneAction, arg?: string) {
    if (busy) return;
    setBusy(true); setError('');
    try { setState(await window.desk.phoneAction(action, arg)); } catch (cause) { setError(errorCode(cause)); await load(); } finally { setBusy(false); }
  }
  const on = state?.status === 'on';
  const code = error || state?.lastError || '';
  return (
    <section className="card phone" aria-labelledby="phone-title" aria-busy={busy}>
      <div className="heading">
        <h3 id="phone-title">Phone view · read only</h3>
        <span className={`status ${on ? 'connected' : ''}`} role="status">{state ? (on ? 'On · this network only' : 'Off') : 'Loading…'}</span>
      </div>
      <p className="muted">Optional. Shows Today’s list on your own phone while it is on the same Wi-Fi. The phone cannot approve, start, stop or send anything, and no account credentials go to it. When The Desk is locked, the phone shows only that it is locked.</p>
      {code && <p className="failure" role="alert">{PHONE_NOTES[code] ?? 'The phone view request could not be completed.'} Error code: {code}</p>}
      <div className="controls" role="group" aria-label="Phone view controls">
        {on ? <button className="cancel" disabled={busy} onClick={() => void act('stop')}>Turn off</button>
          : <button className="primary" disabled={busy || locked || state === null} onClick={() => void act('start')}>Turn on phone view</button>}
        <button disabled={busy || locked || !on} onClick={() => void act('code')}>Pair a phone</button>
        <button className="cancel" disabled={busy || state === null} onClick={() => void act('reset')}>Forget all phones</button>
      </div>
      {on && state?.url && (
        <div className="approval" role="region" aria-label="How to open it on the phone">
          <dl>
            <dt>Address</dt><dd><code>{state.url}</code></dd>
            <dt>Certificate</dt><dd><code className="fingerprint">{state.fingerprint}</code></dd>
            {state.code && <><dt>Pairing code</dt><dd><strong className="pair-code">{state.code.value}</strong> · valid until {formatTime(state.code.expires)} · one use</dd></>}
          </dl>
          <p className="muted">The phone’s browser will warn that the certificate is not trusted, because it was made by this computer. Continue only if the certificate’s SHA-256 fingerprint in the phone’s browser matches the one above.</p>
        </div>
      )}
      {state && state.devices.length > 0 && (
        <>
          <h4>Paired phones</h4>
          <ul className="backups" aria-label="Paired phones">
            {state.devices.map((d) => (
              <li key={d.id}><span>{d.name} · last seen {formatWhen(d.lastSeen)} · expires {formatDay(d.expires)}</span>
                <button className="cancel" disabled={busy} onClick={() => void act('revoke', d.id)}>Remove</button></li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function Connections({ locked, onState }: { locked: boolean; onState?: (next: RuntimeSnapshot) => void }) {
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
  useEffect(() => { if (runtimes) onState?.(runtimes); }, [runtimes, onState]);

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
      <h3 id="connections-title">AI connections</h3>
      <p className="muted">Uses your existing subscriptions through the installed official clients. These connections do not drive the practice or the demo run yet.</p>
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

function Gmail({ locked, onState }: { locked: boolean; onState?: (next: GmailSnapshot) => void }) {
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
  useEffect(() => { if (state) onState?.(state); }, [state, onState]);
  const status = state?.status ?? 'disconnected';
  const usable = state !== null && !locked && status !== 'not_configured';
  const code = error || state?.lastError || '';
  return (
    <section className="card gmail" aria-labelledby="gmail-title" aria-busy={busy}>
      <div className="heading">
        <h3 id="gmail-title">Gmail · read only</h3>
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

const PHASE_LABELS: Record<string, string> = {
  idle: 'Not started', preparing: 'Preparing documents', 'awaiting-approval': 'Waiting for your approval',
  'final-review': 'Final review: waiting for your approval', ready: 'Ready for the next step', executing: 'Filling the form',
  reading: 'Reading the page', checkpoint: 'Security check: needs you', 'handing-over': 'Handing control to you',
  'human-check': 'Your security check', 'human-control': 'You have control', blocked: 'Blocked by policy', stopped: 'Stopped',
  skipped: 'Skipped', submitting: 'Submitting', reconciliation: 'Outcome unknown: reconcile', reconciled: 'Reconciled',
  complete: 'Submitted, receipt recorded', closed: 'Closed', error: 'Error',
};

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

const CALENDAR_STATUS: Record<CalendarSnapshot['status'], string> = {
  not_configured: 'Not configured', disconnected: 'Not connected', connecting: 'Waiting for Google…', saved: 'Saved (checks on next read)',
  connected: 'Connected · read only', reconnect: 'Reconnect needed',
};
const CALENDAR_NOTES: Record<string, string> = {
  CALENDAR_NOT_CONFIGURED: 'This installation has no Google OAuth client configured, so Calendar stays off.',
  CALENDAR_CONSENT_DENIED: 'Access was not granted in Google. Nothing was saved.',
  CALENDAR_CONSENT_EXPIRED: 'The sign-in request expired before Google returned. Nothing was saved.',
  CALENDAR_SCOPE_DENIED: 'Google did not grant read access to calendar events. Nothing was saved.',
  CALENDAR_RECONNECT_REQUIRED: 'Google no longer accepts the saved access. Connect again to resume.',
  CALENDAR_VAULT_UNAVAILABLE: 'No OS secret store is available to keep the Calendar credential safely.',
  CALENDAR_THROTTLED: 'Google asked us to slow down. Try again later; nothing is retried in the background.',
  CALENDAR_REVOKE_FAILED: 'Disconnected here, but Google could not confirm the revocation. You can remove access in your Google Account.',
};
const EVENT_KINDS: Record<CalendarEvent['kind'], string> = { interview: 'Interview', assessment: 'Assessment', recruiter_call: 'Recruiter call' };

const DRAFTS_STATUS: Record<DraftsSnapshot['status'], string> = {
  not_configured: 'Not configured', disconnected: 'Not connected', connecting: 'Waiting for Google…', saved: 'Saved (checks on next use)',
  connected: 'Connected · drafts only', reconnect: 'Reconnect needed',
};
const DRAFTS_NOTES: Record<string, string> = {
  DRAFTS_NOT_CONFIGURED: 'This installation has no Google OAuth client configured, so Gmail drafts stay off.',
  DRAFTS_CONSENT_DENIED: 'Access was not granted in Google. Nothing was saved.',
  DRAFTS_SCOPE_DENIED: 'Google did not grant permission to create drafts. Nothing was saved.',
  DRAFTS_RECONNECT_REQUIRED: 'Google no longer accepts the saved access. Connect again; the draft was not created.',
  DRAFT_RECIPIENTS_INVALID: 'Enter 1 to 10 different email addresses, separated by commas.',
  DRAFT_SUBJECT_INVALID: 'Enter a subject on one line, up to 200 characters.',
  DRAFT_BODY_INVALID: 'Enter the message, up to 20,000 characters.',
  STALE_DECISION: 'That review is no longer current (changed, expired or already used). Review the message again.',
  DRAFTS_UNVERIFIED: 'A draft was created, but Gmail’s copy did not show the same recipients and subject. Check it in Gmail before sending.',
  DRAFTS_VAULT_UNAVAILABLE: 'No OS secret store is available to keep the drafts credential safely.',
};

function Drafts({ locked, onState }: { locked: boolean; onState?: (next: DraftsSnapshot) => void }) {
  const [state, setState] = useState<DraftsSnapshot | null>(null);
  const [log, setLog] = useState<DraftLogEntry[]>([]);
  const [to, setTo] = useState('');
  const [subject, setSubject] = useState('');
  const [body, setBody] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const load = useCallback(async () => {
    try { setState(await window.desk.drafts()); setLog(await window.desk.draftLog()); } catch (cause) { setError(errorCode(cause)); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { if (state) onState?.(state); }, [state, onState]);
  async function act(action: DraftsAction, arg?: Parameters<DeskAPI['draftsAction']>[1]) {
    if (busy && action !== 'cancel') return;
    if (action !== 'cancel') setBusy(true);
    setError('');
    try {
      const next = await window.desk.draftsAction(action, arg);
      setState(next);
      if (action === 'approve') { setLog(await window.desk.draftLog()); setTo(''); setSubject(''); setBody(''); }
    } catch (cause) { setError(errorCode(cause)); await load(); } finally { if (action !== 'cancel') setBusy(false); }
  }
  const status = state?.status ?? 'disconnected';
  const linked = ['connected', 'saved'].includes(status);
  const usable = state !== null && !locked && status !== 'not_configured';
  const code = error || state?.lastError || '';
  const pending = state?.pending ?? null;
  const recipients = to.split(',').map((a) => a.trim()).filter(Boolean);
  return (
    <section className="card drafts" aria-labelledby="drafts-title" aria-busy={busy}>
      <div className="heading">
        <h3 id="drafts-title">Gmail drafts · you send</h3>
        <span className={`status ${status === 'connected' ? 'connected' : status === 'reconnect' ? 'error' : ''}`} role="status">{state ? DRAFTS_STATUS[status] : 'Loading…'}</span>
      </div>
      <p className="muted">Optional. After you approve the exact message, The Desk puts it in your Gmail drafts. It never sends: you read, edit and send it from Gmail. Google’s permission for drafts also covers sending, but The Desk has no way to send.</p>
      {code && <p className="failure" role="alert">{DRAFTS_NOTES[code] ?? 'The drafts request could not be completed.'} Error code: {code}</p>}
      {state?.created?.verified && <p className="success" role="status">Draft created in Gmail and checked. Open Gmail to read and send it.</p>}
      <div className="controls" role="group" aria-label="Gmail drafts controls">
        {status === 'connecting' ? <button onClick={() => void act('cancel')}>Cancel sign-in</button> : (
          <button className="primary" disabled={!usable || busy || linked} onClick={() => void act('connect')}>{status === 'reconnect' ? 'Reconnect drafts' : 'Connect Gmail drafts'}</button>
        )}
        <button className="cancel" disabled={state === null || busy || !['connected', 'saved', 'reconnect'].includes(status)} onClick={() => void act('disconnect')}>Disconnect</button>
        <button className="cancel" disabled={state === null || busy || !linked} onClick={() => void act('revoke')}>Disconnect and revoke access</button>
      </div>
      {linked && !pending && (
        <form className="compose" aria-label="Write a draft" onSubmit={(e) => { e.preventDefault(); void act('review', { to: recipients, subject, body }); }}>
          <label>To <input value={to} onChange={(e) => setTo(e.target.value)} placeholder="name@example.com" autoComplete="off" /></label>
          <label>Subject <input value={subject} maxLength={200} onChange={(e) => setSubject(e.target.value)} /></label>
          <label>Message <textarea value={body} rows={8} maxLength={20000} onChange={(e) => setBody(e.target.value)} /></label>
          <button className="primary" type="submit" disabled={busy || locked}>Review the exact message</button>
        </form>
      )}
      {pending && (
        <div className="approval" role="region" aria-label="Draft awaiting approval">
          <h4>Approve this exact draft?</h4>
          <dl>
            <dt>To</dt><dd>{pending.to.join(', ')}</dd>
            <dt>Subject</dt><dd>{pending.subject}</dd>
            <dt>Fingerprint</dt><dd><code>{pending.fingerprint.slice(0, 16)}</code> · {pending.bytes} bytes · valid until {formatTime(pending.expires)}</dd>
          </dl>
          <pre className="draft-body">{pending.body}</pre>
          <p className="muted">Approving creates one draft in your Gmail. It is not sent.</p>
          <div className="controls">
            <button className="primary" disabled={busy || locked} onClick={() => void act('approve', pending.fingerprint)}>Approve and create Gmail draft</button>
            <button disabled={busy} onClick={() => void act('discard')}>Change or discard</button>
          </div>
        </div>
      )}
      {log.length > 0 && (
        <>
          <h4>Drafts created</h4>
          <ul className="backups" aria-label="Drafts created">
            {log.map((entry) => <li key={entry.stamp + entry.fp}><span>{formatWhen(entry.stamp)} · {entry.recipients} recipient{entry.recipients === 1 ? '' : 's'} · <code>{entry.fp}</code></span><span className="muted">{entry.outcome === 'created' ? 'Checked in Gmail' : 'Not confirmed'}</span></li>)}
          </ul>
        </>
      )}
    </section>
  );
}

function Calendar({ locked, onState }: { locked: boolean; onState?: (next: CalendarSnapshot) => void }) {
  const [state, setState] = useState<CalendarSnapshot | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const load = useCallback(async () => {
    try { setState(await window.desk.calendar()); } catch (cause) { setError(errorCode(cause)); }
  }, []);
  useEffect(() => {
    void load();
    const onFocus = () => void load();
    window.addEventListener('focus', onFocus);
    return () => window.removeEventListener('focus', onFocus);
  }, [load]);
  useEffect(() => { if (state) onState?.(state); }, [state, onState]);
  async function act(action: CalendarAction) {
    if (busy && action !== 'cancel') return;
    if (action !== 'cancel') setBusy(true);
    setError('');
    try { setState(await window.desk.calendarAction(action)); } catch (cause) { setError(errorCode(cause)); await load(); } finally { if (action !== 'cancel') setBusy(false); }
  }
  const status = state?.status ?? 'disconnected';
  const usable = state !== null && !locked && status !== 'not_configured';
  const code = error || state?.lastError || '';
  const linked = ['connected', 'saved'].includes(status);
  return (
    <section className="card calendar" aria-labelledby="calendar-title" aria-busy={busy}>
      <div className="heading">
        <h3 id="calendar-title">Calendar · read only</h3>
        <span className={`status ${status === 'connected' ? 'connected' : status === 'reconnect' ? 'error' : ''}`} role="status">{state ? CALENDAR_STATUS[status] : 'Loading…'}</span>
      </div>
      <p className="muted">Optional. Reads your primary calendar for the next 14 days and keeps only interviews, assessments and recruiter calls, by title, on this computer. Descriptions, guests and meeting links are not read into The Desk. It cannot add, change, accept or decline events.</p>
      {code && <p className="failure" role="alert">{CALENDAR_NOTES[code] ?? 'The Calendar request could not be completed.'} Error code: {code}</p>}
      <div className="controls" role="group" aria-label="Calendar controls">
        {status === 'connecting' ? <button onClick={() => void act('cancel')}>Cancel sign-in</button> : (
          <button className="primary" disabled={!usable || busy || linked} onClick={() => void act('connect')}>{status === 'reconnect' ? 'Reconnect Calendar' : 'Connect Calendar'}</button>
        )}
        <button disabled={!usable || busy || !linked} onClick={() => void act('read')}>Read upcoming events</button>
        <button className="cancel" disabled={state === null || busy || !['connected', 'saved', 'reconnect'].includes(status)} onClick={() => void act('disconnect')}>Disconnect</button>
        <button className="cancel" disabled={state === null || busy || !linked} onClick={() => void act('revoke')}>Disconnect and revoke access</button>
      </div>
      {state?.events && (
        state.events.length === 0 ? <p className="muted">No interviews, assessments or recruiter calls in the next 14 days{state.otherEvents ? ` (${state.otherEvents} other events not shown)` : ''}.</p> : (
          <>
            <ul className="inbox" aria-label="Upcoming job events">
              {state.events.map((event) => (
                <li key={event.id}>
                  <strong>{EVENT_KINDS[event.kind]}</strong>{eventSubject(event) ? ` · ${eventSubject(event)}` : ''}
                  <div className="muted">{eventDetail(event)}</div>
                </li>
              ))}
            </ul>
            {state.otherEvents > 0 && <p className="muted">{state.otherEvents} other {state.otherEvents === 1 ? 'event is' : 'events are'} not shown.</p>}
          </>
        )
      )}
    </section>
  );
}

function Practice({ locked, onState }: { locked: boolean; onState?: (next: PracticeSnapshot) => void }) {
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

  useEffect(() => { if (state) onState?.(state); }, [state, onState]);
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

  const reviewing = pending !== null;
  return (
    <section className="practice" aria-labelledby="practice-title" aria-busy={busy} data-phase={phase}>
      <div className="heading">
        <h3 id="practice-title">Practice application</h3>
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
          <div><dt>Step</dt><dd>{PHASE_LABELS[state.phase] ?? state.phase}</dd></div>
          <div><dt>Owner</dt><dd>{human ? 'You (execution paused)' : 'Agent'}</dd></div>
          <div><dt>Revision</dt><dd>{state.revision}</dd></div>
        </dl>
      )}

      {human && (
        <p className="alert">
          You have control and execution is paused. This is a supervised fixture handoff, not automated one-time-code entry. The screenshot is display only. Handing back cancels any earlier consent and creates a fresh review.
        </p>
      )}

      {/* The decision gets the wider pane during review; the browser during filling. */}
      <div className={`live ${reviewing ? 'reviewing' : 'filling'}`}>
        <div className="pane decision">
          {pending ? (
            // Keyed so that focus on an approve button never carries over to a different payload.
            <div key={pending.fingerprint} className="alert approval" role="group" aria-labelledby="approval-title">
              <h4 id="approval-title">{final ? 'Approve final submission' : 'Your approval is needed'}</h4>
              <p>{pending.summary}</p>
              <h5>Exact payload</h5>
              <pre tabIndex={0} aria-label="Exact payload">{JSON.stringify(pending.payload, null, 2)}</pre>
              <h5>Fingerprint</h5>
              <code>{pending.fingerprint}</code>
              <div className="controls">
                <button className="primary" disabled={!open || human} onClick={onClick('approve', pending.fingerprint)}>
                  {final ? 'Approve final submission' : 'Approve application'}
                </button>
                <button disabled={!open || human} onClick={onClick('skip')}>Skip application</button>
              </div>
            </div>
          ) : (
            !state?.receipt && <p className="muted">{closed ? 'No practice is running. Start one to rehearse a supervised application.' : 'No decision is waiting. Every field write, upload and the final submit stop here for your approval.'}</p>
          )}
          {state?.receipt && (
            <div className="receipt" role="status">
              <h4>Practice receipt</h4>
              <p>{state.receipt}</p>
            </div>
          )}
        </div>
        <div className="pane browser">
          {frame ? (
            <figure className="frame">
              <img src={frame} alt="Screenshot of the local practice portal" />
              <figcaption className="muted">Screenshot only; clicking or typing on it does nothing.</figcaption>
            </figure>
          ) : <p className="muted placeholder">The practice browser view appears here while a practice runs.</p>}
        </div>
      </div>

      {/* Sticky, so Take control (pause) stays reachable while the page scrolls. */}
      <div className="controls sticky" role="group" aria-label="Practice controls">
        <button className="primary" disabled={!ready || !closed} onClick={onClick('start')}>Start practice</button>
        <button disabled={!open || pending !== null || complete || !canAdvance} onClick={onClick('advance')}>{advanceLabel}</button>
        <button disabled={!open || human || ended} onClick={onClick('take')}>Take control</button>
        <button disabled={!open || !human} onClick={onClick('handback')}>Hand back</button>
        <button className="cancel" disabled={!open} onClick={onClick('close')}>Close practice</button>
      </div>
    </section>
  );
}

const SCREENS: { id: Screen; label: string }[] = [
  { id: 'today', label: 'Today' },
  { id: 'decisions', label: 'Decisions' },
  { id: 'live', label: 'Live desk' },
  { id: 'jobs', label: 'Jobs' },
  { id: 'inbox', label: 'Inbox' },
  { id: 'connections', label: 'Connections' },
  { id: 'activity', label: 'Activity' },
];
const SCREEN_IDS = new Set<string>(SCREENS.map((screen) => screen.id));
const KIND_LABELS: Record<TodayItem['kind'], string> = {
  deadline: 'Deadline', event: 'Event', decision: 'Decision', security_check: 'Needs you', recovery: 'Recovery', stopped: 'Stopped', connection: 'Connection', warning: 'Warning',
};
const RUN_STATUS: Record<PracticeRecord['status'], string> = {
  active: 'In progress', closed: 'Closed without submitting', reconciliation: 'Outcome unknown: needs reconciliation', resolved: 'Settled', abandoned: 'Interrupted before submitting',
};
const OUTCOME_LABELS = { approved: 'Approved by you', skipped: 'Skipped by you', refused: 'Stopped by policy or a check', blocked: 'Blocked by policy', proposed: 'Proposed' } as const;

function when(value: string | null | undefined): string {
  if (!value) return 'Unknown';
  const shown = formatWhen(value);
  return shown === 'Unknown' ? value : shown;
}

function screenFromHash(): Screen {
  const id = window.location.hash.replace(/^#/, '');
  return SCREEN_IDS.has(id) ? (id as Screen) : 'today';
}

function Today({ items, go }: { items: TodayItem[]; go: (screen: Screen) => void }) {
  const deadlines = items.filter((item) => item.kind === 'deadline').length;
  return (
    <>
      <p className="lead" role="status">
        {items.length === 0 ? 'Nothing needs you right now.' : `${items.length} open ${items.length === 1 ? 'item' : 'items'}${deadlines ? `, ${deadlines} with a stated deadline` : ''}. Deadlines come first.`}
      </p>
      {items.length > 0 && (
        <ol className="queue" aria-label="Open items">
          {items.map((item) => (
            <li key={item.key} className={`item ${item.kind}`}>
              <span className="kind">{KIND_LABELS[item.kind]}</span>
              <div>
                <strong>{item.title}</strong>
                <p className="muted">{item.detail}</p>
              </div>
              <button onClick={() => go(item.screen)}>Open {SCREENS.find((screen) => screen.id === item.screen)!.label}</button>
            </li>
          ))}
        </ol>
      )}
      <p className="muted hint">Derived from the practice, Gmail (if connected) and the AI connections on this computer. The candidate pipeline is not connected in this build.</p>
    </>
  );
}

function Decisions({ practice, history, go }: { practice: PracticeSnapshot | null; history: PracticeHistory | null; go: (screen: Screen) => void }) {
  const past = decisionHistory(history);
  const pending = practice?.pending ?? null;
  return (
    <>
      <h3>Open</h3>
      {pending ? (
        <article className="card decision-open" aria-labelledby="open-decision">
          <h4 id="open-decision">{/final|submi/i.test(practice!.phase) ? 'Final submission' : 'Practice step'}</h4>
          <p>{pending.summary}</p>
          <p className="muted">Fingerprint {pending.fingerprint.slice(0, 12)}…. Review the exact payload beside the browser before approving.</p>
          <button className="primary" onClick={() => go('live')}>Review in live desk</button>
        </article>
      ) : <p className="muted">No decision is waiting.</p>}
      <h3>History</h3>
      {past.length === 0 ? <p className="muted">No decisions yet.</p> : (
        <ol className="history" aria-label="Decision history">
          {past.map((entry) => (
            <li key={entry.key}>
              <span className={`outcome ${entry.outcome}`}>{OUTCOME_LABELS[entry.outcome]}</span>
              <span>Practice {entry.run} · step {entry.step}</span>
              <time dateTime={entry.at}>{when(entry.at)}</time>
            </li>
          ))}
        </ol>
      )}
    </>
  );
}

function Jobs({ history, error }: { history: PracticeHistory | null; error: string }) {
  if (error) return <p className="failure" role="alert">Application history is unavailable. Error code: {error}</p>;
  if (!history) return <p>Loading…</p>;
  if (history.runs.length === 0) return <p className="muted">No applications yet. Practice runs and their receipts appear here.</p>;
  // Counted from stored outcomes only: a receipt is not a reply, and an unknown outcome is not a failure.
  const submitted = history.runs.filter((run) => run.receipt?.outcome === 'submitted').length;
  const notSubmitted = history.runs.filter((run) => run.receipt?.outcome === 'not_submitted' || (!run.receipt && ['closed', 'abandoned'].includes(run.status))).length;
  const unknown = history.runs.filter((run) => run.status === 'reconciliation').length;
  return (
    <>
    <p className="lead" role="status">
      {history.runs.length} practice {history.runs.length === 1 ? 'run' : 'runs'}: {submitted} submitted with a receipt, {notSubmitted} not submitted{unknown ? `, ${unknown} with an unknown outcome` : ''}. Replies are not tracked in this build.
    </p>
    <ul className="jobs" aria-label="Practice applications">
      {history.runs.map((run) => (
        <li key={run.id}>
          <details open={run.receipt !== null && run === history.runs[0]}>
            <summary>
              <strong>Practice application</strong>
              <span className={`outcome ${run.receipt?.outcome === 'submitted' ? 'approved' : run.status === 'reconciliation' ? 'refused' : 'proposed'}`}>
                {run.receipt ? (run.receipt.outcome === 'submitted' ? `Submitted${run.receipt.reference ? ` · ${run.receipt.reference}` : ''}` : 'Not submitted') : RUN_STATUS[run.status]}
              </span>
              <time dateTime={run.created}>{when(run.created)}</time>
            </summary>
            {run.receipt ? (
              <dl className="receipt-detail">
                <div><dt>Reference</dt><dd>{run.receipt.reference ?? 'None shown by the portal'}</dd></div>
                <div><dt>Outcome</dt><dd>{run.receipt.outcome === 'submitted' ? 'Submitted' : 'Not submitted'}</dd></div>
                <div><dt>Evidence</dt><dd>{run.receipt.evidence}</dd></div>
                <div><dt>Recorded</dt><dd>{when(run.receipt.stamp)}</dd></div>
              </dl>
            ) : <p className="muted">No receipt. {run.status === 'reconciliation' ? 'The outcome is unknown and will not be retried; settle it in the live desk.' : 'Nothing was recorded as submitted.'}</p>}
            <h4>Timeline</h4>
            <ol className="timeline">
              {run.events.map((event) => (
                <li key={event.seq}>
                  <time dateTime={event.timestampUtc}>{when(event.timestampUtc)}</time>
                  <span>{event.type.replace(/^practice\./, '').replaceAll('_', ' ')}</span>
                  {(event.redactedBody.step || event.type === 'practice.phase') && (
                    <span className="muted"> · {event.redactedBody.step ?? PHASE_LABELS[event.redactedBody.phase] ?? event.redactedBody.phase}</span>
                  )}
                </li>
              ))}
            </ol>
          </details>
        </li>
      ))}
    </ul>
    </>
  );
}

const BACKUP_KINDS: Record<StoreBackup['kind'], string> = { daily: 'Daily', manual: 'Manual', 'pre-update': 'Before an update' };
function backupTime(stamp: string): string {
  const m = /^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})/.exec(stamp);
  return m ? formatWhen(Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6])) : stamp;
}
const backupFrom = (store: StoreSnapshot, name: string | null) => store.backups.find((b) => b.name === name);

/** What the startup check found, in words. Shown on every screen until the session ends. */
function StoreBanner({ store, go }: { store: StoreSnapshot; go: (screen: Screen) => void }) {
  if (store.status === 'newer') return (
    <section className="alert danger" aria-labelledby="store-newer">
      <h3 id="store-newer">These records are from a newer version of The Desk</h3>
      <p>They use format {store.schema}; this version reads up to {store.supported}. Nothing was changed and nothing can run. Reinstall the newer version, or restore a backup from before the update.</p>
      <button onClick={() => go('activity')}>See backups</button>
    </section>
  );
  if (store.status === 'restored') {
    const from = backupFrom(store, store.restored);
    const damaged = store.setAside?.includes('.damaged-');
    return (
      <p className="alert" role="status">
        {damaged ? 'The Desk’s records were damaged and were restored from the backup' : 'Restored the backup'} taken {from ? backupTime(from.stamp) : 'earlier'}.
        {' '}The {damaged ? 'damaged' : 'replaced'} file was kept as {store.setAside ?? 'a copy'}. Anything recorded after that backup is not shown; practice workspaces on disk were left untouched.
      </p>
    );
  }
  if (store.status === 'damaged_fresh') return (
    <p className="alert danger" role="status">The Desk’s records were damaged and no usable backup was found, so it started with empty records. The damaged file was kept as {store.setAside}.</p>
  );
  return null;
}

function Backups({ store, setStore, locked }: { store: StoreSnapshot | null; setStore: (next: StoreSnapshot) => void; locked: boolean }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [confirm, setConfirm] = useState<string | null>(null);
  if (!store) return null;
  const newer = store.status === 'newer';
  // Restore is offered only where it loses nothing: records this build cannot open, or records with no runs.
  const restorable = newer || store.empty;
  async function act(action: 'backup' | 'restore', name?: string) {
    setBusy(true); setError('');
    try { setStore(await window.desk.storeAction(action, name)); setConfirm(null); } catch (cause) { setError(errorCode(cause)); } finally { setBusy(false); }
  }
  return (
    <section className="card" aria-labelledby="backups-title" aria-busy={busy}>
      <div className="heading">
        <h3 id="backups-title">Data and backups</h3>
        <span className="status">Records format {store.schema ?? 'unknown'} · this version reads up to {store.supported}</span>
      </div>
      <p className="muted">The Desk copies its records once a day and before an update, keeping the newest few. Backups stay on this computer. Candidate files are not in them; those stay where they are.</p>
      {error && <p className="failure" role="alert">The backup request could not be completed. Error code: {error}</p>}
      {store.saved && <p className="success" role="status">Backup saved: {backupTime(backupFrom(store, store.saved)?.stamp ?? '')}.</p>}
      {store.backups.length === 0 ? <p className="muted">No backups yet.</p> : (
        <ul className="backups" aria-label="Backups">
          {store.backups.map((b) => {
            const usable = b.schema <= store.supported;
            return (
              <li key={b.name}>
                <span><strong>{BACKUP_KINDS[b.kind]}</strong> · {backupTime(b.stamp)} · format {b.schema}</span>
                {restorable && usable && (confirm === b.name ? (
                  <span className="controls inline" role="group" aria-label="Confirm restore">
                    <button className="primary" disabled={busy || locked} onClick={() => void act('restore', b.name)}>Yes, restore this backup</button>
                    <button disabled={busy} onClick={() => setConfirm(null)}>Cancel</button>
                  </span>
                ) : <button disabled={busy || locked} onClick={() => setConfirm(b.name)}>Restore…</button>)}
              </li>
            );
          })}
        </ul>
      )}
      {restorable && confirm && <p className="alert" role="status">{newer ? 'Restoring uses this backup instead of the newer records. The newer records are kept beside it, not deleted, but this version will not show anything recorded after the backup.' : 'These records have no runs yet, so restoring this backup loses nothing. The current file is kept beside it.'}</p>}
      <div className="controls">
        <button disabled={busy || locked || newer} onClick={() => void act('backup')}>Back up now</button>
      </div>
    </section>
  );
}

const DRIVE_STATUS: Record<DriveSnapshot['status'], string> = {
  not_configured: 'Not configured', disconnected: 'Not connected', connecting: 'Waiting for Google…', saved: 'Saved (checks on next use)',
  connected: 'Connected · Desk files only', reconnect: 'Reconnect needed',
};
const DRIVE_NOTES: Record<string, string> = {
  DRIVE_NOT_CONFIGURED: 'This installation has no Google OAuth client configured, so Drive copies stay off.',
  DRIVE_CONSENT_DENIED: 'Access was not granted in Google. Nothing was saved.',
  DRIVE_SCOPE_DENIED: 'Google did not grant access to files The Desk creates. Nothing was saved.',
  DRIVE_RECONNECT_REQUIRED: 'Google no longer accepts the saved access. Connect again to resume.',
  DRIVE_UPLOAD_UNVERIFIED: 'Drive did not confirm the same bytes were stored. Treat that copy as missing and try again.',
  DRIVE_DOWNLOAD_UNVERIFIED: 'The downloaded copy did not match Drive’s checksum, so it was not kept.',
  BACKUP_UNUSABLE: 'The downloaded copy is not an intact backup of the stated format, so it was not kept.',
  BACKUP_EXISTS: 'This backup is already on this computer.',
  DRIVE_ALREADY_COPIED: 'This backup is already in Drive.',
  DRIVE_VAULT_UNAVAILABLE: 'No OS secret store is available to keep the Drive credential safely.',
};

function DriveCopies({ store, locked, onStore }: { store: StoreSnapshot | null; locked: boolean; onStore: () => void }) {
  const [state, setState] = useState<DriveSnapshot | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const load = useCallback(async () => {
    try { setState(await window.desk.drive()); } catch (cause) { setError(errorCode(cause)); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function act(action: DriveAction, arg?: string) {
    if (busy && action !== 'cancel') return;
    if (action !== 'cancel') setBusy(true);
    setError('');
    try { setState(await window.desk.driveAction(action, arg)); if (action === 'download') onStore(); }
    catch (cause) { setError(errorCode(cause)); await load(); } finally { if (action !== 'cancel') setBusy(false); }
  }
  const status = state?.status ?? 'disconnected';
  const linked = ['connected', 'saved'].includes(status);
  const usable = state !== null && !locked && status !== 'not_configured';
  const code = error || state?.lastError || '';
  const inDrive = new Set((state?.files ?? []).map((f) => f.name));
  const local = new Set((store?.backups ?? []).map((b) => b.name));
  return (
    <section className="card drive" aria-labelledby="drive-title" aria-busy={busy}>
      <div className="heading">
        <h3 id="drive-title">Google Drive copies</h3>
        <span className={`status ${status === 'connected' ? 'connected' : status === 'reconnect' ? 'error' : ''}`} role="status">{state ? DRIVE_STATUS[status] : 'Loading…'}</span>
      </div>
      <p className="muted">Optional. Keeps copies of The Desk’s backups in a “The Desk backups” folder in your Drive. Google lets The Desk see only files it created, never your other files. Nothing is copied until you press a button, and nothing is deleted in Drive.</p>
      {code && <p className="failure" role="alert">{DRIVE_NOTES[code] ?? 'The Drive request could not be completed.'} Error code: {code}</p>}
      {state?.done && <p className="success" role="status">Done: {state.done}.</p>}
      <div className="controls" role="group" aria-label="Drive controls">
        {status === 'connecting' ? <button onClick={() => void act('cancel')}>Cancel sign-in</button> : (
          <button className="primary" disabled={!usable || busy || linked} onClick={() => void act('connect')}>{status === 'reconnect' ? 'Reconnect Drive' : 'Connect Drive'}</button>
        )}
        <button disabled={!usable || busy || !linked} onClick={() => void act('list')}>List Drive copies</button>
        <button className="cancel" disabled={state === null || busy || !['connected', 'saved', 'reconnect'].includes(status)} onClick={() => void act('disconnect')}>Disconnect</button>
        <button className="cancel" disabled={state === null || busy || !linked} onClick={() => void act('revoke')}>Disconnect and revoke access</button>
      </div>
      {linked && state?.files && store && (
        <>
          <h4>Copy a backup to Drive</h4>
          <ul className="backups" aria-label="Backups to copy">
            {store.backups.map((b) => (
              <li key={b.name}>
                <span>{BACKUP_KINDS[b.kind]} · {backupTime(b.stamp)}</span>
                {inDrive.has(b.name) ? <span className="muted">In Drive</span> : <button disabled={busy || locked || store.status === 'newer'} onClick={() => void act('upload', b.name)}>Copy to Drive</button>}
              </li>
            ))}
          </ul>
          <h4>In Drive</h4>
          {state.files.length === 0 ? <p className="muted">No copies in Drive yet.</p> : (
            <ul className="backups" aria-label="Drive copies">
              {state.files.map((f) => (
                <li key={f.id}>
                  <span>{BACKUP_KINDS[f.kind]} · {backupTime(BACKUP_STAMP.exec(f.name)?.[1] ?? '')} · format {f.schema}</span>
                  {local.has(f.name) ? <span className="muted">On this computer</span> : <button disabled={busy || locked} onClick={() => void act('download', f.id)}>Download to this computer</button>}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}
const BACKUP_STAMP = /-([0-9]{8}T[0-9]{12}Z)\.sqlite3$/;

function Activity({ snapshot, apply, refresh, locked }: { snapshot: Snapshot | null; apply: (next: Snapshot) => void; refresh: () => Promise<void>; locked: boolean }) {
  const [events, setEvents] = useState<JournalEvent[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  useEffect(() => { if (snapshot) setEvents((current) => merge(current, snapshot)); }, [snapshot]);

  const run = snapshot?.run ?? null;
  const terminal = run !== null && /^(completed|cancell?ed)$/.test(run.status);
  const reconciling = run !== null && !terminal && /reconcil/.test(`${run.status} ${run.phase}`);
  const paused = run?.status === 'paused';
  const active = run !== null && !terminal && !paused && !reconciling;
  const ready = snapshot !== null && !locked && !busy;

  async function send(type: CommandType) {
    setBusy(true); setError(''); setNotice('');
    try {
      const starting = type === 'run.start';
      apply(await window.desk.command(type, starting ? null : run!.id, starting ? 0 : run!.revision));
    } catch (cause) {
      setError(errorCode(cause));
      await refresh();
    } finally { setBusy(false); }
  }

  async function reload() {
    if (!run) return;
    setBusy(true); setError('');
    try {
      const history = await window.desk.replay(run.id, 0);
      setEvents(history);
      setNotice(`Reloaded ${history.length} journal ${history.length === 1 ? 'event' : 'events'}.`);
    } catch (cause) { setError(errorCode(cause)); } finally { setBusy(false); }
  }

  const phaseIndex = run ? PHASES.indexOf(reconciling && run.phase === 'reconciliation' ? 'submitting' : run.phase) : -1;
  return (
    <div aria-busy={busy}>
      {error && <p className="alert danger" role="alert">The request could not be completed. Error code: {error}</p>}
      {reconciling && (
        <section className="alert danger" aria-labelledby="reconcile-title">
          <h3 id="reconcile-title">Reconciliation needed</h3>
          <p>This run was interrupted while submitting, so its outcome is treated as unknown. It will not be retried automatically. In this P1 demo nothing was sent anywhere. Cancel the run to continue.</p>
        </section>
      )}
      <section className="card" aria-labelledby="run-title">
        <div className="heading">
          <h3 id="run-title">Current run (demo)</h3>
          <span className="status">Demo workflow · fake runtime</span>
        </div>
        <p className="muted">Simulated by a local fake runtime. It takes no external actions; live workflow automation is not available yet.</p>
        {snapshot === null ? <p>Loading…</p> : run === null ? (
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
          <h3 id="journal-title">Event journal</h3>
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
    </div>
  );
}

function App() {
  const [screen, setScreen] = useState<Screen>(screenFromHash);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [error, setError] = useState('');
  const [practice, setPractice] = useState<PracticeSnapshot | null>(null);
  const [history, setHistory] = useState<PracticeHistory | null>(null);
  const [historyError, setHistoryError] = useState('');
  const [gmail, setGmail] = useState<GmailSnapshot | null>(null);
  const [calendar, setCalendar] = useState<CalendarSnapshot | null>(null);
  const [drafts, setDrafts] = useState<DraftsSnapshot | null>(null);
  const [runtimes, setRuntimes] = useState<RuntimeSnapshot | null>(null);
  const [store, setStore] = useState<StoreSnapshot | null>(null);
  // Bumped after a restore: every screen remounts and reads the restored records.
  const [generation, setGeneration] = useState(0);
  const moved = useRef(false);

  const refresh = useCallback(async () => {
    try { setSnapshot(await window.desk.snapshot()); setError(''); } catch (cause) { setError(errorCode(cause)); }
  }, []);
  const loadHistory = useCallback(async () => {
    try { setHistory(await window.desk.practiceHistory()); setHistoryError(''); } catch (cause) { setHistoryError(errorCode(cause)); }
  }, []);

  const loadStore = useCallback(async () => {
    try { setStore(await window.desk.store()); } catch { /* shown through the other screens' errors */ }
  }, []);
  // After a restore the records changed under every screen: read everything again.
  const restored = useCallback((next: StoreSnapshot) => {
    setStore(next);
    if (next.status === 'restored') {
      setPractice(null); setRuntimes(null); setGmail(null); setCalendar(null); setDrafts(null);
      setGeneration((g) => g + 1);
      void refresh(); void loadHistory();
    }
  }, [refresh, loadHistory]);

  useEffect(() => {
    void refresh(); void loadHistory(); void loadStore();
    // Practice, Gmail and AI connections stay mounted (hidden) and report their state up for Today.
    const onFocus = () => { void refresh(); void loadHistory(); };
    const onHash = () => setScreen(screenFromHash());
    window.addEventListener('focus', onFocus);
    window.addEventListener('hashchange', onHash);
    return () => { window.removeEventListener('focus', onFocus); window.removeEventListener('hashchange', onHash); };
  }, [refresh, loadHistory]);

  // Each practice step is stored; reload the records when the practice moves.
  const practiceKey = practice ? `${practice.phase}|${practice.receipt ?? ''}|${practice.pending?.fingerprint ?? ''}` : '';
  useEffect(() => { if (practiceKey) void loadHistory(); }, [practiceKey, loadHistory]);

  // Focus follows navigation (not the first render), so keyboard and screen-reader users land on the new screen.
  useEffect(() => {
    if (!moved.current) return;
    document.getElementById(`screen-${screen}-title`)?.focus();
  }, [screen]);

  const go = useCallback((next: Screen) => {
    moved.current = true;
    if (next === screenFromHash()) document.getElementById(`screen-${next}-title`)?.focus();
    setScreen(next);
    if (window.location.hash !== `#${next}`) window.history.pushState(null, '', `#${next}`);
  }, []);

  const locked = snapshot?.locked ?? false;
  const items = deriveToday(practice, history, gmail, runtimes, calendar, Date.now(), drafts);
  const counts: Partial<Record<Screen, string>> = {
    today: items.length ? String(items.length) : '',
    decisions: practice?.pending ? '1' : '',
    inbox: gmail?.items?.some((mail) => mail.suspicious) ? '!' : '',
  };
  const countLabel: Partial<Record<Screen, string>> = { today: 'open items', decisions: 'waiting', inbox: 'flagged email' };
  const recovering = practice?.phase === 'reconciliation' || unsettled(history).length > 0;
  const title = (id: Screen, text: string) => <h2 id={`screen-${id}-title`} tabIndex={-1}>{text}</h2>;

  return (
    <div className="app">
      <a className="skip" href="#main" onClick={(event) => { event.preventDefault(); document.getElementById(`screen-${screen}-title`)?.focus(); }}>Skip to content</a>
      <nav className="sidebar" aria-label="Desk">
        <p className="brand"><span className="eyebrow">Midnight &amp; Honey</span><span className="name">The Desk</span></p>
        <ul>
          {SCREENS.map(({ id, label }) => (
            <li key={id}>
              <button aria-current={screen === id ? 'page' : undefined} onClick={() => go(id)}>
                <span>{label}</span>
                {counts[id] && <span className="count">{counts[id]}<span className="sr-only"> {countLabel[id]}</span></span>}
              </button>
            </li>
          ))}
        </ul>
      </nav>

      <div className="content">
        <header>
          <h1 className="sr-only">The Desk</h1>
          <p className="muted">Local, supervised and practice-only in this build. Nothing reaches a real employer.</p>
        </header>
        <main id="main">
          {locked && <p className="alert" role="status">The Desk is locked. Controls are disabled until the screen is unlocked.</p>}
          {store && <StoreBanner store={store} go={go} />}
          {error && store?.status !== 'newer' && <p className="alert danger" role="alert">The Desk could not read its local state. Error code: {error}</p>}
          {recovering && screen !== 'live' && (
            <p className="alert danger" role="status">A practice submission has an unknown outcome. It will not be retried. <button onClick={() => go('live')}>Settle it in the live desk</button></p>
          )}

          <div key={generation}>
          <section className="screen" hidden={screen !== 'today'} aria-labelledby="screen-today-title">
            {title('today', 'Today')}
            <Today items={items} go={go} />
          </section>
          <section className="screen" hidden={screen !== 'decisions'} aria-labelledby="screen-decisions-title">
            {title('decisions', 'Decisions')}
            <Decisions practice={practice} history={history} go={go} />
          </section>
          <section className="screen" hidden={screen !== 'live'} aria-labelledby="screen-live-title">
            {title('live', 'Live desk')}
            <Practice locked={locked} onState={setPractice} />
          </section>
          <section className="screen" hidden={screen !== 'jobs'} aria-labelledby="screen-jobs-title">
            {title('jobs', 'Jobs')}
            <Jobs history={history} error={historyError} />
          </section>
          <section className="screen" hidden={screen !== 'inbox'} aria-labelledby="screen-inbox-title">
            {title('inbox', 'Inbox')}
            <Gmail locked={locked} onState={setGmail} />
            <Calendar locked={locked} onState={setCalendar} />
            <Drafts locked={locked} onState={setDrafts} />
          </section>
          <section className="screen" hidden={screen !== 'connections'} aria-labelledby="screen-connections-title">
            {title('connections', 'Connections')}
            <Connections locked={locked} onState={setRuntimes} />
            <PhoneView locked={locked} />
            <ApiKey locked={locked} />
            <p className="muted">Gmail: {gmail ? GMAIL_STATUS[gmail.status] : 'Unknown'}. <button onClick={() => go('inbox')}>Manage Gmail in Inbox</button></p>
          </section>
          <section className="screen" hidden={screen !== 'activity'} aria-labelledby="screen-activity-title">
            {title('activity', 'Activity')}
            <Backups store={store} setStore={restored} locked={locked} />
            <DriveCopies store={store} locked={locked} onStore={() => void loadStore()} />
            <Activity snapshot={snapshot} apply={setSnapshot} refresh={refresh} locked={locked} />
          </section>
          </div>
        </main>
      </div>
    </div>
  );
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>);
