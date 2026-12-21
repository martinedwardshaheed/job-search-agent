/**
 * What needs the person, derived only from host state: no fixture numbers.
 * Deadlines first (as the mail worded them), then open actions, then attention items.
 * Each item names the screen where it is handled; nothing here acts.
 */
import type { CalendarSnapshot, DraftsSnapshot, GmailSnapshot, PracticeHistory, PracticeRecord, PracticeSnapshot, RuntimeSnapshot, CalendarEvent } from './contracts';
import { formatDay, formatWhen } from './when';

export type Screen = 'today' | 'decisions' | 'live' | 'jobs' | 'inbox' | 'connections' | 'activity';
export type TodayKind = 'deadline' | 'event' | 'decision' | 'security_check' | 'recovery' | 'stopped' | 'connection' | 'warning';
export interface TodayItem { key: string; kind: TodayKind; title: string; detail: string; screen: Screen; }

const RUNTIME_NAMES = { codex: 'Codex', claude: 'Claude Code' } as const;
const STOPPED = new Set(['blocked', 'stopped', 'error']);

export function unsettled(history: PracticeHistory | null): PracticeRecord[] {
  return (history?.runs ?? []).filter((run) => run.status === 'reconciliation');
}

export function deriveToday(practice: PracticeSnapshot | null, history: PracticeHistory | null,
  gmail: GmailSnapshot | null, runtimes: RuntimeSnapshot | null, calendar: CalendarSnapshot | null = null, now = Date.now(), drafts: DraftsSnapshot | null = null): TodayItem[] {
  const items: TodayItem[] = [];
  for (const mail of gmail?.items ?? []) {
    if (!mail.deadline) continue;
    items.push({ key: `deadline-${mail.id}`, kind: 'deadline', screen: 'inbox',
      title: `Deadline: ${mail.deadline}`,
      detail: `${mail.subject || '(no subject)'} — ${mail.from}${mail.suspicious ? ' · flagged as a possible scam' : ''}` });
  }
  // Job events in the next 7 days, soonest first (the calendar returns them in start order).
  for (const event of calendar?.events ?? []) {
    const start = Date.parse(event.start);
    if (Number.isNaN(start) || start > now + 7 * 864e5 || (event.end ? Date.parse(event.end) : start) < now) continue;
    items.push({ key: `event-${event.id}`, kind: 'event', screen: 'inbox',
      title: eventTitle(event), detail: eventDetail(event) });
  }
  if (practice?.pending) {
    items.push({ key: `decision-${practice.pending.fingerprint.slice(0, 12)}`, kind: 'decision', screen: 'live',
      title: /final|submi/i.test(practice.phase) ? 'Approve or skip the final submission' : 'A practice step needs your approval',
      detail: practice.pending.summary });
  }
  if (practice && ['checkpoint', 'human-check'].includes(practice.phase)) {
    items.push({ key: 'security-check', kind: 'security_check', screen: 'live',
      title: 'Security check: only you can complete it', detail: 'Take control in the live desk; the agent never answers checks.' });
  }
  if (drafts?.pending && Date.parse(drafts.pending.expires) > now) {
    items.push({ key: `draft-${drafts.pending.fingerprint.slice(0, 12)}`, kind: 'decision', screen: 'inbox',
      title: 'A Gmail draft is waiting for your approval', detail: `To ${drafts.pending.to.length} recipient${drafts.pending.to.length === 1 ? '' : 's'}: ${drafts.pending.subject}` });
  }
  const recovering = practice?.phase === 'reconciliation' || unsettled(history).length > 0;
  if (recovering) {
    items.push({ key: 'recovery', kind: 'recovery', screen: 'live',
      title: 'Submission outcome unknown', detail: 'It will not be retried. Check the portal record to settle it.' });
  } else if (practice && STOPPED.has(practice.phase)) {
    items.push({ key: 'stopped', kind: 'stopped', screen: 'live',
      title: 'The practice stopped', detail: practice.error ? `Reason code: ${practice.error}` : 'Review it in the live desk.' });
  }
  for (const connection of runtimes?.connections ?? []) {
    if (connection.status === 'limited' || connection.status === 'error') {
      items.push({ key: `runtime-${connection.provider}`, kind: 'connection', screen: 'connections',
        title: `${RUNTIME_NAMES[connection.provider]}: ${connection.status === 'limited' ? 'usage limit reached' : 'connection error'}`,
        detail: connection.status === 'limited' ? 'Nothing is retried automatically.' : `Error code: ${connection.lastError ?? 'unknown'}` });
    }
  }
  if (calendar?.status === 'reconnect') {
    items.push({ key: 'calendar', kind: 'connection', screen: 'inbox', title: 'Calendar: reconnect needed', detail: 'Only Calendar is paused.' });
  }
  if (gmail && (gmail.status === 'reconnect' || gmail.status === 'incompatible')) {
    items.push({ key: 'gmail', kind: 'connection', screen: 'inbox',
      title: gmail.status === 'reconnect' ? 'Gmail: reconnect needed' : 'Gmail: reading disabled', detail: 'Only Gmail is paused.' });
  }
  const flagged = (gmail?.items ?? []).filter((mail) => mail.suspicious).length;
  if (flagged > 0) {
    items.push({ key: 'flagged', kind: 'warning', screen: 'inbox',
      title: `${flagged} ${flagged === 1 ? 'email looks' : 'emails look'} like a scam or manipulation`,
      detail: 'Reported only. Nothing in an email is acted on.' });
  }
  return items;
}

/** Decisions taken or refused, newest first, from the practice store. */
export interface DecisionEntry { key: string; run: string; step: string; outcome: 'proposed' | 'approved' | 'skipped' | 'refused' | 'blocked'; at: string; }
const OUTCOMES: Record<string, DecisionEntry['outcome']> = {
  'practice.proposed': 'proposed', 'practice.approved': 'approved', 'practice.skipped': 'skipped',
  'practice.refused': 'refused', 'practice.blocked': 'blocked',
};
export function decisionHistory(history: PracticeHistory | null): DecisionEntry[] {
  const out: DecisionEntry[] = [];
  for (const run of history?.runs ?? []) {
    for (const event of run.events) {
      const outcome = OUTCOMES[event.type];
      if (!outcome || outcome === 'proposed') continue;
      out.push({ key: `${run.id}-${event.seq}`, run: run.id.slice(0, 8), step: event.redactedBody.step ?? 'step', outcome, at: event.timestampUtc });
    }
  }
  return out.sort((a, b) => b.at.localeCompare(a.at));
}

const EVENT_LABELS = { interview: 'Interview', assessment: 'Assessment', recruiter_call: 'Recruiter call' } as const;

/** The event's own title without a leading "Interview:" (or its kind's label), which the Desk adds itself. */
export function eventSubject(event: Pick<CalendarEvent, 'kind' | 'title'>): string {
  const lead = new RegExp(`^\\s*${EVENT_LABELS[event.kind]}\\s*(?:[:\\-\u2013\u2014]\\s*|$)`, 'i');
  return event.title.replace(lead, '').trim();
}

/** "Interview: Fabrikam PMO Analyst", not "Interview: Interview: …" when the event's own title already says so. */
export function eventTitle(event: Pick<CalendarEvent, 'kind' | 'title'>): string {
  const rest = eventSubject(event);
  return rest ? `${EVENT_LABELS[event.kind]}: ${rest}` : EVENT_LABELS[event.kind];
}

/** When and how. An all-day event's date is a calendar date, so it is shown as is, not shifted by the time zone. */
export function eventDetail(event: Pick<CalendarEvent, 'start' | 'allDay' | 'online' | 'location'>): string {
  const day = /^\d{4}-\d{2}-\d{2}$/.test(event.start) ? formatDay(`${event.start}T00:00:00Z`, 'UTC') : formatDay(event.start);
  return `${event.allDay ? `${day} (all day)` : formatWhen(event.start)}${event.online ? ' · online' : ''}${event.location ? ` · ${event.location}` : ''}`;
}
