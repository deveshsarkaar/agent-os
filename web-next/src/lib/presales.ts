import { getJson } from "./api";
import type {
  FollowupsResponse,
  OutreachSendsResponse,
  OutreachStatus,
  ReportsDaily,
  VisitsResponse,
} from "./types";

/** Query parameters accepted by GET /api/followups. */
export interface FollowupQuery {
  view?: "all" | "due" | "upcoming";
  status?: string;
  lead_id?: number;
  visit_id?: number;
  limit?: number;
  offset?: number;
}

function qs(params: Record<string, string | number | undefined>): string {
  const parts: string[] = [];
  for (const key of Object.keys(params)) {
    const value = params[key];
    if (value !== undefined && value !== null && value !== "") {
      parts.push(encodeURIComponent(key) + "=" + encodeURIComponent(String(value)));
    }
  }
  return parts.length ? "?" + parts.join("&") : "";
}

/** Presales read-only calls built on the existing backend contracts. No mock data. */
export const presalesApi = {
  /** GET /api/reports/daily?day= — median first-reply seconds and daily counts. */
  dailyReport: (day: string) => getJson<ReportsDaily>("/api/reports/daily" + qs({ day })),

  /** GET /api/followups — stored follow-up tasks, optionally for one lead/visit. */
  followups: (params: FollowupQuery = {}) =>
    getJson<FollowupsResponse>(
      "/api/followups" + qs({
        view: params.view,
        status: params.status,
        lead_id: params.lead_id,
        visit_id: params.visit_id,
        limit: params.limit,
        offset: params.offset,
      })
    ),

  /** GET /api/visits?lead_id= — visits linked to one lead. */
  visitsForLead: (leadId: number, limit = 50) =>
    getJson<VisitsResponse>("/api/visits" + qs({ lead_id: leadId, limit })),

  /** GET /api/outreach/status — configured channels and their capability status. */
  outreachStatus: () => getJson<OutreachStatus>("/api/outreach/status"),

  /** GET /api/outreach/sends — stored outreach send records. */
  outreachSends: (limit = 25) =>
    getJson<OutreachSendsResponse>("/api/outreach/sends" + qs({ limit })),
};

export function errText(reason: unknown): string {
  if (reason instanceof Error) return reason.message;
  return String(reason);
}

/** Display a backend timestamp; missing values stay an em dash. */
export function fmtDateTime(value: unknown): string {
  if (!value) return "—";
  const d = new Date(String(value));
  if (Number.isNaN(d.getTime())) return String(value);
  try {
    return d.toLocaleString("en-IN", {
      day: "2-digit",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return d.toISOString().slice(0, 16).replace("T", " ");
  }
}

/** Local calendar date as YYYY-MM-DD for the daily report picker. */
export function localDayISO(date = new Date()): string {
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const d = String(date.getDate()).padStart(2, "0");
  return date.getFullYear() + "-" + m + "-" + d;
}

/** A numeric field only when the backend actually returned a finite number. */
export function countOf(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** Show seconds only when measured; a missing value is never a zero. */
export function secondsLabel(value: unknown): string {
  const n = countOf(value);
  return n === null ? "—" : Math.round(n * 10) / 10 + "s";
}
