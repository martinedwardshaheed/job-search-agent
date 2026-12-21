/**
 * Claude API prices used for The Desk's cost ESTIMATES. Copied by hand from the official pricing page
 * (the "Model pricing" table) on the date below. Not fetched at run time and never guessed: a model
 * missing here has no estimate. Anthropic's bill (Claude Console → Billing) is authoritative.
 * USD per million tokens, first-party Claude API, standard speed, no batch discount.
 */
export const PRICE_SOURCE = 'https://platform.claude.com/docs/en/about-claude/pricing';
export const PRICES_RETRIEVED = '2026-12-21';

export interface Price { input: number; write5m: number; write1h: number; cacheRead: number; output: number; }
interface Entry { label: string; standard: Price; /** prices once the whole prompt exceeds `over` tokens */ long?: { over: number; price: Price }; }

export const PRICES: Readonly<Record<string, Entry>> = {
  'claude-opus-5-5': { label: 'Claude Opus 5.5', standard: { input: 4, write5m: 5, write1h: 8, cacheRead: 0.2, output: 20 } },
  'claude-sonnet-5-5': { label: 'Claude Sonnet 5.5', standard: { input: 2, write5m: 2.5, write1h: 4, cacheRead: 0.1, output: 10 } },
  'claude-haiku-5-5': { label: 'Claude Haiku 5.5', standard: { input: 0.1, write5m: 0.125, write1h: 0.2, cacheRead: 0.01, output: 0.5 },
    long: { over: 100_000, price: { input: 0.5, write5m: 0.625, write1h: 1, cacheRead: 0.05, output: 2.5 } } },
  'claude-fable-5-2': { label: 'Claude Fable 5.2', standard: { input: 8, write5m: 10, write1h: 16, cacheRead: 0.2, output: 40 } },
};
/** The pricing page's data-residency rule: inference_geo "us" multiplies every category by 1.1. */
export const US_GEO_MULTIPLIER = 1.1;

export interface Metered { input: number; write5m: number; write1h: number; cacheRead: number; output: number; geo: string | null; }

/** USD estimate for one response's usage, or null when the model is not in the table. */
export function estimate(model: string, u: Metered): number | null {
  const entry = PRICES[model];
  if (!entry) return null;
  const prompt = u.input + u.write5m + u.write1h + u.cacheRead;            // the pricing page counts all input, cache included
  const p = entry.long && prompt > entry.long.over ? entry.long.price : entry.standard;
  const usd = (u.input * p.input + u.write5m * p.write5m + u.write1h * p.write1h + u.cacheRead * p.cacheRead + u.output * p.output) / 1e6;
  return u.geo === 'us' ? usd * US_GEO_MULTIPLIER : usd;
}
