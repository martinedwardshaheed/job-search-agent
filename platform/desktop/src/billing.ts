/**
 * P11 API billing: an opt-in Anthropic API key, a spending cap, and metering.
 *
 * Off by default; The Desk's own runtimes stay on the person's subscriptions (P2). The person may
 * save an API key (OS vault, never shown again, never put in the environment). "Check key" lists
 * models, which is free. The only paid call is the diagnostic the person presses: one short Messages
 * request, refused unless a monthly cap is set and the worst case of this call still fits under it.
 * Every paid response's usage is metered in the journal with a USD estimate from src/prices.ts.
 * The estimate is not the bill.
 */
import Anthropic from '@anthropic-ai/sdk';
import type { ApiAction, ApiSnapshot, ApiUsageEntry } from './contracts';
import type { Vault } from './gmail';
import { estimate, PRICE_SOURCE, PRICES, PRICES_RETRIEVED, type Metered } from './prices';

const KEY = /^sk-ant-[A-Za-z0-9_-]{16,256}$/;
const DIAGNOSTIC_MAX_TOKENS = 1024;
const DIAGNOSTIC_INPUT_BOUND = 200;           // the fixed prompt is far shorter; used only for the worst case
const PROMPT = 'Reply exactly THE_DESK_OK.';

interface Stored { key: string | null; cap: number | null; }
export interface BillingOptions {
  vault: Vault;
  record: (entry: Omit<ApiUsageEntry, 'stamp'>) => void;
  month: () => { usd: number; unpriced: number };
  recent: () => ApiUsageEntry[];
  /** Test seam: a loopback fake. Host sets it only from DESK_ANTHROPIC_BASE_URL=http://127.0.0.1:… */
  baseURL?: string;
}

const code = (e: unknown): string => {
  if (e instanceof Anthropic.AuthenticationError) return 'API_KEY_INVALID';
  if (e instanceof Anthropic.PermissionDeniedError) return 'API_FORBIDDEN';
  if (e instanceof Anthropic.RateLimitError) return 'API_RATE_LIMITED';
  if (e instanceof Anthropic.BadRequestError) return 'API_REJECTED';
  if (e instanceof Anthropic.APIConnectionError) return 'API_UNAVAILABLE';
  if (e instanceof Anthropic.APIError) return 'API_ERROR';
  const m = (e as { message?: unknown })?.message;
  return typeof m === 'string' && /^[A-Z][A-Z0-9_]{1,48}$/.test(m) ? m : 'API_ERROR';
};

export class ApiBilling {
  private busy = false;
  private lastError: string | null = null;
  private models: string[] | null = null;
  private checked = false;

  constructor(private readonly o: BillingOptions) {}

  private load(): Stored {
    try { const s = JSON.parse(this.o.vault.get() ?? 'null') as Stored | null; if (s) return { key: s.key ?? null, cap: s.cap ?? null }; } catch { /* start clean */ }
    return { key: null, cap: null };
  }
  private client(key: string): Anthropic {
    // Explicit key and base URL: no environment variable or saved profile can redirect or replace them.
    // No SDK retries, so one press is at most one request.
    return new Anthropic({ apiKey: key, authToken: null, baseURL: this.o.baseURL ?? 'https://api.anthropic.com', maxRetries: 0, timeout: 60_000 });
  }

  snapshot(): ApiSnapshot {
    const s = this.load(), m = this.o.month();
    return {
      status: !s.key ? 'none' : this.checked ? 'checked' : 'saved', keyHint: s.key ? `…${s.key.slice(-4)}` : null,
      cap: s.cap, spentThisMonth: m.usd, unpricedThisMonth: m.unpriced, busy: this.busy, lastError: this.lastError, models: this.models,
      prices: { source: PRICE_SOURCE, retrieved: PRICES_RETRIEVED, models: Object.entries(PRICES).map(([id, e]) => ({ id, label: e.label, ...e.standard })) },
      recent: this.o.recent(),
    };
  }

  async act(action: ApiAction, arg?: string | number): Promise<ApiSnapshot> {
    if (this.busy) throw new Error('API_BUSY');
    this.busy = true;
    try {
      const s = this.load();
      if (action === 'save') {
        if (typeof arg !== 'string' || !KEY.test(arg.trim())) throw new Error('API_KEY_FORMAT');
        if (!this.o.vault.available()) throw new Error('API_VAULT_UNAVAILABLE');
        this.o.vault.set(JSON.stringify({ ...s, key: arg.trim() })); this.checked = false; this.models = null;
      } else if (action === 'forget') {
        this.o.vault.delete(); this.checked = false; this.models = null;
      } else if (action === 'cap') {
        if (typeof arg !== 'number' || !Number.isFinite(arg) || arg < 0 || arg > 1000) throw new Error('API_CAP_INVALID');
        this.o.vault.set(JSON.stringify({ ...s, cap: Math.round(arg * 100) / 100 }));
      } else if (action === 'check') {
        if (!s.key) throw new Error('API_NO_KEY');
        const ids: string[] = [];
        for await (const m of this.client(s.key).models.list({ limit: 100 })) ids.push(m.id);   // free: no tokens
        this.models = ids.sort(); this.checked = true;
      } else if (action === 'diagnostic') {
        await this.diagnostic(s, arg);
      } else throw new Error('INVALID_REQUEST');
      this.lastError = null;
    } catch (e) {
      this.lastError = code(e);
      if (this.lastError === 'API_KEY_INVALID') this.checked = false;
      throw new Error(this.lastError);
    } finally { this.busy = false; }
    return this.snapshot();
  }

  private async diagnostic(s: Stored, model: unknown): Promise<void> {
    if (!s.key) throw new Error('API_NO_KEY');
    if (typeof model !== 'string' || !PRICES[model]) throw new Error('API_MODEL_UNPRICED');
    if (s.cap === null) throw new Error('API_CAP_REQUIRED');
    const worst = estimate(model, { input: DIAGNOSTIC_INPUT_BOUND, write5m: 0, write1h: 0, cacheRead: 0, output: DIAGNOSTIC_MAX_TOKENS, geo: 'us' })!;
    const month = this.o.month();
    if (month.unpriced > 0 || month.usd + worst > s.cap) throw new Error('API_CAP_REACHED');
    const res = await this.client(s.key).messages.create({
      model, max_tokens: DIAGNOSTIC_MAX_TOKENS, output_config: { effort: 'low' },
      messages: [{ role: 'user', content: PROMPT }],
    });
    const u = res.usage;
    const write5m = u.cache_creation?.ephemeral_5m_input_tokens ?? u.cache_creation_input_tokens ?? 0;
    const metered: Metered = { input: u.input_tokens ?? 0, write5m, write1h: u.cache_creation?.ephemeral_1h_input_tokens ?? 0,
      cacheRead: u.cache_read_input_tokens ?? 0, output: u.output_tokens ?? 0, geo: u.inference_geo ?? null };
    // Price by the model that answered (the response names it), never by the one asked for.
    const usd = estimate(res.model, metered);
    this.o.record({ model: res.model, input: metered.input, write5m: metered.write5m, write1h: metered.write1h, cacheRead: metered.cacheRead,
      output: metered.output, usd, outcome: res.stop_reason ?? 'unknown', prices: PRICES_RETRIEVED });
    if (res.stop_reason === 'refusal') throw new Error('API_REFUSED');
  }
}
