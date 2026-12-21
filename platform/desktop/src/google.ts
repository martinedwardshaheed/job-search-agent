/**
 * One Google account grant for one Desk capability (Calendar read, Drive backups...).
 * Same consent rules as the P4 Gmail connector: desktop OAuth with PKCE S256, a one-use
 * expiring state, a one-callback 127.0.0.1 listener, one requested scope, refresh token in
 * the OS vault and the access token in memory. Each capability has its own grant and vault
 * file, so revoking one never touches another. Error codes carry the capability's prefix.
 */
import { createHash, randomBytes } from 'node:crypto';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import type { Vault } from './gmail';

export interface OAuthEndpoints { auth: string; token: string; revoke: string; }
export type AccountStatus = 'not_configured' | 'disconnected' | 'connecting' | 'saved' | 'connected' | 'reconnect';
export interface GoogleAccountOptions {
  clientId: string | null;
  clientSecret?: string | null;
  endpoints: OAuthEndpoints;
  vault: Vault;
  open: (url: string) => Promise<void>;
  scope: string;
  prefix: string;            // e.g. CALENDAR: codes are CALENDAR_CONSENT_DENIED...
  label: string;             // shown on the loopback page
  consentTimeout?: number;
}
interface Stored { refresh: string; scopes: string[]; }

const b64url = (bytes: Buffer) => bytes.toString('base64url');
export const coded = (e: unknown, fallback: string) => {
  const m = (e as { message?: unknown })?.message;
  return typeof m === 'string' && /^[A-Z][A-Z0-9_]{1,48}$/.test(m) ? m : fallback;
};

export class GoogleAccount {
  status: AccountStatus;
  scopes: string[];
  private access: { token: string; expires: number } | null = null;
  private listener: http.Server | null = null;
  private cancelConsent: ((code: string) => void) | null = null;

  constructor(private readonly o: GoogleAccountOptions) {
    const stored = this.stored();
    this.scopes = stored?.scopes ?? [];
    this.status = !o.clientId ? 'not_configured' : stored ? 'saved' : 'disconnected';
  }

  private fail(code: string): never { throw new Error(`${this.o.prefix}_${code}`); }

  /** Consent in the default browser. Stores the grant only if the one scope was granted. */
  async connect(alive: () => void, signal: AbortSignal): Promise<void> {
    if (!this.o.clientId) this.fail('NOT_CONFIGURED');
    if (!this.o.vault.available()) this.fail('VAULT_UNAVAILABLE');
    const state = b64url(randomBytes(32));
    const verifier = b64url(randomBytes(48));
    const challenge = b64url(createHash('sha256').update(verifier).digest());
    const { redirect, code } = await this.listen(state);
    this.status = 'connecting';
    const url = new URL(this.o.endpoints.auth);
    url.search = new URLSearchParams({
      client_id: this.o.clientId!, redirect_uri: redirect, response_type: 'code', scope: this.o.scope,
      access_type: 'offline', prompt: 'consent', include_granted_scopes: 'false', state,
      code_challenge: challenge, code_challenge_method: 'S256',
    }).toString();
    let authCode: string;
    try {
      try { await this.o.open(url.href); } catch { this.fail('BROWSER_UNAVAILABLE'); }
      authCode = await code;
    } finally {
      this.closeListener();
      if (this.status === 'connecting') this.status = this.stored() ? 'saved' : 'disconnected';
    }
    alive();
    const token = await this.tokenRequest({ grant_type: 'authorization_code', code: authCode, code_verifier: verifier, redirect_uri: redirect }, signal);
    alive();
    const scopes = String(token.scope ?? '').split(/\s+/).filter(Boolean);
    if (!scopes.includes(this.o.scope)) {
      await this.revokeToken(String(token.refresh_token ?? token.access_token ?? '')).catch(() => undefined);
      this.status = 'disconnected';
      this.fail('SCOPE_DENIED');
    }
    if (typeof token.refresh_token !== 'string' || typeof token.access_token !== 'string') this.fail('TOKEN_FAILED');
    this.o.vault.set(JSON.stringify({ refresh: token.refresh_token, scopes } satisfies Stored));
    this.scopes = scopes;
    this.access = { token: token.access_token as string, expires: Date.now() + 1000 * Math.max(0, Number(token.expires_in ?? 0) - 60) };
    this.status = 'connected';
  }

  /** A current access token, refreshed from the vault when needed. A dead grant asks for a new consent. */
  async token(signal: AbortSignal, alive: () => void): Promise<string> {
    if (this.access && Date.now() < this.access.expires) return this.access.token;
    const stored = this.stored();
    if (!stored) { if (this.status === 'saved' || this.status === 'connected') this.status = 'reconnect'; this.fail('RECONNECT_REQUIRED'); }
    try {
      const token = await this.tokenRequest({ grant_type: 'refresh_token', refresh_token: stored!.refresh }, signal);
      alive();
      if (typeof token.access_token !== 'string') this.fail('TOKEN_FAILED');
      if (typeof token.scope === 'string' && !token.scope.split(/\s+/).includes(this.o.scope)) this.fail('INVALID_GRANT');
      this.access = { token: token.access_token as string, expires: Date.now() + 1000 * Math.max(0, Number(token.expires_in ?? 0) - 60) };
      this.status = 'connected';
      return this.access.token;
    } catch (error) {
      if (coded(error, '') === `${this.o.prefix}_INVALID_GRANT`) {
        this.o.vault.delete();
        this.access = null; this.scopes = [];
        this.status = 'reconnect';
        this.fail('RECONNECT_REQUIRED');
      }
      throw error;
    }
  }

  /** After a 401: the access token is no longer accepted; the next token() refreshes. */
  invalidate(): void { this.access = null; }

  async disconnect(revoke: boolean): Promise<string | null> {
    this.cancel();
    const token = this.stored()?.refresh ?? this.access?.token ?? '';
    this.access = null; this.scopes = [];
    this.o.vault.delete();
    this.status = this.o.clientId ? 'disconnected' : 'not_configured';
    if (!revoke) return null;
    try { await this.revokeToken(token); return null; } catch { return `${this.o.prefix}_REVOKE_FAILED`; }
  }

  cancel(code = 'CANCELLED'): void {
    this.cancelConsent?.(`${this.o.prefix}_${code}`);
    this.closeListener();
    if (this.status === 'connecting') this.status = this.stored() ? 'saved' : 'disconnected';
  }

  // ------------------------------------------------------------ internals
  private listen(state: string): Promise<{ redirect: string; code: Promise<string> }> {
    const deadline = Date.now() + (this.o.consentTimeout ?? 300000);
    let settle!: (value: string) => void, reject!: (e: Error) => void;
    const code = new Promise<string>((res, rej) => { settle = res; reject = rej; });
    code.catch(() => undefined);
    let expected: string | null = state;
    const p = this.o.prefix;
    const server = http.createServer((req, res) => {
      const port = (server.address() as AddressInfo).port;
      const page = (status: number, text: string) => {
        res.writeHead(status, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store', 'Content-Security-Policy': "default-src 'none'", 'Referrer-Policy': 'no-referrer' });
        res.end(`<!doctype html><title>The Desk</title><p>${text}</p>`);
      };
      const url = new URL(req.url ?? '/', `http://127.0.0.1:${port}`);
      if (req.method !== 'GET' || url.pathname !== '/oauth2callback' || req.headers.host !== `127.0.0.1:${port}`) return page(404, 'Not found.');
      if (expected === null || url.searchParams.get('state') !== expected) return page(400, 'This sign-in link is not the one The Desk is waiting for.');
      expected = null;
      if (Date.now() > deadline) { page(400, 'This sign-in request expired. Start again in The Desk.'); reject(new Error(`${p}_CONSENT_EXPIRED`)); return; }
      const error = url.searchParams.get('error');
      const value = url.searchParams.get('code');
      if (error) { page(200, 'Access was not granted. You can close this window.'); reject(new Error(error === 'access_denied' ? `${p}_CONSENT_DENIED` : `${p}_CONSENT_FAILED`)); return; }
      if (!value) { page(400, 'No authorization code was returned.'); reject(new Error(`${p}_CONSENT_FAILED`)); return; }
      page(200, `${this.o.label} is connected to The Desk. You can close this window.`);
      settle(value);
    });
    const timer = setTimeout(() => { expected = null; reject(new Error(`${p}_CONSENT_EXPIRED`)); this.closeListener(); }, Math.max(0, deadline - Date.now()));
    timer.unref?.();
    code.finally(() => clearTimeout(timer)).catch(() => undefined);
    this.cancelConsent = (c) => { expected = null; reject(new Error(c)); };
    this.listener = server;
    return new Promise((resolve, rej) => {
      server.once('error', () => rej(new Error(`${p}_LISTENER_FAILED`)));
      server.listen(0, '127.0.0.1', () => resolve({ redirect: `http://127.0.0.1:${(server.address() as AddressInfo).port}/oauth2callback`, code }));
    });
  }

  private closeListener(): void {
    const server = this.listener;
    this.listener = null;
    this.cancelConsent = null;
    if (server) { server.close(); server.closeAllConnections?.(); }
  }

  private stored(): Stored | null {
    try {
      const raw = this.o.vault.available() ? this.o.vault.get() : null;
      const data = raw ? JSON.parse(raw) : null;
      return data && typeof data.refresh === 'string' && Array.isArray(data.scopes) ? data : null;
    } catch { return null; }
  }

  private async tokenRequest(body: Record<string, string>, signal: AbortSignal): Promise<Record<string, unknown>> {
    const form = new URLSearchParams({ client_id: this.o.clientId!, ...(this.o.clientSecret ? { client_secret: this.o.clientSecret } : {}), ...body });
    let res: Response;
    try {
      res = await fetch(this.o.endpoints.token, { method: 'POST', body: form, redirect: 'error', signal, headers: { 'Content-Type': 'application/x-www-form-urlencoded' } });
    } catch (e) { return this.fail((e as Error)?.name === 'AbortError' ? 'CANCELLED' : 'TOKEN_FAILED'); }
    const data = await res.json().catch(() => ({})) as Record<string, unknown>;
    if (!res.ok) return this.fail(data.error === 'invalid_grant' ? 'INVALID_GRANT' : 'TOKEN_FAILED');
    return data;
  }

  private async revokeToken(token: string): Promise<void> {
    if (!token) return;
    const res = await fetch(this.o.endpoints.revoke, { method: 'POST', body: new URLSearchParams({ token }), redirect: 'error', headers: { 'Content-Type': 'application/x-www-form-urlencoded' } });
    if (!res.ok) this.fail('REVOKE_FAILED');
  }
}

/** Bounded GET/POST against a Google API with the account's token: one refresh on 401, two back-offs on 429. */
export async function googleFetch(account: GoogleAccount, prefix: string, url: string, init: RequestInit & { signal: AbortSignal },
  alive: () => void, backoff = 500): Promise<Response> {
  for (let attempt = 0, refreshed = false; ; attempt++) {
    alive();
    const token = await account.token(init.signal, alive);
    let res: Response;
    try {
      res = await fetch(url, { ...init, redirect: 'error', headers: { ...(init.headers as Record<string, string> | undefined), Authorization: `Bearer ${token}` } });
    } catch (e) { throw new Error((e as Error)?.name === 'AbortError' ? `${prefix}_CANCELLED` : `${prefix}_UNAVAILABLE`); }
    alive();
    if (res.status === 401 && !refreshed) { refreshed = true; account.invalidate(); continue; }
    if (res.status === 429 && attempt < 2) { await new Promise((r) => setTimeout(r, backoff * (attempt + 1))); continue; }
    if (res.status === 401) { account.status = 'reconnect'; throw new Error(`${prefix}_RECONNECT_REQUIRED`); }
    if (res.status === 403) throw new Error(`${prefix}_SCOPE_DENIED`);
    if (res.status === 429) throw new Error(`${prefix}_THROTTLED`);
    if (!res.ok) throw new Error(`${prefix}_UNAVAILABLE`);
    return res;
  }
}

export const GOOGLE_APIS = {
  auth: 'https://accounts.google.com/o/oauth2/v2/auth',
  token: 'https://oauth2.googleapis.com/token',
  revoke: 'https://oauth2.googleapis.com/revoke',
  calendar: 'https://www.googleapis.com/calendar/v3',
  drive: 'https://www.googleapis.com',
  gmail: 'https://gmail.googleapis.com',
};
/** Test overrides (DESK_GOOGLE_ENDPOINTS) must all be loopback. A service a test leaves out points
 *  at a closed loopback port, never at Google, so test tokens can never reach a real service. */
export function apisFrom(raw: string | undefined): typeof GOOGLE_APIS {
  if (!raw) return GOOGLE_APIS;
  let parsed: Record<string, unknown>;
  try { parsed = JSON.parse(raw); } catch { throw new Error('GOOGLE_CONFIG_INVALID'); }
  const out = { ...GOOGLE_APIS };
  for (const key of Object.keys(GOOGLE_APIS) as (keyof typeof GOOGLE_APIS)[]) {
    const value = parsed[key] ?? (['auth', 'token', 'revoke'].includes(key) ? undefined : 'http://127.0.0.1:9/');
    if (typeof value !== 'string') throw new Error('GOOGLE_CONFIG_INVALID');
    const url = new URL(value);
    if (url.protocol !== 'http:' || url.hostname !== '127.0.0.1') throw new Error('GOOGLE_CONFIG_INVALID');
    out[key] = url.href.replace(/\/$/, '');
  }
  return out;
}
