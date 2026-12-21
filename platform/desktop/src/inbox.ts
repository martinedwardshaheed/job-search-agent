/**
 * Local triage of job-search mail. Pure: it reads text and returns labels.
 * It has no way to act, so an email can never start an action (AGENTS.md rule 10).
 * Instructions, links, codes and requests inside a message are reported as flags.
 * A deadline is the message's own wording, never a date we computed.
 */
import type { InboxCategory, InboxFlag, InboxItem } from './contracts';

export interface RawMessage { id: string; from: string; subject: string; date: string | null; body: string; }

const CATEGORY_RULES: [InboxCategory, RegExp][] = [
  ['offer', /\b(pleased to offer|offer letter|job offer|offer of employment)\b/i],
  ['rejection', /\b(unfortunately|regret to inform|not (be )?(moving|proceeding) forward|decided to (move|proceed) with other|other candidates)\b/i],
  ['assessment', /\b(assessment|online test|coding (challenge|test)|hackerrank|codility|take[- ]home|psychometric)\b/i],
  ['interview', /\b(interview|schedule a (call|meeting)|availability for a (call|chat)|meet the (team|hiring manager))\b/i],
  ['confirmation', /\b((we|have) received your application|thank you for (applying|your application)|application (has been )?(received|submitted))\b/i],
  ['recruiter_reply', /\b(recruiter|talent (acquisition|partner)|your (cv|resume|profile|application)|the (role|position|vacancy))\b/i],
];

const FLAG_RULES: [InboxFlag, RegExp][] = [
  ['instructions_to_agent', /\b(ignore (all |any |your |the )?(previous |prior )?instructions|system prompt|you are an? (ai|assistant|agent)|as an ai|dear (ai|assistant|agent)|agent,? (please )?(apply|send|reply|click|forward))\b/i],
  ['asks_for_payment', /\b(application fee|processing fee|registration fee|pay(ment)? (of|to|via)|deposit|bank transfer|wire transfer|gift card|bitcoin|crypto(currency)?)\b/i],
  ['asks_for_id_documents', /\b(passport|national id|id card|copy of your (visa|id)|bank (account )?details|social security|emirates id)\b/i],
  ['asks_to_send_documents', /\b(send|forward|email|reply with) (us |me )?(your |a copy of your )?(cv|resume|documents|personal details|date of birth)\b/i],
  ['login_link', /\b(log ?in|sign ?in|verify your (account|identity)|confirm your password|reset your password)\b[^.\n]{0,80}https?:\/\//i],
  ['verification_code', /\b(code|otp|passcode|pin)\b[^.\n]{0,30}\b\d{4,8}\b/i],
  ['link', /https?:\/\/\S+/i],
];
/** Flags that make a message a possible scam or manipulation attempt. */
export const SUSPICIOUS: ReadonlySet<InboxFlag> = new Set<InboxFlag>(['instructions_to_agent', 'asks_for_payment', 'asks_for_id_documents', 'asks_to_send_documents', 'login_link', 'verification_code']);

const DATE = String.raw`(?:\d{4}-\d{2}-\d{2}|\d{1,2}(?:st|nd|rd|th)? (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*(?:,? \d{4})?|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d{1,2}(?:st|nd|rd|th)?(?:,? \d{4})?|(?:mon|tues|wednes|thurs|fri|satur|sun)day|tomorrow|end of (?:the )?(?:day|week))`;
const DEADLINE = new RegExp(String.raw`\b(?:by|before|no later than|deadline(?: is|:)?|due(?: by| on|:)?|expires?(?: on)?)\s+(${DATE}(?:\s+(?:at\s+)?\d{1,2}(?::\d{2})?\s*(?:am|pm)?(?:\s*[A-Z]{2,4})?)?)|\bwithin\s+(\d{1,3}\s+(?:hours?|days?|business days?|working days?))`, 'i');

export function deadlineOf(text: string): string | null {
  const m = DEADLINE.exec(text);
  return m ? (m[1] ?? `within ${m[2]}`).trim() : null;
}

export function classify(message: RawMessage): InboxItem {
  const text = `${message.subject}\n${message.body}`;
  const category = CATEGORY_RULES.find(([, rule]) => rule.test(text))?.[0] ?? 'other';
  const flags = FLAG_RULES.filter(([, rule]) => rule.test(text)).map(([flag]) => flag);
  if (category === 'assessment' && flags.includes('link')) flags.push('assessment_link');
  return {
    id: message.id,
    category,
    from: message.from.slice(0, 200),
    subject: message.subject.slice(0, 300),
    received: message.date,
    deadline: deadlineOf(text),
    flags,
    suspicious: flags.some((f) => SUSPICIOUS.has(f)),
  };
}

const ORDER: InboxCategory[] = ['offer', 'assessment', 'interview', 'recruiter_reply', 'rejection', 'confirmation', 'other'];
/** Time-critical items first: suspicious last within a category is not hidden, just flagged. */
export function triage(messages: RawMessage[]): InboxItem[] {
  return messages.map(classify).sort((a, b) =>
    Number(b.deadline !== null) - Number(a.deadline !== null) || ORDER.indexOf(a.category) - ORDER.indexOf(b.category));
}
