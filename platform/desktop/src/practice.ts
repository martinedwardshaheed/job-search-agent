/**
 * P3 practice controller, owned by Host. It is the only owner of the practice
 * browser: it launches its own local mock ATS and a disposable headless Chromium
 * over Playwright's private pipe (no CDP port), and every browser input passes
 * through one InputGate. The renderer can only send named commands; the runtime
 * adapters cannot reach this class at all.
 *
 * Consent: the person approves in the Desk window. Host forwards the current
 * revision and the full fingerprint; this controller records the approval in the
 * fictional workspace's policy ledger through practice_worker.py with a secret
 * that exists only in this process. Every write is preceded by a policy check;
 * BLOCK stops regardless of any approval. Real candidates keep the terminal
 * approval fallback of tools/policy.py.
 */
import { spawn, type ChildProcess } from 'node:child_process';
import { createHash, randomBytes, randomUUID } from 'node:crypto';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import type { PracticeAction, PracticeSnapshot } from './contracts';
import { InputGate } from './gate';

export type PracticeMode = 'approve_each_phase' | 'approve_every_action' | 'autopilot';
export const PRACTICE_MODES: readonly PracticeMode[] = ['approve_each_phase', 'approve_every_action', 'autopilot'];

// The small part of Playwright used here.
interface Locator {
  fill(value: string): Promise<void>;
  click(options?: object): Promise<void>;
  setInputFiles(file: { name: string; mimeType: string; buffer: Buffer }): Promise<void>;
  count(): Promise<number>;
  allInnerTexts(): Promise<string[]>;
  innerText(): Promise<string>;
}
interface Route { request(): { url(): string }; continue(): Promise<void>; abort(): Promise<void>; }
export interface Page {
  url(): string;
  goto(url: string): Promise<unknown>;
  reload(): Promise<unknown>;
  locator(selector: string): Locator;
  getByRole(role: string, options: object): Locator;
  screenshot(options: object): Promise<Buffer>;
  waitForURL(url: RegExp, options?: object): Promise<void>;
  setDefaultTimeout(ms: number): void;
  route(pattern: string, handler: (route: Route) => unknown): Promise<void>;
}
interface Context { route(pattern: string, handler: (route: Route) => unknown): Promise<void>; newPage(): Promise<Page>; }
interface Browser { newContext(options?: object): Promise<Context>; close(): Promise<void>; }

export interface PracticeOptions {
  repo: string;
  python: string;
  dataDir: string;
  store?: (request: Record<string, unknown>) => unknown;
  mode?: PracticeMode;
  checkpoint?: boolean;
  confirmTimeout?: number;
  /** Test seam only. Host never sets it and no IPC reaches it. */
  hooks?: { beforeSubmitClick?: (page: Page) => Promise<void> };
}

type StepKey = 'details' | 'upload-again' | 'questions' | 'submit';
interface Step { key: StepKey; kind: 'upload' | 'field_write' | 'submit'; path: string; fields: string[]; attach: boolean; click: string; summary: string; }
interface Pending { fingerprint: string; summary: string; payload: Record<string, unknown>; action: Record<string, unknown>; step: Step; }
interface Session {
  runId: string; secret: string; dir: string; root: string;
  ats: ChildProcess | null; browser: Browser | null; page: Page | null; origin: string;
  answers: Record<string, string>; application: Record<string, string>; cvName: string;
  uploaded: string | null; counter: number; unsettled: boolean; offline: boolean;
}

const DETAILS = ['full_name', 'email', 'phone'];
const QUESTIONS = ['q_notice', 'q_visa', 'q_why'];
const LABELS: Record<string, string> = {
  full_name: 'Full name', email: 'Email', phone: 'Phone',
  q_notice: 'What is your notice period?',
  q_visa: 'Do you require visa sponsorship to work in the UAE?',
  q_why: 'Why are you interested in this role? (max 500 characters)',
};
const STEPS: Record<StepKey, Step> = {
  details: { key: 'details', kind: 'upload', path: '/apply/step1', fields: DETAILS, attach: true, click: 'Next', summary: 'Fill in your details and attach the CV (practice portal, step 1)' },
  'upload-again': { key: 'upload-again', kind: 'upload', path: '/apply/step1', fields: DETAILS, attach: true, click: 'Next', summary: 'The portal says the CV upload did not complete: attach the CV again (step 1)' },
  questions: { key: 'questions', kind: 'field_write', path: '/apply/step2', fields: QUESTIONS, attach: false, click: 'Review', summary: 'Answer the screening questions (practice portal, step 2)' },
  submit: { key: 'submit', kind: 'submit', path: '/apply/review', fields: [...DETAILS, ...QUESTIONS], attach: true, click: 'Submit application', summary: 'Submit the application to Fabrikam, PMO Analyst (practice portal)' },
};
const HUMAN_CHECK = 'I am a person';
const sha256 = (bytes: Buffer) => createHash('sha256').update(bytes).digest('hex');
const codeOf = (error: unknown) => {
  const message = (error as { message?: unknown })?.message;
  return typeof message === 'string' && /^[A-Z][A-Z0-9_]{1,48}$/.test(message) ? message : 'PRACTICE_ERROR';
};
const fail = (code: string): never => { throw new Error(code); };

export class PracticeController {
  private gate = new InputGate();
  private session: Session | null = null;
  private revision = 0;
  private phase = 'idle';
  private pending: Pending | null = null;
  private ready: { step: Step; action: Record<string, unknown> } | null = null;
  private receipt: string | null = null;
  private error: string | null = null;
  private frame: string | null = null;
  private busy = false;
  private command: Promise<unknown> = Promise.resolve();
  private closing: Promise<void> | null = null;
  private workers = new Set<ChildProcess>();
  private readonly mode: PracticeMode;

  constructor(private readonly options: PracticeOptions) {
    this.mode = options.mode ?? 'approve_each_phase';
    if (!PRACTICE_MODES.includes(this.mode)) throw new Error('INVALID_MODE');
  }

  // ------------------------------------------------------------ public surface
  snapshot(): PracticeSnapshot {
    const p = this.pending;
    return {
      revision: this.revision, phase: this.phase, owner: this.gate.owner, frame: this.frame,
      pending: p ? { fingerprint: p.fingerprint, summary: p.summary, payload: structuredClone(p.payload) } : null,
      receipt: this.receipt, error: this.error,
    };
  }

  /** The renderer's commands. `take` and `close` never wait behind a running command. */
  async act(action: PracticeAction, revision: number, fingerprint?: string): Promise<PracticeSnapshot> {
    if (action === 'take') await this.take();
    else if (action === 'close') await this.close();
    else await this.exclusive(revision, async () => {
      if (action === 'start') await this.start();
      else if (action === 'approve') await this.approve(fingerprint);
      else if (action === 'skip') this.skip();
      else if (action === 'advance') await this.advance();
      else if (action === 'handback') await this.handback();
      else fail('INVALID_REQUEST');
    });
    return this.snapshot();
  }

  /** At host start: settle what a previous process left behind. Never submits. */
  recover(): void {
    const found = this.store({ op: 'practice.recover' }) as { reconcile: { id: string; workspace: string }[]; cleanup: { id: string; workspace: string }[] } | null;
    if (!found) return;
    for (const run of found.cleanup) {
      try { if (fs.existsSync(run.workspace)) this.removeWorkspace(run.workspace); this.store({ op: 'practice.forget', runId: run.id }); } catch { /* left for the next start */ }
    }
    const run = found.reconcile[0];
    if (!run) return;
    this.session = {
      runId: run.id, secret: '', dir: run.workspace, root: path.join(run.workspace, 'candidate'), ats: null, browser: null, page: null,
      origin: '', answers: {}, application: {}, cvName: '', uploaded: null, counter: 0, unsettled: true, offline: true,
    };
    this.set('reconciliation', 'PRACTICE_UNRESOLVED');
  }

  close(): Promise<void> {
    if (!this.closing) this.closing = this.shutdown().finally(() => { this.closing = null; });
    return this.closing;
  }

  // ------------------------------------------------------------ commands
  private async exclusive(revision: number, fn: () => Promise<void>): Promise<void> {
    if (this.busy) fail('PRACTICE_BUSY');
    if (this.closing) fail('PRACTICE_CLOSING');
    if (revision !== this.revision) fail('STALE_REVISION');
    this.busy = true;
    const run = fn();
    this.command = run.catch(() => undefined);
    try { await run; } finally { this.busy = false; }
  }

  private async start(): Promise<void> {
    if (this.session) fail(this.session.offline ? 'PRACTICE_UNRESOLVED' : 'PRACTICE_ACTIVE');
    const base = path.join(this.options.dataDir, 'practice');
    fs.mkdirSync(base, { recursive: true });
    const dir = fs.mkdtempSync(path.join(base, 'desk-practice-'));
    const s: Session = {
      runId: randomUUID(), secret: randomBytes(32).toString('hex'), dir, root: path.join(dir, 'candidate'),
      ats: null, browser: null, page: null, origin: '', answers: {}, application: {}, cvName: '',
      uploaded: null, counter: 0, unsettled: false, offline: false,
    };
    this.gate = new InputGate();
    this.session = s;
    this.pending = null; this.ready = null; this.receipt = null; this.frame = null;
    try {
      this.store({ op: 'practice.open', runId: s.runId, workspace: dir });
    } catch (error) {
      this.session = null;
      this.removeWorkspace(dir);
      throw error;
    }
    this.set('preparing', null);
    try {
      const setup = await this.worker('setup', { mode: this.mode }) as { answers: Record<string, string>; application: Record<string, string>; cvName: string };
      s.answers = setup.answers; s.application = setup.application; s.cvName = setup.cvName;
      await this.launch(s);
      await this.proposeNext();
    } catch (error) {
      const code = codeOf(error);
      // Diagnostics for the host log only: an uncoded error's first line (browser/portal
      // failures name local URLs, never candidate data). The renderer sees just the code.
      if (code === 'PRACTICE_ERROR') console.error(`Desk practice start failed: ${String((error as Error)?.message ?? error).split('\n')[0].slice(0, 300)}`);
      if (!this.closing) {               // a concurrent close() does its own cleanup
        await this.shutdown(false);
        this.set('error', code);
      }
      throw new Error(code);
    }
  }

  private async approve(fingerprint: string | undefined): Promise<void> {
    const s = this.live();
    const p = this.pending;
    if (this.gate.owner !== 'agent') fail('CONTROL_HUMAN');
    if (!p || typeof fingerprint !== 'string' || fingerprint !== p.fingerprint) fail('STALE_DECISION');
    this.pending = null;
    const control = this.gate.revision;
    this.set('executing', null, 'practice.approved', { step: p!.step.key, fp: p!.fingerprint.slice(0, 12) });
    try {
      await this.worker('approve', { action: p!.action, fingerprint: p!.fingerprint });
    } catch (error) {
      if (this.gate.revision === control) this.set(codeOf(error) === 'POLICY_BLOCK' ? 'blocked' : 'stopped', codeOf(error), 'practice.refused', { step: p!.step.key });
      throw error;
    }
    if (this.gate.revision !== control) {
      // The person took control while it was being recorded: withdraw it again, run nothing.
      await this.worker('revoke', {}).catch(() => undefined);
      return;
    }
    await this.execute(s, p!.step, p!.action, p!.fingerprint);
  }

  private skip(): void {
    this.live();
    if (!this.pending) fail('INVALID_TRANSITION');
    const step = this.pending!.step.key;
    this.pending = null; this.ready = null;
    this.set('skipped', null, 'practice.skipped', { step });
  }

  private async advance(): Promise<void> {
    const s = this.session ?? fail('PRACTICE_CLOSED');
    if (this.phase === 'reconciliation') return this.reconcile(s);
    if (s.offline) fail('INVALID_TRANSITION');
    if (this.gate.owner === 'human') return this.humanCheck(s);
    const next = this.ready ?? fail('INVALID_TRANSITION');
    this.ready = null;
    this.set('executing', null);
    await this.execute(s, next.step, next.action, null);
  }

  private async take(): Promise<void> {
    const s = this.live();
    if (this.gate.owner === 'human') return;
    // Nothing to pause once the run has ended or stopped; a takeover there would let hand-back carry a stopped run on.
    if (['submitting', 'reconciliation', 'complete', 'reconciled', 'stopped', 'blocked', 'error'].includes(this.phase)) fail('INVALID_TRANSITION');
    // Withdraw everything first, so nothing the agent queued can still run.
    const checkpoint = this.phase === 'checkpoint';
    this.pending = null; this.ready = null;
    const taking = this.gate.take('human');
    this.set('handing-over', null);
    await taking;
    await this.worker('revoke', {});
    await this.capture();
    // At the portal's human check the person completes it; otherwise they review and correct.
    const atCheck = this.phase === 'handing-over' && this.error === null && checkpoint;
    if (this.session === s) this.set(atCheck ? 'human-check' : 'human-control', null, 'practice.handoff', { owner: 'human' });
  }

  private async handback(): Promise<void> {
    this.live();
    if (this.gate.owner !== 'human') fail('INVALID_TRANSITION');
    await this.gate.take('agent');
    await this.worker('revoke', {});
    this.set('reading', null, 'practice.handback', { owner: 'agent' });
    await this.proposeNext();
  }

  /** The simulated human check. Only the human owner may press it; agents never do. */
  private async humanCheck(s: Session): Promise<void> {
    const view = await this.view();
    if (this.phase !== 'human-check' || !view.checkpoint) fail('INVALID_TRANSITION');
    await this.gate.run('human', this.gate.revision, () => s.page!.getByRole('button', { name: HUMAN_CHECK, exact: true }).click());
    await this.capture();
    this.set('human-control', null, 'practice.human_check', { owner: 'human' });
  }

  // ------------------------------------------------------------ agent steps
  private async proposeNext(): Promise<void> {
    const s = this.live();
    const control = this.gate.revision;
    const view = await this.view();
    let step: Step | null = null;
    let error: string | null = null;
    if (view.path === '/apply/step1') {
      const lost = /did not complete/i.test(view.alert);
      error = lost ? 'SITE_UPLOAD_NOT_COMPLETED' : view.alert ? 'SITE_VALIDATION_ERROR' : null;
      step = STEPS[lost || s.uploaded ? 'upload-again' : 'details'];
    } else if (view.path === '/apply/step2') step = STEPS.questions;
    else if (view.path === '/apply/review') {
      if (view.checkpoint) {
        await this.capture();
        if (this.gate.revision !== control) return;
        this.set('checkpoint', 'HUMAN_CHECK_REQUIRED', 'practice.checkpoint', {});
        return;
      }
      step = STEPS.submit;
      error = view.alert ? 'SITE_VALIDATION_ERROR' : null;
    } else fail('UNEXPECTED_PAGE');

    const action = this.actionFor(s, step!);
    const shown = await this.worker('show', { action }) as { verdict: string; fingerprint: string | null; payload: Record<string, unknown> | null };
    await this.capture();
    if (this.gate.revision !== control) return;      // the person took control meanwhile
    if (shown.verdict === 'BLOCK' || !shown.fingerprint || !shown.payload) {
      this.set('blocked', 'POLICY_BLOCK', 'practice.blocked', { step: step!.key });
    } else if (shown.verdict === 'ASK') {
      this.pending = { fingerprint: shown.fingerprint, summary: step!.summary, payload: shown.payload, action, step: step! };
      this.set(step!.kind === 'submit' ? 'final-review' : 'awaiting-approval', error, 'practice.proposed',
        { step: step!.key, fp: shown.fingerprint.slice(0, 12) });
    } else {
      this.ready = { step: step!, action };
      this.set('ready', error, 'practice.ready', { step: step!.key });
    }
  }

  private actionFor(s: Session, step: Step): Record<string, unknown> {
    s.counter += 1;
    return {
      id: `desk-practice-${s.runId.slice(0, 8)}-${s.counter}-${step.key}`,
      kind: step.kind, channel: 'portal', via: 'browser', account: '',
      target: s.origin + step.path,
      answers: Object.fromEntries(step.fields.map((f) => [f, s.answers[f]])),
      attachments: step.attach ? [s.application.cv] : [],
      application: s.application,
      summary: step.summary,
    };
  }

  private approvedDigest(s: Session, payload: Record<string, unknown> | null): string | null {
    const files = (payload?.attachments ?? []) as [string, string][];
    return files.find(([file]) => file === s.application.cv)?.[1] ?? null;
  }

  /** One approved (or policy-allowed) step. Policy is checked again right before the first input. */
  private async execute(s: Session, step: Step, action: Record<string, unknown>, approved: string | null): Promise<void> {
    if (step.kind === 'submit') return this.submitFinal(s, action, approved);
    const control = this.gate.revision;
    const checked = await this.worker('check', { action, consume: true }) as { verdict: string; fingerprint: string; payload: Record<string, unknown> };
    if (this.gate.revision !== control) return;
    if (checked.verdict !== 'ALLOW' || (approved !== null && checked.fingerprint !== approved)) {
      this.set(checked.verdict === 'BLOCK' ? 'blocked' : 'stopped', checked.verdict === 'BLOCK' ? 'POLICY_BLOCK' : 'APPROVAL_REQUIRED', 'practice.refused', { step: step.key });
      return;
    }
    const page = s.page!;
    try {
      for (const field of step.fields) await this.gate.run('agent', control, () => page.locator(`#${field}`).fill(s.answers[field]));
      if (step.attach) {
        const bytes = fs.readFileSync(path.join(s.root, s.application.cv));
        const digest = sha256(bytes);
        if (digest !== this.approvedDigest(s, checked.payload)) fail('ATTACHMENT_CHANGED');
        await this.gate.run('agent', control, () => page.locator('#cv').setInputFiles({ name: s.cvName, mimeType: 'application/pdf', buffer: bytes }));
        s.uploaded = digest;
      }
      await this.gate.run('agent', control, () => page.getByRole('button', { name: step.click, exact: true }).click());
    } catch (error) {
      if (codeOf(error) === 'STALE_CONTROL' || this.gate.revision !== control) return;   // take() owns the state now
      this.set('stopped', codeOf(error), 'practice.failed', { step: step.key });
      throw error;
    }
    if (this.gate.revision !== control) return;
    this.set('reading', null, 'practice.executed', { step: step.key });
    await this.proposeNext();
  }

  /** Reserve, verify the browser against the approval, recheck and consume, mark submitting, click once. */
  private async submitFinal(s: Session, action: Record<string, unknown>, approved: string | null): Promise<void> {
    const control = this.gate.revision;
    const page = s.page!;
    const stop = async (code: string, why: 'final_mismatch' | 'not_clicked') => {
      await this.worker('release', { why, verified: false }).catch(() => undefined);
      this.set(code === 'POLICY_BLOCK' ? 'blocked' : 'stopped', code, 'practice.refused', { step: 'submit' });
    };
    let token: string;
    try {
      token = (await this.worker('reserve', { run: s.runId }) as { token: string }).token;
    } catch (error) {
      this.set('stopped', codeOf(error), 'practice.refused', { step: 'submit' });
      return;
    }
    const final = { ...action, reservation_token: token };
    const shown = await this.worker('show', { action: final }) as { fingerprint: string | null; payload: Record<string, unknown> | null };
    let seen: { answers: Record<string, string>; items: number; cv: string | null };
    try {
      seen = await this.gate.run('agent', control, async () => { await page.reload(); return this.readReview(page); });
    } catch (error) {
      if (codeOf(error) === 'STALE_CONTROL') { await this.worker('release', { why: 'not_clicked', verified: false }).catch(() => undefined); return; }
      return stop('FINAL_MISMATCH', 'final_mismatch');
    }
    const expected = action.answers as Record<string, string>;
    const digest = this.approvedDigest(s, shown.payload);
    const same = seen.items === Object.keys(expected).length && Object.entries(expected).every(([k, v]) => seen.answers[k] === v)
      && seen.cv === s.cvName && digest !== null && s.uploaded === digest && (approved === null || shown.fingerprint === approved);
    if (!same) return stop('FINAL_MISMATCH', 'final_mismatch');
    const checked = await this.worker('check', { action: final, consume: true }) as { verdict: string; fingerprint: string };
    if (checked.verdict !== 'ALLOW' || (approved !== null && checked.fingerprint !== approved)) {
      return stop(checked.verdict === 'BLOCK' ? 'POLICY_BLOCK' : 'APPROVAL_REQUIRED', 'not_clicked');
    }
    s.unsettled = true;                 // from here the outcome may be unknown until settled
    this.set('submitting', null, 'practice.submitting', { step: 'submit' });
    try {
      await this.worker('submitting', { token });
    } catch (error) {
      this.set('reconciliation', codeOf(error), 'practice.reconciliation', {});
      return;
    }
    let clicked = false;
    try {
      await this.gate.run('agent', control, async () => {
        await this.options.hooks?.beforeSubmitClick?.(page);
        clicked = true;
        await page.getByRole('button', { name: 'Submit application', exact: true }).click({ timeout: this.options.confirmTimeout ?? 15000 });
        await page.waitForURL(/\/apply\/confirmation$/, { timeout: this.options.confirmTimeout ?? 15000 });
      });
    } catch {
      if (!clicked && (await this.worker('status', {}) as { submissions: number }).submissions === 0) {
        // The gate refused before the click ran and the portal has nothing: verified not sent.
        await this.worker('release', { why: 'not_clicked', verified: true });
        s.unsettled = false;
        if (this.gate.revision === control) this.set('stopped', 'SUBMIT_NOT_CLICKED', 'practice.refused', { step: 'submit' });
        return;
      }
      this.set('reconciliation', 'SUBMIT_UNCONFIRMED', 'practice.reconciliation', {});
      return;
    }
    // Authoritative confirmation: the portal's confirmation page AND its own record.
    const text = await this.gate.read(() => page.locator('main').innerText());
    const reference = /reference is (MOCK-\d{4})/.exec(text)?.[1] ?? null;
    const status = await this.worker('status', {}) as { submissions: number };
    if (!reference || status.submissions !== 1) {
      this.set('reconciliation', 'SUBMIT_UNCONFIRMED', 'practice.reconciliation', {});
      return;
    }
    await this.worker('record', { reference });
    s.unsettled = false;
    this.receipt = `${reference} · Fabrikam · PMO Analyst · recorded in the practice tracker`;
    this.store({ op: 'practice.receipt', runId: s.runId, reference, outcome: 'submitted', evidence: 'confirmation page and portal log' });
    await this.capture();
    this.set('complete', null, 'practice.complete', { reference }, 'resolved');
  }

  /** Settle an uncertain submit from the portal's record. Stops the browser and portal first. */
  private async reconcile(s: Session): Promise<void> {
    await this.stopProcesses(s);
    const result = await this.worker('reconcile', {}) as { state: string };
    const submitted = result.state === 'submitted' || result.state === 'recorded';
    if (submitted) this.receipt = 'Found in the practice portal record (no confirmation page was seen) · recorded in the practice tracker';
    try {
      this.store({ op: 'practice.receipt', runId: s.runId, reference: null, outcome: submitted ? 'submitted' : 'not_submitted', evidence: `reconciled ${result.state}` });
    } catch { /* a receipt may already exist */ }
    s.unsettled = false;
    s.offline = true;
    this.set('reconciled', submitted ? null : 'NOT_SUBMITTED', 'practice.reconciled', { state: result.state }, 'resolved');
  }

  private readReview(page: Page): Promise<{ answers: Record<string, string>; items: number; cv: string | null }> {
    return (async () => {
      const items = await page.locator('main ul li').allInnerTexts();
      const answers: Record<string, string> = {};
      for (const [key, label] of Object.entries(LABELS)) {
        const hit = items.find((t) => t.startsWith(`${label}: `));
        if (hit !== undefined) answers[key] = hit.slice(label.length + 2).trim();
      }
      const cv = (await page.locator('main p').allInnerTexts()).find((t) => t.startsWith('CV: '))?.slice(4).trim() ?? null;
      return { answers, items: items.length, cv };
    })();
  }

  // ------------------------------------------------------------ processes
  private live(): Session {
    const s = this.session;
    if (!s || s.offline || !s.page) fail('PRACTICE_CLOSED');
    return s!;
  }

  private view(): Promise<{ path: string; alert: string; checkpoint: boolean }> {
    const page = this.live().page!;
    return this.gate.read(async () => ({
      path: new URL(page.url()).pathname,
      alert: (await page.locator('[role=alert]').allInnerTexts()).join(' ').trim(),
      checkpoint: (await page.locator('#checkpoint').count()) > 0,
    }));
  }

  private async capture(): Promise<void> {
    const page = this.session?.page;
    if (!page) { this.frame = null; return; }
    try {
      const shot = await this.gate.read(() => page.screenshot({ type: 'jpeg', quality: 55, fullPage: true }));
      this.frame = `data:image/jpeg;base64,${shot.toString('base64')}`;
    } catch { /* keep the last frame */ }
  }

  private async launch(s: Session): Promise<void> {
    const args = [path.join(this.options.repo, 'tools', 'bench', 'mock_ats.py'), '--port', '0', '--announce', '--watch-stdin', '--log', path.join(s.dir, 'ats.jsonl')];
    if (this.options.checkpoint !== false) args.push('--checkpoint');
    const ats = spawn(this.options.python, args, { cwd: s.dir, windowsHide: true, stdio: ['pipe', 'pipe', 'ignore'] });
    s.ats = ats;
    ats.stdin!.on('error', () => undefined);
    const port = await new Promise<number>((resolve, reject) => {
      let out = '';
      const timer = setTimeout(() => reject(new Error('PRACTICE_PORTAL_UNAVAILABLE')), 15000);
      ats.stdout!.on('data', (chunk: Buffer) => {
        out += chunk.toString();
        const m = /READY (\d+)/.exec(out);
        if (m) { clearTimeout(timer); resolve(Number(m[1])); }
      });
      ats.on('error', () => { clearTimeout(timer); reject(new Error('PRACTICE_PORTAL_UNAVAILABLE')); });
      ats.on('exit', () => { clearTimeout(timer); reject(new Error('PRACTICE_PORTAL_UNAVAILABLE')); });
    });
    s.origin = `http://127.0.0.1:${port}`;
    // The portal printed READY once bound; still confirm it answers before the browser goes there.
    for (let i = 0; ; i++) {
      try { if ((await fetch(`${s.origin}/jobs/pmo-analyst`, { signal: AbortSignal.timeout(2000) })).ok) break; } catch { /* not yet */ }
      if (i >= 50) fail('PRACTICE_PORTAL_UNAVAILABLE');
      await new Promise((r) => setTimeout(r, 100));
    }
    let chromium: { launch(options: object): Promise<Browser> };
    try {
      chromium = createRequire(path.join(this.options.repo, 'platform', 'p0', 'package.json'))('playwright').chromium;
    } catch {
      fail('PRACTICE_BROWSER_UNAVAILABLE');
    }
    try {
      // launch() talks to Chromium over a private pipe; no debugging port is opened.
      s.browser = await chromium!.launch({ headless: true });
    } catch {
      fail('PRACTICE_BROWSER_UNAVAILABLE');
    }
    const context = await s.browser!.newContext({ acceptDownloads: false, viewport: { width: 1000, height: 700 } });
    const origin = s.origin;
    await context.route('**/*', (route) => (new URL(route.request().url()).origin === origin ? route.continue() : route.abort()));
    s.page = await context.newPage();
    s.page.setDefaultTimeout(15000);
    await s.page.goto(`${origin}/apply/step1`);
  }

  private async stopProcesses(s: Session): Promise<void> {
    const browser = s.browser;
    s.browser = null; s.page = null;
    if (browser) await Promise.race([browser.close().catch(() => undefined), new Promise((r) => setTimeout(r, 10000))]);
    const ats = s.ats;
    s.ats = null;
    if (ats && ats.exitCode === null && ats.signalCode === null) {
      const exited = new Promise((r) => ats.once('exit', r));
      ats.stdin?.end();
      ats.kill();
      await Promise.race([exited, new Promise((r) => setTimeout(r, 5000))]);
    }
  }

  private async shutdown(waitForCommand = true): Promise<void> {
    const s = this.session;
    const stopping = this.gate.stop();
    if (waitForCommand) await Promise.race([this.command, new Promise((r) => setTimeout(r, 60000))]);
    await stopping;
    for (const child of this.workers) child.kill();
    this.pending = null; this.ready = null; this.frame = null;
    if (!s) { if (this.phase !== 'error') this.set('closed', null); return; }
    await this.stopProcesses(s);
    if (s.unsettled) {
      // The employer may have it: keep the workspace and its attempt for reconciliation.
      s.offline = true;
      this.set('reconciliation', 'PRACTICE_UNRESOLVED', 'practice.reconciliation', {}, 'reconciliation');
      return;
    }
    this.session = null;
    const finished = ['complete', 'reconciled'].includes(this.phase);
    try { this.store({ op: 'practice.update', runId: s.runId, status: 'closed', phase: 'closed', type: 'practice.closed', body: {} }); } catch { /* already finished */ }
    try {
      this.removeWorkspace(s.dir);
      this.store({ op: 'practice.forget', runId: s.runId });
    } catch { /* recover() retries the cleanup at the next start */ }
    this.gate = new InputGate();
    this.set('closed', null);
    if (!finished) this.receipt = null;
  }

  /** Deletes only a folder this controller created: <data>/practice/desk-practice-XXXXXX. */
  private removeWorkspace(dir: string): void {
    const base = fs.realpathSync(path.join(this.options.dataDir, 'practice'));
    const real = fs.realpathSync(dir);
    const entries = fs.readdirSync(real);
    if (path.dirname(real) !== base || !/^desk-practice-[A-Za-z0-9]{6}$/.test(path.basename(real))
      || entries.some((e) => !['candidate', 'ats.jsonl'].includes(e))) fail('WORKSPACE_UNVERIFIED');
    fs.rmSync(real, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
  }

  private worker(op: string, body: Record<string, unknown>): Promise<unknown> {
    const s = this.session ?? fail('PRACTICE_CLOSED');
    const script = path.join(this.options.repo, 'platform', 'persistence', 'practice_worker.py');
    return new Promise((resolve, reject) => {
      const child = spawn(this.options.python, [script, s!.root], { cwd: this.options.repo, windowsHide: true, stdio: ['pipe', 'pipe', 'ignore'] });
      this.workers.add(child);
      let out = '';
      const timer = setTimeout(() => child.kill(), 300000);
      child.stdout!.on('data', (chunk: Buffer) => { out += chunk.toString(); if (out.length > 4 * 1024 * 1024) child.kill(); });
      child.on('error', () => { clearTimeout(timer); this.workers.delete(child); reject(new Error('PRACTICE_WORKER_UNAVAILABLE')); });
      child.on('close', () => {
        clearTimeout(timer); this.workers.delete(child);
        let data: { ok?: boolean; result?: unknown; error?: string };
        try { data = JSON.parse(out); } catch { reject(new Error('PRACTICE_WORKER_UNAVAILABLE')); return; }
        if (data.ok) resolve(data.result); else reject(new Error(typeof data.error === 'string' ? data.error : 'PRACTICE_WORKER_ERROR'));
      });
      child.stdin!.on('error', () => undefined);
      child.stdin!.end(JSON.stringify({ op, secret: s!.secret, ...body }));
    });
  }

  private store(request: Record<string, unknown>): unknown {
    return this.options.store ? this.options.store(request) : null;
  }

  private set(phase: string, error: string | null, event?: string, body: Record<string, string> = {}, status = 'active'): void {
    this.phase = phase;
    this.error = error;
    this.revision += 1;
    const s = this.session;
    if (event && s) {
      try {
        this.store({ op: 'practice.update', runId: s.runId, status, phase, type: event, body: error ? { ...body, error } : body });
      } catch { /* the journal is evidence, not control: the workspace files stay authoritative */ }
    }
  }

  // ------------------------------------------------------------ test accessors (not reachable over IPC)
  get workspace(): string | null { return this.session?.dir ?? null; }
  get portal(): string | null { return this.session?.origin || null; }
}
