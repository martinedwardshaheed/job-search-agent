/**
 * P4 read-only Gmail connector, owned by Host.
 *
 * Consent: desktop OAuth with PKCE (S256) and a one-use, expiring state value. The
 * authorization page opens in the default browser; an ephemeral listener on
 * 127.0.0.1 receives exactly one matching callback and then closes. Only
 * gmail.readonly is requested. The refresh token goes to the OS vault; the access
 * token lives in memory only. Nothing here is logged.
 *
 * Use: Google's Gmail MCP endpoint over Streamable HTTP. The endpoint and the token
 * are host configuration, never renderer, runtime or email input. Each session lists
 * the tools and calls only the pinned read tools; every other tool (send, draft,
 * label, trash, filters...) is disabled. Mail is triaged locally by inbox.ts, which
 * cannot act on anything it reads.
 */
import { createHash, randomBytes } from 'node:crypto';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import type { GmailAction, GmailSnapshot } from './contracts';
import { triage, type RawMessage } from './inbox';

export const READONLY_SCOPE = 'https://www.googleapis.com/auth/gmail.readonly';
export const GOOGLE = {
  auth: 'https://accounts.google.com/o/oauth2/v2/auth',
  token: 'https://oauth2.googleapis.com/token',
  revoke: 'https://oauth2.googleapis.com/revoke',
  mcp: 'https://gmailmcp.googleapis.com/mcp/v1',
};
/** The only tools the Desk calls (Gmail MCP reference, toolset /mcp/v1). */
export const READ_TOOLS = ['search_threads', 'get_thread'] as const;
const PROTOCOL = '2025-06-18';
const MAX_THREADS = 20;
const MAX_BODY = 8000;

export interface Vault { get(): string | null; set(value: string): void; delete(): void; available(): boolean; }
export class MemoryVault implements Vault {
  private value: string | null = null;
  get() { return this.value; }
  set(value: string) { this.value = value; }
  delete() { this.value = null; }
  available() { return true; }
}

export interface GmailOptions {
  clientId: string | null;
  clientSecret?: string | null;     // Google desktop clients carry a non-confidential secret
  endpoints?: typeof GOOGLE;
  vault: Vault;
  open: (url: string) => Promise<void>;
  consentTimeout?: number;
  days?: number;
  backoff?: number;
}

const b64url = (bytes: Buffer) => bytes.toString('base64url');
const fail = (code: string): never => { throw new Error(code); };
const codeOf = (e: unknown) => {
  const m = (e as { message?: unknown })?.message;
  return typeof m === 'string' && /^[A-Z][A-Z0-9_]{1,48}$/.test(m) ? m : 'GMAIL_ERROR';
};

/** Endpoint overrides are for tests only and must all be loopback. */
export function endpointsFrom(raw: string | undefined): typeof GOOGLE {
  if (!raw) return GOOGLE;
  let parsed: Record<string, unknown>;
  try { parsed = JSON.parse(raw); } catch { return fail('GMAIL_CONFIG_INVALID'); }
  const out = { ...GOOGLE };
  for (const key of Object.keys(GOOGLE) as (keyof typeof GOOGLE)[]) {
    const value = parsed[key];
    if (typeof value !== 'string') fail('GMAIL_CONFIG_INVALID');
    const url = new URL(value as string);
    if (url.protocol !== 'http:' || url.hostname !== '127.0.0.1') fail('GMAIL_CONFIG_INVALID');
    out[key] = url.href;
  }
  return out;
}

interface Stored { refresh: string; scopes: string[]; }
interface Session { id: string | null; search: { query: string; limit: string | null }; thread: string; }

export class GmailConnector {
  private status: GmailSnapshot['status'];
  private scopes: string[] = [];
  private tools: string[] = [];
  private disabledTools = 0;
  private busy = false;
  private lastError: string | null = null;
  private items: GmailSnapshot['items'] = null;
  private readAt: string | null = null;
  private access: { token: string; expires: number } | null = null;
  private session: Session | null = null;
  private generation = 0;
  private controller = new AbortController();
  private listener: http.Server | null = null;
  private cancelConsent: ((code: string) => void) | null = null;
  private rpcId = 0;
  private readonly endpoints: typeof GOOGLE;

  constructor(private readonly options: GmailOptions) {
    this.endpoints = options.endpoints ?? GOOGLE;
    const stored = this.stored();
    this.scopes = stored?.scopes ?? [];
    this.status = !options.clientId ? 'not_configured' : stored ? 'saved' : 'disconnected';
  }

  snapshot(): GmailSnapshot {
    return { status: this.status, scopes: [...this.scopes], tools: [...this.tools], disabledTools: this.disabledTools,
      busy: this.busy, lastError: this.lastError, items: this.items ? structuredClone(this.items) : null, readAt: this.readAt };
  }

  async act(action: GmailAction): Promise<GmailSnapshot> {
    if (action === 'cancel') { this.cancel('GMAIL_CANCELLED'); return this.snapshot(); }
    if (action === 'disconnect' || action === 'revoke') { await this.disconnect(action === 'revoke'); return this.snapshot(); }
    if (!this.options.clientId) fail('GMAIL_NOT_CONFIGURED');
    if (this.busy) fail('GMAIL_BUSY');
    this.busy = true;
    const generation = this.generation;
    try {
      if (action === 'connect') await this.connect(generation);
      else if (action === 'read') await this.read(generation);
      else fail('INVALID_REQUEST');
      this.lastError = null;
    } catch (error) {
      if (generation === this.generation) this.lastError = codeOf(error);
      throw new Error(codeOf(error));
    } finally {
      if (generation === this.generation) this.busy = false;
    }
    return this.snapshot();
  }

  /** Lock screen, shell close: stop consent and in-flight reads. Saved consent stays. */
  cancel(code = 'GMAIL_CANCELLED'): void {
    this.generation += 1;
    this.controller.abort();
    this.controller = new AbortController();
    this.cancelConsent?.(code);
    this.closeListener();
    this.busy = false;
    this.session = null;
    if (this.status === 'connecting') this.status = this.stored() ? 'saved' : 'disconnected';
  }

  // ------------------------------------------------------------ consent
  private async connect(generation: number): Promise<void> {
    if (!this.options.vault.available()) fail('GMAIL_VAULT_UNAVAILABLE');
    const state = b64url(randomBytes(32));
    const verifier = b64url(randomBytes(48));
    const challenge = b64url(createHash('sha256').update(verifier).digest());
    const { redirect, code } = await this.listen(state);
    this.status = 'connecting';
    const url = new URL(this.endpoints.auth);
    url.search = new URLSearchParams({
      client_id: this.options.clientId!, redirect_uri: redirect, response_type: 'code', scope: READONLY_SCOPE,
      access_type: 'offline', prompt: 'consent', include_granted_scopes: 'false', state,
      code_challenge: challenge, code_challenge_method: 'S256',
    }).toString();
    try {
      await this.options.open(url.href);
    } catch {
      this.cancel('GMAIL_BROWSER_UNAVAILABLE');
      fail('GMAIL_BROWSER_UNAVAILABLE');
    }
    let authCode: string;
    try {
      authCode = await code;
    } finally {
      this.closeListener();
      if (this.status === 'connecting') this.status = this.stored() ? 'saved' : 'disconnected';
    }
    this.alive(generation);
    const token = await this.tokenRequest({ grant_type: 'authorization_code', code: authCode, code_verifier: verifier, redirect_uri: redirect });
    this.alive(generation);
    const scopes = String(token.scope ?? '').split(/\s+/).filter(Boolean);
    if (!scopes.includes(READONLY_SCOPE)) {
      // Partial consent: nothing supported was granted. Keep nothing.
      await this.revokeToken(String(token.refresh_token ?? token.access_token ?? '')).catch(() => undefined);
      this.status = 'disconnected';
      fail('GMAIL_SCOPE_DENIED');
    }
    if (typeof token.refresh_token !== 'string' || typeof token.access_token !== 'string') fail('GMAIL_TOKEN_FAILED');
    this.options.vault.set(JSON.stringify({ refresh: token.refresh_token as string, scopes } satisfies Stored));
    this.scopes = scopes;
    this.access = { token: token.access_token as string, expires: Date.now() + 1000 * Math.max(0, Number(token.expires_in ?? 0) - 60) };
    this.items = null; this.readAt = null;
    await this.open(generation);
  }

  /** One listener, one matching callback, then closed. Wrong state is ignored, not consumed. */
  private listen(state: string): Promise<{ redirect: string; code: Promise<string> }> {
    const deadline = Date.now() + (this.options.consentTimeout ?? 300000);
    let settle!: (value: string) => void, reject!: (e: Error) => void;
    const code = new Promise<string>((res, rej) => { settle = res; reject = rej; });
    code.catch(() => undefined);
    let expected: string | null = state;
    const server = http.createServer((req, res) => {
      const port = (server.address() as AddressInfo).port;
      const page = (status: number, text: string) => {
        res.writeHead(status, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store', 'Content-Security-Policy': "default-src 'none'", 'Referrer-Policy': 'no-referrer' });
        res.end(`<!doctype html><title>The Desk</title><p>${text}</p>`);
      };
      const url = new URL(req.url ?? '/', `http://127.0.0.1:${port}`);
      if (req.method !== 'GET' || url.pathname !== '/oauth2callback' || req.headers.host !== `127.0.0.1:${port}`) return page(404, 'Not found.');
      if (expected === null || url.searchParams.get('state') !== expected) return page(400, 'This sign-in link is not the one The Desk is waiting for.');
      expected = null;                                         // one use
      if (Date.now() > deadline) { page(400, 'This sign-in request expired. Start again in The Desk.'); reject(new Error('GMAIL_CONSENT_EXPIRED')); return; }
      const error = url.searchParams.get('error');
      const value = url.searchParams.get('code');
      if (error) { page(200, 'Access was not granted. You can close this window.'); reject(new Error(error === 'access_denied' ? 'GMAIL_CONSENT_DENIED' : 'GMAIL_CONSENT_FAILED')); return; }
      if (!value) { page(400, 'No authorization code was returned.'); reject(new Error('GMAIL_CONSENT_FAILED')); return; }
      page(200, 'Gmail read access is connected to The Desk. You can close this window.');
      settle(value);
    });
    const timer = setTimeout(() => { expected = null; reject(new Error('GMAIL_CONSENT_EXPIRED')); this.closeListener(); }, Math.max(0, deadline - Date.now()));
    timer.unref?.();
    code.finally(() => clearTimeout(timer)).catch(() => undefined);
    this.cancelConsent = (c) => { expected = null; reject(new Error(c)); };
    this.listener = server;
    return new Promise((resolve, rej) => {
      server.once('error', () => rej(new Error('GMAIL_LISTENER_FAILED')));
      server.listen(0, '127.0.0.1', () => resolve({ redirect: `http://127.0.0.1:${(server.address() as AddressInfo).port}/oauth2callback`, code }));
    });
  }

  private closeListener(): void {
    const server = this.listener;
    this.listener = null;
    this.cancelConsent = null;
    if (server) { server.close(); server.closeAllConnections?.(); }
  }

  // ------------------------------------------------------------ tokens
  private stored(): Stored | null {
    try {
      const raw = this.options.vault.available() ? this.options.vault.get() : null;
      const data = raw ? JSON.parse(raw) : null;
      return data && typeof data.refresh === 'string' && Array.isArray(data.scopes) ? data : null;
    } catch { return null; }
  }

  private async tokenRequest(body: Record<string, string>): Promise<Record<string, unknown>> {
    const form = new URLSearchParams({ client_id: this.options.clientId!, ...(this.options.clientSecret ? { client_secret: this.options.clientSecret } : {}), ...body });
    let res: Response;
    try {
      res = await fetch(this.endpoints.token, { method: 'POST', body: form, redirect: 'error', signal: this.controller.signal, headers: { 'Content-Type': 'application/x-www-form-urlencoded' } });
    } catch (e) { return fail((e as Error)?.name === 'AbortError' ? 'GMAIL_CANCELLED' : 'GMAIL_TOKEN_FAILED'); }
    const data = await res.json().catch(() => ({})) as Record<string, unknown>;
    if (!res.ok) return fail(data.error === 'invalid_grant' ? 'GMAIL_INVALID_GRANT' : 'GMAIL_TOKEN_FAILED');
    return data;
  }

  /** A fresh access token from the vault's refresh token. A dead grant needs a new consent. */
  private async refresh(generation: number): Promise<void> {
    const stored = this.stored() ?? fail('GMAIL_RECONNECT_REQUIRED');
    try {
      const token = await this.tokenRequest({ grant_type: 'refresh_token', refresh_token: stored!.refresh });
      this.alive(generation);
      if (typeof token.access_token !== 'string') fail('GMAIL_TOKEN_FAILED');
      if (typeof token.scope === 'string' && !token.scope.split(/\s+/).includes(READONLY_SCOPE)) fail('GMAIL_INVALID_GRANT');
      this.access = { token: token.access_token as string, expires: Date.now() + 1000 * Math.max(0, Number(token.expires_in ?? 0) - 60) };
    } catch (error) {
      if (codeOf(error) === 'GMAIL_INVALID_GRANT') {
        this.options.vault.delete();
        this.access = null; this.session = null; this.items = null;
        this.status = 'reconnect';
        fail('GMAIL_RECONNECT_REQUIRED');
      }
      throw error;
    }
  }

  private async revokeToken(token: string): Promise<void> {
    if (!token) return;
    const res = await fetch(this.endpoints.revoke, { method: 'POST', body: new URLSearchParams({ token }), redirect: 'error', headers: { 'Content-Type': 'application/x-www-form-urlencoded' } });
    if (!res.ok) fail('GMAIL_REVOKE_FAILED');
  }

  private async disconnect(revoke: boolean): Promise<void> {
    const stored = this.stored();
    this.cancel('GMAIL_CANCELLED');
    const token = stored?.refresh ?? this.access?.token ?? '';
    this.access = null; this.session = null; this.items = null; this.readAt = null;
    this.tools = []; this.disabledTools = 0; this.scopes = [];
    this.options.vault.delete();
    this.status = this.options.clientId ? 'disconnected' : 'not_configured';
    this.lastError = null;
    if (revoke) {
      try { await this.revokeToken(token); } catch { this.lastError = 'GMAIL_REVOKE_FAILED'; }
    }
  }

  private alive(generation: number): void {
    if (generation !== this.generation) fail('GMAIL_CANCELLED');
  }

  // ------------------------------------------------------------ MCP
  private async rpc(generation: number, method: string, params: object | undefined, notify = false): Promise<any> {
    if (!this.access || Date.now() >= this.access.expires) await this.refresh(generation);
    for (let attempt = 0, refreshed = false; ; attempt++) {
      this.alive(generation);
      const id = ++this.rpcId;
      let res: Response;
      try {
        res = await fetch(this.endpoints.mcp, {
          method: 'POST', redirect: 'error', signal: this.controller.signal,
          headers: {
            Authorization: `Bearer ${this.access!.token}`, 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream',
            'MCP-Protocol-Version': PROTOCOL, ...(this.session?.id ? { 'Mcp-Session-Id': this.session.id } : {}),
          },
          body: JSON.stringify(notify ? { jsonrpc: '2.0', method, ...(params ? { params } : {}) } : { jsonrpc: '2.0', id, method, ...(params ? { params } : {}) }),
        });
      } catch (e) { return fail((e as Error)?.name === 'AbortError' ? 'GMAIL_CANCELLED' : 'GMAIL_UNAVAILABLE'); }
      this.alive(generation);
      if (res.status === 401 && !refreshed) {            // an expired token: refresh once, then this safe read again
        refreshed = true;
        await this.refresh(generation);
        continue;
      }
      if (res.status === 429 && attempt < 2) {            // bounded back-off on reads
        await new Promise((r) => setTimeout(r, (this.options.backoff ?? 500) * (attempt + 1)));
        continue;
      }
      if (res.status === 401) fail('GMAIL_RECONNECT_REQUIRED');
      if (res.status === 403) fail('GMAIL_SCOPE_DENIED');
      if (res.status === 429) fail('GMAIL_THROTTLED');
      if (!res.ok) fail('GMAIL_UNAVAILABLE');
      const session = res.headers.get('mcp-session-id');
      if (session && method === 'initialize') this.session = { ...(this.session ?? { search: { query: '', limit: null }, thread: '' }), id: session };
      if (notify) return null;
      const text = await res.text();
      const message = (res.headers.get('content-type') ?? '').includes('text/event-stream')
        ? text.split(/\r?\n/).filter((l) => l.startsWith('data:')).map((l) => { try { return JSON.parse(l.slice(5)); } catch { return null; } }).find((m) => m?.id === id)
        : (() => { try { return JSON.parse(text); } catch { return null; } })();
      if (!message || message.id !== id) fail('GMAIL_PROTOCOL_ERROR');
      if (message.error) fail('GMAIL_TOOL_ERROR');
      return message.result;
    }
  }

  /** Initialize, list tools, keep only the pinned read tools whose inputs the Desk can fill. */
  private async open(generation: number): Promise<void> {
    this.session = null;
    await this.rpc(generation, 'initialize', { protocolVersion: PROTOCOL, capabilities: {}, clientInfo: { name: 'the-desk', version: '0.1.0' } });
    await this.rpc(generation, 'notifications/initialized', undefined, true);
    const tools: { name?: unknown; inputSchema?: { properties?: Record<string, { type?: string }> } }[] = [];
    let cursor: string | undefined;
    for (let page = 0; page < 10; page++) {
      const result = await this.rpc(generation, 'tools/list', cursor ? { cursor } : {});
      tools.push(...(Array.isArray(result?.tools) ? result.tools : []));
      cursor = typeof result?.nextCursor === 'string' ? result.nextCursor : undefined;
      if (!cursor) break;
    }
    const byName = new Map(tools.filter((t) => typeof t.name === 'string').map((t) => [t.name as string, t]));
    const prop = (tool: typeof tools[number] | undefined, names: string[], type: string) => {
      const props = tool?.inputSchema?.properties ?? {};
      return names.find((n) => props[n] && (props[n].type === undefined || props[n].type === type)) ?? null;
    };
    const search = byName.get('search_threads'), thread = byName.get('get_thread');
    const query = prop(search, ['query', 'q'], 'string');
    const limit = prop(search, ['pageSize', 'maxResults', 'max_results', 'limit'], 'integer') ?? prop(search, ['pageSize', 'maxResults', 'max_results', 'limit'], 'number');
    const threadId = prop(thread, ['threadId', 'thread_id', 'id'], 'string');
    this.disabledTools = [...byName.keys()].filter((n) => !(READ_TOOLS as readonly string[]).includes(n)).length;
    if (!query || !threadId) {
      this.tools = []; this.status = 'incompatible';
      fail('GMAIL_TOOLS_INCOMPATIBLE');
    }
    // initialize may have set the server's session id (TS cannot see that through the awaits).
    this.session = { id: (this.session as Session | null)?.id ?? null, search: { query: query!, limit }, thread: threadId! };
    this.tools = [...READ_TOOLS];
    this.status = 'connected';
  }

  private async call(generation: number, name: typeof READ_TOOLS[number], args: Record<string, unknown>): Promise<any> {
    const result = await this.rpc(generation, 'tools/call', { name, arguments: args });
    if (result?.isError) fail('GMAIL_TOOL_ERROR');
    if (result?.structuredContent && typeof result.structuredContent === 'object') return result.structuredContent;
    const text = (Array.isArray(result?.content) ? result.content : []).filter((c: any) => c?.type === 'text').map((c: any) => c.text).join('');
    try { return JSON.parse(text); } catch { return fail('GMAIL_PROTOCOL_ERROR'); }
  }

  // ------------------------------------------------------------ read
  private async read(generation: number): Promise<void> {
    if (!this.session) await this.open(generation);
    const s = this.session!;
    const days = this.options.days ?? 14;
    const query = `newer_than:${days}d -category:promotions -category:social (application OR applying OR interview OR assessment OR offer OR recruiter OR position OR role OR vacancy)`;
    const found = await this.call(generation, 'search_threads', { [s.search.query]: query, ...(s.search.limit ? { [s.search.limit]: MAX_THREADS } : {}) });
    const list = (pick(found, ['threads', 'items', 'results']) ?? []) as any[];
    const ids = list.map((t) => str(t?.id ?? t?.threadId)).filter(Boolean).slice(0, MAX_THREADS);
    const messages: RawMessage[] = [];
    for (const id of ids) {
      const thread = await this.call(generation, 'get_thread', { [s.thread]: id });
      const all = (pick(thread, ['messages']) ?? []) as any[];
      const last = all.at(-1);
      if (last) messages.push(toMessage(last, id));
    }
    this.alive(generation);
    this.items = triage(messages);
    this.readAt = new Date().toISOString();
  }
}

function pick(value: any, keys: string[]): unknown {
  for (const k of keys) if (Array.isArray(value?.[k])) return value[k];
  return null;
}
const str = (v: unknown) => (typeof v === 'string' ? v : typeof v === 'number' ? String(v) : '');
function header(m: any, name: string): string {
  const direct = m?.[name] ?? m?.[name.toLowerCase()];
  if (typeof direct === 'string') return direct;
  const list = (m?.headers ?? m?.payload?.headers ?? []) as { name?: string; value?: string }[];
  return list.find((h) => h?.name?.toLowerCase() === name.toLowerCase())?.value ?? '';
}
function toMessage(m: any, threadId: string): RawMessage {
  const body = str(m?.body ?? m?.text ?? m?.plainBody ?? m?.plaintextBody ?? m?.snippet).slice(0, MAX_BODY);
  const date = header(m, 'Date') || str(m?.internalDate) || null;
  return { id: str(m?.id) || threadId, from: header(m, 'From'), subject: header(m, 'Subject'), date, body };
}
