/**
 * P10 phone view: a read-only status page for the person's own phone on the same network.
 *
 * Off by default. When the person turns it on, an HTTPS server listens on one private LAN address
 * with a self-signed certificate; the Desk shows its SHA-256 fingerprint to compare on the phone.
 * Pairing needs a one-time code shown in the Desk (5 minutes, 5 tries, one use). A paired phone
 * holds a random 256-bit device token in an HttpOnly, Secure, SameSite=Strict cookie; the Desk
 * keeps only its SHA-256 and can revoke each device. The page has no actions: no approvals,
 * nothing that starts, stops or sends anything, and no provider credential ever leaves the Desk.
 */
import { createHash, randomBytes, randomUUID, timingSafeEqual } from 'node:crypto';
import https from 'node:https';
import type { IncomingMessage, ServerResponse } from 'node:http';
import os from 'node:os';
import type { PhoneDevice, PhoneSnapshot, PhoneStatus } from './contracts';
import type { Vault } from './gmail';
import { selfSigned, stillValid, type SelfSigned } from './x509';
import { formatTime } from './when';

const CODE_ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789';   // no 0/O, 1/I/L
const CODE_MS = 5 * 60 * 1000, CODE_TRIES = 5, MAX_DEVICES = 5, DEVICE_DAYS = 30, BODY_LIMIT = 2048;
const COOKIE = 'desk_device';
const sha = (s: string) => createHash('sha256').update(s).digest('hex');

interface StoredDevice extends PhoneDevice { hash: string; }
interface Stored { tls: SelfSigned | null; devices: StoredDevice[]; }

export interface PhoneOptions {
  vault: Vault;
  /** What the page shows; called on every request so it is always current. */
  status: () => PhoneStatus;
  /** Test seam: listen on loopback. Host only sets it from DESK_PHONE_BIND=127.0.0.1. */
  bind?: string;
  now?: () => number;
}

/** A private IPv4 address of this computer (10/8, 172.16/12, 192.168/16), or null. */
export function lanAddress(): string | null {
  for (const list of Object.values(os.networkInterfaces())) {
    for (const a of list ?? []) {
      if (a.family !== 'IPv4' || a.internal) continue;
      const [x, y] = a.address.split('.').map(Number);
      if (x === 10 || (x === 172 && y >= 16 && y <= 31) || (x === 192 && y === 168)) return a.address;
    }
  }
  return null;
}

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const CSS = `body{font:16px/1.45 system-ui,sans-serif;margin:0;padding:20px;color:#1d1c2e;background:#f6f6fb}
h1{font-size:1.25rem;margin:0 0 4px}p.muted{color:#55546a;margin:4px 0 16px}ul{list-style:none;padding:0;margin:0}
li{background:#fff;border:1px solid #e0e2ed;border-radius:10px;padding:10px 12px;margin:8px 0}
li b{display:block;font-size:.8rem;text-transform:uppercase;letter-spacing:.04em;color:#4b47a8}
form{display:grid;gap:10px;max-width:22rem}input{font:inherit;padding:10px;border:1px solid #c9ced8;border-radius:8px}
button{font:inherit;padding:10px 14px;border-radius:8px;border:1px solid #4b47a8;background:#4b47a8;color:#fff}
.forget button{background:#fff;color:#4b47a8;margin-top:24px}.error{color:#a3242b}`;
const page = (title: string, body: string, refresh = false) => `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">${refresh ? '<meta http-equiv="refresh" content="30">' : ''}
<title>${esc(title)}</title><link rel="stylesheet" href="/style.css"></head><body>${body}</body></html>`;
const KIND: Record<string, string> = { deadline: 'Deadline', event: 'Event', decision: 'Decision', security_check: 'Security check',
  recovery: 'Recovery', stopped: 'Stopped', connection: 'Connection', warning: 'Warning' };

export class PhoneServer {
  private server: https.Server | null = null;
  private address: string | null = null;
  private port: number | null = null;
  private code: { value: string; expires: number; tries: number } | null = null;
  private lastError: string | null = null;
  private now: () => number;

  constructor(private readonly o: PhoneOptions) { this.now = o.now ?? Date.now; }

  private load(): Stored {
    try {
      const raw = this.o.vault.get();
      const s = raw ? JSON.parse(raw) as Stored : null;
      if (s && Array.isArray(s.devices)) return { tls: s.tls ?? null, devices: s.devices.filter((d) => Date.parse(d.expires) > this.now()) };
    } catch { /* unreadable: start clean */ }
    return { tls: null, devices: [] };
  }
  private save(s: Stored): void { this.o.vault.set(JSON.stringify(s)); }

  snapshot(): PhoneSnapshot {
    const s = this.load();
    const code = this.code && this.code.expires > this.now() && this.code.tries < CODE_TRIES ? this.code : null;
    return {
      status: this.server ? 'on' : 'off', url: this.server ? `https://${this.address}:${this.port}/` : null,
      fingerprint: this.server ? s.tls?.fingerprint ?? null : null, lastError: this.lastError,
      code: code ? { value: code.value, expires: new Date(code.expires).toISOString() } : null,
      devices: s.devices.map(({ hash: _hash, ...d }) => d),
    };
  }

  async start(): Promise<PhoneSnapshot> {
    if (this.server) return this.snapshot();
    if (!this.o.vault.available()) { this.lastError = 'PHONE_VAULT_UNAVAILABLE'; throw new Error(this.lastError); }
    const address = this.o.bind === '127.0.0.1' ? '127.0.0.1' : lanAddress();
    if (!address) { this.lastError = 'PHONE_NO_NETWORK'; throw new Error(this.lastError); }
    const s = this.load();
    if (!s.tls || !stillValid(s.tls, address)) { s.tls = selfSigned(address); s.devices = []; this.save(s); }   // a new certificate means pairing again
    const server = https.createServer({ key: s.tls.key, cert: s.tls.cert, minVersion: 'TLSv1.2' }, (req, res) => { void this.handle(req, res); });
    server.headersTimeout = 10_000; server.requestTimeout = 10_000;
    await new Promise<void>((resolve, reject) => { server.once('error', reject); server.listen(0, address, () => resolve()); }).catch((e) => {
      this.lastError = 'PHONE_LISTEN_FAILED'; throw Object.assign(new Error(this.lastError), { cause: e });
    });
    this.server = server; this.address = address; this.port = (server.address() as { port: number }).port;
    this.lastError = null;
    return this.snapshot();
  }

  async stop(): Promise<PhoneSnapshot> {
    const server = this.server;
    this.server = null; this.code = null;
    if (server) { server.closeAllConnections(); await new Promise((r) => server.close(() => r(null))); }
    return this.snapshot();
  }

  newCode(): PhoneSnapshot {
    if (!this.server) throw new Error('PHONE_OFF');
    const bytes = randomBytes(10);
    this.code = { value: [...bytes].map((b) => CODE_ALPHABET[b % CODE_ALPHABET.length]).join(''), expires: this.now() + CODE_MS, tries: 0 };
    return this.snapshot();
  }

  revoke(id: string): PhoneSnapshot {
    const s = this.load();
    if (!s.devices.some((d) => d.id === id)) throw new Error('PHONE_DEVICE_UNKNOWN');
    s.devices = s.devices.filter((d) => d.id !== id); this.save(s);
    return this.snapshot();
  }

  /** Forgets every device and the certificate: the next start makes a new one. */
  reset(): Promise<PhoneSnapshot> { this.o.vault.delete(); return this.stop(); }

  private device(req: IncomingMessage): StoredDevice | null {
    const token = /(?:^|;\s*)desk_device=([A-Za-z0-9_-]{43})(?:;|$)/.exec(req.headers.cookie ?? '')?.[1];
    if (!token) return null;
    const s = this.load(), hash = sha(token);
    const d = s.devices.find((x) => timingSafeEqual(Buffer.from(x.hash, 'hex'), Buffer.from(hash, 'hex')));
    if (!d) return null;
    d.lastSeen = new Date(this.now()).toISOString(); this.save(s);
    return d;
  }

  private async handle(req: IncomingMessage, res: ServerResponse): Promise<void> {
    const send = (status: number, body: string, type = 'text/html; charset=utf-8', extra: Record<string, string> = {}) => {
      res.writeHead(status, { 'Content-Type': type, 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
        // same-origin, not no-referrer: under no-referrer a browser sends "Origin: null" on its own form POST,
        // which the check below would refuse. Cross-site requests still carry no referrer and no usable Origin.
        'Referrer-Policy': 'same-origin',
        'Content-Security-Policy': "default-src 'none'; style-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
        'X-Frame-Options': 'DENY', ...extra });
      res.end(body);
    };
    try {
      const origin = `${this.address}:${this.port}`;
      if (req.headers.host !== origin) return send(421, 'Wrong host');                  // DNS rebinding and stray names
      const url = new URL(req.url ?? '/', `https://${origin}`);
      if (req.method === 'GET' && url.pathname === '/style.css') return send(200, CSS, 'text/css; charset=utf-8');
      if (req.method === 'GET' && url.pathname === '/') {
        const d = this.device(req);
        return d ? send(200, this.statusPage()) : send(200, this.pairPage());
      }
      if (req.method === 'POST' && (url.pathname === '/pair' || url.pathname === '/forget')) {
        // Same-origin form posts only (CSRF): the browser sets Origin on every POST.
        if (req.headers.origin !== `https://${origin}`) return send(403, 'Forbidden');
        if (!/^application\/x-www-form-urlencoded\b/.test(req.headers['content-type'] ?? '')) return send(415, 'Unsupported');
        const form = new URLSearchParams(await this.body(req));
        if (url.pathname === '/forget') {
          const d = this.device(req);
          if (d) { const s = this.load(); s.devices = s.devices.filter((x) => x.id !== d.id); this.save(s); }
          return send(303, '', 'text/plain', { Location: '/', 'Set-Cookie': `${COOKIE}=; Max-Age=0; Path=/; Secure; HttpOnly; SameSite=Strict` });
        }
        return this.pair(form, send);
      }
      return send(req.method === 'GET' ? 404 : 405, 'Not here');
    } catch {
      if (!res.headersSent) send(400, 'Bad request');
    }
  }

  private pair(form: URLSearchParams, send: (s: number, b: string, t?: string, e?: Record<string, string>) => void): void {
    const typed = (form.get('code') ?? '').toUpperCase().replace(/[\s-]/g, '');
    const name = (form.get('name') ?? '').trim().replace(/[^\p{L}\p{N} ._'-]/gu, '').slice(0, 40) || 'Phone';
    const c = this.code;
    const live = c && c.expires > this.now() && c.tries < CODE_TRIES;
    if (!live) { this.code = null; return send(403, this.pairPage('No pairing code is active. Make a new one in the Desk.')); }
    c!.tries += 1;
    const ok = typed.length === c!.value.length && timingSafeEqual(Buffer.from(typed), Buffer.from(c!.value));
    if (!ok) {
      if (c!.tries >= CODE_TRIES) this.code = null;                                    // burned after five wrong tries
      return send(403, this.pairPage('That code is not right.'));
    }
    this.code = null;                                                                  // one use
    const s = this.load();
    if (s.devices.length >= MAX_DEVICES) return send(409, this.pairPage(`At most ${MAX_DEVICES} devices. Remove one in the Desk first.`));
    const token = randomBytes(32).toString('base64url');
    const now = new Date(this.now());
    s.devices.push({ id: randomUUID(), name, created: now.toISOString(), lastSeen: now.toISOString(),
      expires: new Date(this.now() + DEVICE_DAYS * 864e5).toISOString(), hash: sha(token) });
    this.save(s);
    send(303, '', 'text/plain', { Location: '/', 'Set-Cookie': `${COOKIE}=${token}; Max-Age=${DEVICE_DAYS * 86400}; Path=/; Secure; HttpOnly; SameSite=Strict` });
  }

  private body(req: IncomingMessage): Promise<string> {
    return new Promise((resolve, reject) => {
      let size = 0; const chunks: Buffer[] = [];
      // An oversized body is drained, not kept, so the 400 still reaches the phone.
      req.on('data', (c: Buffer) => { size += c.length; if (size <= BODY_LIMIT) chunks.push(c); });
      req.on('end', () => (size > BODY_LIMIT ? reject(new Error('TOO_LARGE')) : resolve(Buffer.concat(chunks).toString('utf8'))));
      req.on('error', reject);
    });
  }

  private pairPage(error = ''): string {
    return page('Pair with The Desk', `<h1>Pair this phone with The Desk</h1>
<p class="muted">Enter the code shown in The Desk under Connections → Phone view. This phone will see a read-only status page.</p>
${error ? `<p class="error" role="alert">${esc(error)}</p>` : ''}
<form method="post" action="/pair"><label>Pairing code <input name="code" autocomplete="one-time-code" autocapitalize="characters" required maxlength="14"></label>
<label>Name for this phone <input name="name" maxlength="40" placeholder="My phone"></label><button type="submit">Pair</button></form>`);
  }

  private statusPage(): string {
    const st = this.o.status();
    if (st.locked) return page('The Desk', `<h1>The Desk is locked</h1><p class="muted">Unlock it on the computer to see today's status here.</p>`, true);
    const items = st.items.length ? `<ul>${st.items.map((i) => `<li><b>${esc(KIND[i.kind] ?? i.kind)}</b>${esc(i.title)}</li>`).join('')}</ul>`
      : '<p>Nothing needs you right now.</p>';
    return page('The Desk', `<h1>Today</h1><p class="muted">Read only · updated ${esc(formatTime(st.updated))} · refreshes every 30 s.
Decisions and approvals happen only on the computer.</p>${items}
<form class="forget" method="post" action="/forget"><button type="submit">Unpair this phone</button></form>`, true);
  }
}
