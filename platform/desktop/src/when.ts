/**
 * Dates and times the way the Desk shows them: day before month with the month's name, 24-hour clock and
 * the time zone named, so "3/4" can never mean two dates and a wrong computer clock is visible.
 * The zone is the computer's own unless one is given (tests pass one to be independent of the machine).
 */
type When = Date | number | string;

function at(value: When): Date | null {
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

function format(value: When, options: Intl.DateTimeFormatOptions, timeZone?: string): string {
  const date = at(value);
  return date ? new Intl.DateTimeFormat('en-GB', { ...options, ...(timeZone ? { timeZone } : {}) }).format(date) : 'Unknown';
}

/** "21 Dec 2026, 13:30 GST" (or "GMT+4", depending on the ICU data) */
export const formatWhen = (value: When, timeZone?: string): string =>
  format(value, { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZoneName: 'short' }, timeZone);

/** "21 Dec 2026", for all-day events and expiry dates. */
export const formatDay = (value: When, timeZone?: string): string =>
  format(value, { day: 'numeric', month: 'short', year: 'numeric' }, timeZone);

/** "13:30 GMT+4", for short-lived things such as a code that expires in minutes. */
export const formatTime = (value: When, timeZone?: string): string =>
  format(value, { hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZoneName: 'short' }, timeZone);
