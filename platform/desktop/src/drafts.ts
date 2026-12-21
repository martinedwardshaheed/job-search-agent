/**
 * P9 outbound mail: approved Gmail drafts, never a send.
 *
 * The person writes a message in the Desk and reviews it. The Desk builds the exact MIME message and
 * shows its SHA-256 fingerprint. Only an approval carrying that full fingerprint, within ten minutes,
 * creates one draft in the person's Gmail (users.drafts.create). The Desk then reads the draft back
 * and checks its recipients and subject. The person reads, edits and sends it from Gmail themselves.
 *
 * Scope gmail.compose. Google's scope also allows sending; The Desk has no code path that sends,
 * updates or deletes drafts or messages, and the request URLs are fixed here.
 */
import { createHash, randomUUID } from 'node:crypto';
import type { DraftInput, DraftsAction, DraftsSnapshot } from './contracts';
import { coded, googleFetch, GoogleAccount, type OAuthEndpoints } from './google';
import type { Vault } from './gmail';

export const DRAFTS_SCOPE = 'https://www.googleapis.com/auth/gmail.compose';
const ADDRESS = /^[A-Za-z0-9._%+'-]{1,64}@[A-Za-z0-9-]{1,63}(\.[A-Za-z0-9-]{1,63})+$/;
const PENDING_MS = 10 * 60 * 1000;
export const LIMITS = { recipients: 10, subject: 200, body: 20000 };

export interface DraftsOptions {
  clientId: string | null; clientSecret?: string | null;
  endpoints: OAuthEndpoints & { gmail: string };
  vault: Vault; open: (url: string) => Promise<void>;
  /** Metadata-only audit: fingerprint prefix, recipient count, outcome. Never addresses or text. */
  record?: (entry: { id: string; fp: string; recipients: number; outcome: 'created' | 'unverified' }) => void;
  consentTimeout?: number; backoff?: number; now?: () => number;
}

/** RFC 2047 for a non-ASCII subject; ASCII stays as typed. */
const header = (text: string) => (/^[\x20-\x7e]*$/.test(text) ? text : `=?UTF-8?B?${Buffer.from(text, 'utf8').toString('base64')}?=`);

/** Validates and normalises what the person typed. Throws a code; never repairs silently. */
export function checkDraft(input: unknown): DraftInput {
  const d = input as Partial<DraftInput> | null;
  if (!d || typeof d !== 'object' || Object.keys(d).some((k) => !['to', 'subject', 'body'].includes(k))) throw new Error('DRAFT_INVALID');
  if (!Array.isArray(d.to) || d.to.length < 1 || d.to.length > LIMITS.recipients) throw new Error('DRAFT_RECIPIENTS_INVALID');
  const to = d.to.map((a) => (typeof a === 'string' ? a.trim() : ''));
  if (to.some((a) => !ADDRESS.test(a)) || new Set(to.map((a) => a.toLowerCase())).size !== to.length) throw new Error('DRAFT_RECIPIENTS_INVALID');
  // A line break in a header would let text add headers (for example Bcc): refused, not stripped.
  if (typeof d.subject !== 'string' || /[\r\n\0]/.test(d.subject) || !d.subject.trim() || d.subject.length > LIMITS.subject) throw new Error('DRAFT_SUBJECT_INVALID');
  if (typeof d.body !== 'string' || !d.body.trim() || d.body.length > LIMITS.body || d.body.includes('\0')) throw new Error('DRAFT_BODY_INVALID');
  return { to, subject: d.subject, body: d.body.replace(/\r\n?/g, '\n') };
}

/** The exact bytes that will be stored as the draft. Deterministic, so the fingerprint names them. */
export function mime(d: DraftInput): Buffer {
  const body = Buffer.from(d.body.replace(/\n/g, '\r\n'), 'utf8').toString('base64').replace(/.{76}/g, '$&\r\n');
  return Buffer.from([
    `To: ${d.to.join(', ')}`, `Subject: ${header(d.subject)}`, 'MIME-Version: 1.0',
    'Content-Type: text/plain; charset=UTF-8', 'Content-Transfer-Encoding: base64', '', body,
  ].join('\r\n'), 'utf8');
}

interface Pending { draft: DraftInput; raw: Buffer; fingerprint: string; expires: number; }

export class DraftsConnector {
  private account: GoogleAccount;
  private busy = false;
  private lastError: string | null = null;
  private pending: Pending | null = null;
  private created: DraftsSnapshot['created'] = null;
  private generation = 0;
  private controller = new AbortController();
  private now: () => number;

  constructor(private readonly o: DraftsOptions) {
    this.now = o.now ?? Date.now;
    this.account = new GoogleAccount({ clientId: o.clientId, clientSecret: o.clientSecret, endpoints: o.endpoints, vault: o.vault, open: o.open,
      scope: DRAFTS_SCOPE, prefix: 'DRAFTS', label: 'Gmail drafts', consentTimeout: o.consentTimeout });
  }

  snapshot(): DraftsSnapshot {
    if (this.pending && this.pending.expires <= this.now()) this.pending = null;
    const p = this.pending;
    return { status: this.account.status, scopes: [...this.account.scopes], busy: this.busy, lastError: this.lastError,
      pending: p ? { fingerprint: p.fingerprint, to: [...p.draft.to], subject: p.draft.subject, body: p.draft.body, bytes: p.raw.length, expires: new Date(p.expires).toISOString() } : null,
      created: this.created ? { ...this.created } : null };
  }

  async act(action: DraftsAction, arg?: unknown): Promise<DraftsSnapshot> {
    if (action === 'cancel') { this.cancel(); return this.snapshot(); }
    if (action === 'discard') { this.pending = null; this.lastError = null; return this.snapshot(); }
    if (action === 'disconnect' || action === 'revoke') {
      this.cancel(); this.pending = null; this.created = null;
      this.lastError = await this.account.disconnect(action === 'revoke');
      return this.snapshot();
    }
    if (action === 'review') {
      // Local only: nothing leaves the computer until the person approves this exact message.
      const draft = checkDraft(arg);
      const raw = mime(draft);
      this.pending = { draft, raw, fingerprint: createHash('sha256').update(raw).digest('hex'), expires: this.now() + PENDING_MS };
      this.created = null; this.lastError = null;
      return this.snapshot();
    }
    if (this.busy) throw new Error('DRAFTS_BUSY');
    this.busy = true;
    const generation = this.generation;
    const alive = () => { if (generation !== this.generation) throw new Error('DRAFTS_CANCELLED'); };
    try {
      if (action === 'connect') await this.account.connect(alive, this.controller.signal);
      else if (action === 'approve') await this.approve(arg, alive);
      else throw new Error('INVALID_REQUEST');
      this.lastError = null;
    } catch (error) {
      const code = coded(error, 'DRAFTS_ERROR');
      if (generation === this.generation) this.lastError = code;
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

  private api(rest: string): string { return `${this.o.endpoints.gmail.replace(/\/$/, '')}/gmail/v1/users/me/${rest}`; }

  private async approve(fingerprint: unknown, alive: () => void): Promise<void> {
    const p = this.pending;
    if (!p || p.expires <= this.now() || typeof fingerprint !== 'string' || fingerprint !== p.fingerprint) {
      if (p && p.expires <= this.now()) this.pending = null;
      throw new Error('STALE_DECISION');
    }
    this.pending = null;                                   // one approval, one draft: never retried
    const res = await googleFetch(this.account, 'DRAFTS', `${this.api('drafts')}?fields=id,message/id`, {
      method: 'POST', signal: this.controller.signal, headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: { raw: p.raw.toString('base64url') } }),
    }, alive, this.o.backoff);
    const made = await res.json().catch(() => null) as { id?: unknown } | null;
    if (typeof made?.id !== 'string' || !/^[A-Za-z0-9_-]{1,128}$/.test(made.id)) throw new Error('DRAFTS_PROTOCOL_ERROR');
    const id = made.id;
    // Verify against Gmail's own record, not the create response.
    let verified = false;
    try {
      const url = new URL(this.api(`drafts/${encodeURIComponent(id)}`));
      url.search = new URLSearchParams({ format: 'metadata', fields: 'id,message/payload/headers' }).toString();
      const got = await (await googleFetch(this.account, 'DRAFTS', url.href, { method: 'GET', signal: this.controller.signal }, alive, this.o.backoff)).json() as any;
      const headers = new Map<string, string>((got?.message?.payload?.headers ?? []).map((h: any) => [String(h?.name).toLowerCase(), String(h?.value)]));
      const to = (headers.get('to') ?? '').split(',').map((a) => a.trim().replace(/^.*<([^>]+)>$/, '$1').toLowerCase()).filter(Boolean).sort();
      verified = got?.id === id && JSON.stringify(to) === JSON.stringify(p.draft.to.map((a) => a.toLowerCase()).sort())
        && (headers.get('subject') === p.draft.subject || headers.get('subject') === header(p.draft.subject));
    } catch (error) {
      if (coded(error, '') === 'DRAFTS_CANCELLED') throw error;
    }
    this.o.record?.({ id: randomUUID(), fp: p.fingerprint.slice(0, 12), recipients: p.draft.to.length, outcome: verified ? 'created' : 'unverified' });
    this.created = { id, fingerprint: p.fingerprint, verified, at: new Date(this.now()).toISOString() };
    if (!verified) throw new Error('DRAFTS_UNVERIFIED');
  }
}
