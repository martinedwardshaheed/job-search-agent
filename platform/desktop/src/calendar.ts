/**
 * P7 read-only Google Calendar. One scope (calendar.events.readonly), one call (events.list on the
 * primary calendar for the next 14 days). Events are triaged on this computer: only job-related
 * ones (interview, assessment, recruiter call) are kept, with no description, attendees or links;
 * every other event is only counted. There is no way to create, change, accept or decline anything.
 */
import type { CalendarAction, CalendarEvent, CalendarSnapshot } from './contracts';
import { coded, googleFetch, GoogleAccount, type OAuthEndpoints } from './google';
import type { Vault } from './gmail';

export const CALENDAR_SCOPE = 'https://www.googleapis.com/auth/calendar.events.readonly';
export const CALENDAR_API = 'https://www.googleapis.com/calendar/v3';
const DAYS = 14;
const MAX = 100;

const KINDS: [CalendarEvent['kind'], RegExp][] = [
  ['assessment', /\b(assessment|online test|coding (challenge|test)|take[- ]home|psychometric|assessment cent(re|er))\b/i],
  ['interview', /\b(interview|hiring manager|panel|final round|onsite|on-site)\b/i],
  ['recruiter_call', /\b(recruiter|talent (acquisition|partner)|screening call|phone screen|intro(ductory)? call|hr call)\b/i],
];

export function classifyEvent(raw: any): CalendarEvent | null {
  if (!raw || raw.status === 'cancelled') return null;
  const title = typeof raw.summary === 'string' ? raw.summary : '';
  const kind = KINDS.find(([, re]) => re.test(title))?.[0];
  if (!kind) return null;
  const allDay = typeof raw.start?.date === 'string' && !raw.start?.dateTime;
  const start = raw.start?.dateTime ?? raw.start?.date ?? null;
  if (typeof start !== 'string') return null;
  return {
    id: String(raw.id ?? '').slice(0, 128), kind, title: title.slice(0, 200), start,
    end: typeof (raw.end?.dateTime ?? raw.end?.date) === 'string' ? raw.end.dateTime ?? raw.end.date : null,
    allDay, location: typeof raw.location === 'string' ? raw.location.slice(0, 120) : null,
    online: typeof raw.hangoutLink === 'string' || Boolean(raw.conferenceData),
  };
}

export interface CalendarOptions {
  clientId: string | null; clientSecret?: string | null;
  endpoints: OAuthEndpoints & { calendar: string };
  vault: Vault; open: (url: string) => Promise<void>;
  consentTimeout?: number; backoff?: number; now?: () => number;
}

export class CalendarConnector {
  private account: GoogleAccount;
  private busy = false;
  private lastError: string | null = null;
  private events: CalendarEvent[] | null = null;
  private others = 0;
  private readAt: string | null = null;
  private generation = 0;
  private controller = new AbortController();

  constructor(private readonly o: CalendarOptions) {
    this.account = new GoogleAccount({ clientId: o.clientId, clientSecret: o.clientSecret, endpoints: o.endpoints, vault: o.vault, open: o.open,
      scope: CALENDAR_SCOPE, prefix: 'CALENDAR', label: 'Calendar read access', consentTimeout: o.consentTimeout });
  }

  snapshot(): CalendarSnapshot {
    return { status: this.account.status, scopes: [...this.account.scopes], busy: this.busy, lastError: this.lastError,
      events: this.events ? structuredClone(this.events) : null, otherEvents: this.others, readAt: this.readAt };
  }

  async act(action: CalendarAction): Promise<CalendarSnapshot> {
    if (action === 'cancel') { this.cancel(); return this.snapshot(); }
    if (action === 'disconnect' || action === 'revoke') {
      this.cancel();
      this.lastError = await this.account.disconnect(action === 'revoke');
      this.events = null; this.others = 0; this.readAt = null;
      return this.snapshot();
    }
    if (this.busy) throw new Error('CALENDAR_BUSY');
    this.busy = true;
    const generation = this.generation;
    const alive = () => { if (generation !== this.generation) throw new Error('CALENDAR_CANCELLED'); };
    try {
      if (action === 'connect') { await this.account.connect(alive, this.controller.signal); this.events = null; }
      else if (action === 'read') await this.read(alive);
      else throw new Error('INVALID_REQUEST');
      this.lastError = null;
    } catch (error) {
      const code = coded(error, 'CALENDAR_ERROR');
      if (generation === this.generation) this.lastError = code;
      if (this.account.status === 'reconnect') { this.events = null; this.others = 0; }
      throw new Error(code);
    } finally {
      if (generation === this.generation) this.busy = false;
    }
    return this.snapshot();
  }

  cancel(): void {
    this.generation += 1;
    this.controller.abort();
    this.controller = new AbortController();
    this.account.cancel();
    this.busy = false;
  }

  private async read(alive: () => void): Promise<void> {
    const now = this.o.now?.() ?? Date.now();
    const url = new URL(`${this.o.endpoints.calendar.replace(/\/$/, '')}/calendars/primary/events`);
    url.search = new URLSearchParams({
      timeMin: new Date(now).toISOString(), timeMax: new Date(now + DAYS * 864e5).toISOString(),
      singleEvents: 'true', orderBy: 'startTime', maxResults: String(MAX),
      fields: 'items(id,status,summary,start,end,location,hangoutLink,conferenceData/conferenceId)',
    }).toString();
    const res = await googleFetch(this.account, 'CALENDAR', url.href, { method: 'GET', signal: this.controller.signal, headers: { Accept: 'application/json' } }, alive, this.o.backoff);
    const data = await res.json().catch(() => null) as { items?: unknown[] } | null;
    if (!data || !Array.isArray(data.items)) throw new Error('CALENDAR_PROTOCOL_ERROR');
    alive();
    const kept = data.items.map(classifyEvent).filter((e): e is CalendarEvent => e !== null);
    this.events = kept;
    this.others = data.items.length - kept.length;
    this.readAt = new Date(now).toISOString();
  }
}
