const inr = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

/** 1000000 paise -> "₹10,000.00" (Indian digit grouping: ₹1,42,000.00). */
export function formatPaise(paise: number): string {
  return inr.format(paise / 100);
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-11-06" -> "6 Nov". Parsed by hand so the time zone can never shift the day. */
export function formatShortDate(isoDate: string): string {
  const [, month, day] = isoDate.split("-").map(Number);
  return `${day} ${MONTHS[month - 1]}`;
}

/** "2026-11-11" -> "11 Nov 2026". */
export function formatLongDate(isoDate: string): string {
  const [year] = isoDate.split("-");
  return `${formatShortDate(isoDate)} ${year}`;
}

const dateTime = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata",
  day: "numeric",
  month: "short",
  hour: "numeric",
  minute: "2-digit",
});

/** A UTC timestamp shown in India time: "6 Nov, 3:40 pm". */
export function formatDateTime(iso: string): string {
  return dateTime.format(new Date(iso));
}

/** "₹2,340.50" or "2340.5" -> 234050 paise; null if it is not a positive amount with ≤ 2 decimals. */
export function parseRupeesToPaise(text: string): number | null {
  const cleaned = text.replace(/[₹,\s]/g, "");
  if (!/^\d+(\.\d{1,2})?$/.test(cleaned)) return null;
  const [whole, frac = ""] = cleaned.split(".");
  const paise = Number(whole) * 100 + Number(frac.padEnd(2, "0"));
  return paise > 0 ? paise : null;
}

/** 5242880 -> "5 MB", 48213 -> "47 KB". */
export function formatBytes(n: number): string {
  if (n >= 1024 * 1024) return `${Number((n / (1024 * 1024)).toFixed(1))} MB`;
  return `${Math.max(1, Math.round(n / 1024))} KB`;
}

// Same rule as services/masking.py: 12 to 19 digits, optionally split by spaces or dashes.
const LONG_NUMBER = /\b(?:\d[ -]?){8,15}(\d{4})\b/g;

/** Show only the last 4 digits of any card or account number in free text (CLAUDE.md rule 8). */
export function maskCardNumbers(text: string): string {
  return text.replace(LONG_NUMBER, (_match, last4: string) => `XXXX${last4}`);
}
