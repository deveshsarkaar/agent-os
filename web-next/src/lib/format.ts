/** Display helpers; every value can be missing and stays an em dash. */

export function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function inr(value: unknown, currency?: string): string {
  const n = num(value);
  if (n === null) return "—";
  const cur = (currency || "INR").toUpperCase();
  const symbol = cur === "INR" ? "₹" : cur === "USD" ? "$" : cur === "GBP" ? "£" : "€";
  const abs = Math.abs(n);
  if (cur === "INR") {
    if (abs >= 10000000) return symbol + (n / 10000000).toFixed(1).replace(/\.0$/, "") + "Cr";
    if (abs >= 100000) return symbol + (n / 100000).toFixed(1).replace(/\.0$/, "") + "L";
    if (abs >= 1000) return symbol + (n / 1000).toFixed(1).replace(/\.0$/, "") + "k";
  }
  return symbol + n.toLocaleString("en-IN");
}

export function compact(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return value.toLocaleString("en-IN");
}

export function pct(value: unknown): string {
  const n = num(value);
  if (n === null) return "";
  return (n > 0 ? "+" : "") + (Math.round(n * 10) / 10) + "%";
}

export function ago(minutes: unknown, createdAt?: string | null): string {
  let mins = num(minutes);
  if (mins === null && createdAt) {
    const then = new Date(createdAt).getTime();
    if (!Number.isNaN(then)) mins = Math.max(0, Math.round((Date.now() - then) / 60000));
  }
  if (mins === null) return "";
  if (mins < 1) return "just now";
  if (mins < 60) return mins + " min ago";
  if (mins < 1440) return Math.round(mins / 60) + " hr ago";
  return Math.round(mins / 1440) + " d ago";
}

export function initials(name: string | undefined | null): string {
  return String(name || "NA").trim().split(/\s+/).slice(0, 2).map((p) => p[0] || "").join("").toUpperCase();
}

export function titleCase(key: string | undefined | null): string {
  return String(key || "").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export function statusWord(status: string | undefined | null): string {
  const v = String(status || "").trim().toLowerCase();
  if (!v) return "ready";
  return v === "idle" ? "ready" : v;
}

const AVATAR_COLOURS = ["#2563eb", "#0ea5e9", "#7c3aed", "#f97316", "#059669", "#db2777", "#4f46e5", "#0891b2"];

export function colorFor(seed: string): string {
  let n = 0;
  for (let i = 0; i < seed.length; i++) n = (n * 31 + seed.charCodeAt(i)) % 9973;
  return AVATAR_COLOURS[n % AVATAR_COLOURS.length];
}

export function isWorking(status: string | undefined | null): boolean {
  return ["working", "busy", "running"].includes(String(status || "").toLowerCase());
}
