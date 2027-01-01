import { ApiError, getJson, postJson } from "./api";

/**
 * Lead Finder (prospecting) client contract.
 * Backend is being built separately; these are the endpoints this screen calls.
 * Anything missing (404/405/501) or unconfigured (provider key) is surfaced as
 * an honest Backend pending state, never replaced with mock rows.
 *
 *   GET  /api/lead-finder/jobs                       -> { jobs: Job[] } | Job[]
 *   POST /api/lead-finder/jobs                       -> Job | { job: Job } | { id }
 *   GET  /api/lead-finder/jobs/{id}                  -> Job | { job: Job }
 *   POST /api/lead-finder/jobs/{id}/add-to-leads     -> { added_count | added[] | leads[] , message? }
 */

const API = "/api/lead-finder";

export type EmailStatus = "valid" | "risky" | "unknown" | "invalid";
export type StageStatus = "pending" | "running" | "done" | "blocked" | "other";

export interface LeadFinderStage {
  key: string;
  label: string;
  count: number | null;
  status: StageStatus;
  rawStatus: string;
  reason: string;
}

export interface LeadFinderLink {
  label: string;
  url: string;
}

export interface LeadFinderResult {
  id: string;
  name: string;
  category: string;
  area: string;
  rating: number | null;
  reviews: number | null;
  owner: string;
  phone: string;
  email: string;
  emailStatus: EmailStatus;
  links: LeadFinderLink[];
  brief: string;
  outreach: string;
  added: boolean;
}

export interface LeadFinderCounts {
  businesses: number | null;
  emails_valid: number | null;
  emails_risky: number | null;
  emails_invalid: number | null;
  emails_unknown: number | null;
}

export interface LeadFinderJob {
  id: string;
  status: string;
  statusRaw: string;
  business_type: string;
  area: string;
  radius_km: number | null;
  limit: number | null;
  created_at: string;
  stages: LeadFinderStage[];
  results: LeadFinderResult[];
  counts: LeadFinderCounts;
}

export interface NewLeadFinderJob {
  business_type: string;
  area: string;
  radius_km: number;
  limit: number;
}

export type LeadFinderErrorKind = "pending" | "config" | "auth" | "error";

export interface LeadFinderError {
  kind: LeadFinderErrorKind;
  title: string;
  detail: string;
  status: number | null;
}

export const LEAD_FINDER_STAGES: Array<{ key: string; label: string }> = [
  { key: "discover", label: "Google Maps discover" },
  { key: "visit", label: "Website/social visit" },
  { key: "extract", label: "Contact extract" },
  { key: "verify", label: "Email verify" },
  { key: "research", label: "AI research" },
  { key: "delivered", label: "Delivered" },
];

/* --------------------------------------------------------------- helpers */
function isObj(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}
function canon(v: unknown): string {
  return String(v == null ? "" : v).trim().toLowerCase().replace(/[\s-]+/g, "_");
}
function getPath(o: unknown, path: string): unknown {
  const parts = path.split(".");
  let cur: unknown = o;
  for (const part of parts) {
    if (cur === null || cur === undefined) return undefined;
    if (typeof cur !== "object") return undefined;
    cur = (cur as Record<string, unknown>)[part];
  }
  return cur;
}
function firstValue(o: unknown, paths: string[]): unknown {
  if (!o || typeof o !== "object") return null;
  for (const p of paths) {
    const v = getPath(o, p);
    if (v !== undefined && v !== null && v !== "") return v;
  }
  return null;
}
function firstText(o: unknown, paths: string[]): string {
  const v = firstValue(o, paths);
  if (v === null || typeof v === "object") return "";
  return String(v).trim();
}
function firstNumber(o: unknown, paths: string[]): number | null {
  const v = firstValue(o, paths);
  if (v === null || typeof v === "object" || typeof v === "boolean") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}
export function prettyStatus(s: string): string {
  const t = String(s || "").replace(/_/g, " ").trim();
  if (!t) return "unknown";
  return t.charAt(0).toUpperCase() + t.slice(1);
}
export function fmtJobDate(iso: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  try {
    return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) + ", " +
      d.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });
  } catch {
    return iso;
  }
}

/* ----------------------------------------------------------- normalizers */
export function normJobStatus(raw: unknown): string {
  const s = canon(raw);
  if (!s) return "";
  if (["pending", "queued", "created", "new", "scheduled", "waiting"].includes(s)) return "pending";
  if (["running", "in_progress", "processing", "active", "working", "discovering", "enriching", "started"].includes(s)) return "running";
  if (["done", "completed", "complete", "finished", "success", "succeeded", "delivered", "ready"].includes(s)) return "done";
  if (["blocked", "failed", "error", "errored", "cancelled", "canceled", "stopped", "partial"].includes(s)) return "blocked";
  return s;
}
export function normStageStatus(raw: unknown): StageStatus {
  const s = canon(raw);
  if (!s || ["pending", "queued", "waiting", "todo", "not_started", "scheduled"].includes(s)) return "pending";
  if (["running", "in_progress", "active", "processing", "working", "started", "busy"].includes(s)) return "running";
  if (["done", "completed", "complete", "success", "succeeded", "ok", "finished", "passed"].includes(s)) return "done";
  if (["blocked", "failed", "fail", "error", "errored", "denied", "unavailable", "rate_limited", "no_key", "missing_key", "stopped"].includes(s)) return "blocked";
  return "other";
}
export function stageKeyFor(name: unknown, idx: number): string {
  const s = canon(name);
  if (s) {
    if (s.includes("research") || s === "ai" || s.startsWith("ai_")) return "research";
    if (s.includes("discover") || s.includes("google") || s.includes("maps") || s === "search" || s.startsWith("search_")) return "discover";
    if (s.includes("visit") || s.includes("website") || s.includes("social") || s.includes("enrich")) return "visit";
    if (s.includes("extract") || s.includes("contact")) return "extract";
    if (s.includes("verif") || s.includes("email")) return "verify";
    if (s.includes("deliver")) return "delivered";
    return "";
  }
  if (idx >= 0 && idx < LEAD_FINDER_STAGES.length) return LEAD_FINDER_STAGES[idx].key;
  return "";
}
export function normStages(raw: unknown): LeadFinderStage[] {
  const container = firstValue(raw, ["stages", "progress.stages", "steps", "pipeline"]);
  const byKey: Record<string, Record<string, unknown>> = {};
  if (Array.isArray(container)) {
    container.forEach((item, idx) => {
      if (!isObj(item)) return;
      const nm = firstText(item, ["key", "id", "stage", "name", "label", "title"]);
      const k = stageKeyFor(nm, nm ? -1 : idx);
      if (k && !byKey[k]) byKey[k] = item;
    });
  } else if (isObj(container)) {
    Object.keys(container).forEach((k) => {
      const kk = stageKeyFor(k, -1);
      if (!kk) return;
      const val = container[k];
      byKey[kk] = isObj(val) ? val : { status: val };
    });
  }
  return LEAD_FINDER_STAGES.map((def) => {
    const it = byKey[def.key];
    if (!it) return { key: def.key, label: def.label, count: null, status: "pending", rawStatus: "", reason: "Abhi shuru nahi hua." };
    const rawStatus = firstText(it, ["status", "state"]);
    const status = normStageStatus(rawStatus);
    const count = firstNumber(it, ["count", "total", "found", "processed", "results_count", "items_count", "counts.found", "counts.total", "counts.count"]);
    let reason = firstText(it, ["reason", "blocked_reason", "block_reason", "error", "message", "detail", "note"]);
    if (status === "blocked" && !reason) reason = "Blocked - backend ne is stage ka reason nahi bheja.";
    else if (status === "pending" && !reason) reason = "Abhi shuru nahi hua.";
    else if (status === "running" && !reason) reason = "Chal raha hai...";
    return { key: def.key, label: def.label, count, status, rawStatus: rawStatus || "unknown", reason };
  });
}
export function safeUrl(raw: unknown): string {
  if (typeof raw !== "string") return "";
  let u = raw.trim();
  if (!u) return "";
  if (u.startsWith("//")) u = "https:" + u;
  if (!/^https?:\/\//i.test(u)) u = "https://" + u;
  try {
    const parsed = new URL(u);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return "";
    if (!parsed.hostname.includes(".")) return "";
    return parsed.href;
  } catch {
    return "";
  }
}
export function labelFromUrl(u: string): string {
  try {
    const h = new URL(u).hostname.toLowerCase().replace(/^www\./, "");
    if (h.startsWith("linkedin.")) return "LinkedIn";
    if (h.startsWith("instagram.")) return "Instagram";
    if (h.startsWith("facebook.")) return "Facebook";
    if (h === "x.com" || h.startsWith("twitter.")) return "X";
    if (h.startsWith("youtube.") || h === "youtu.be") return "YouTube";
    if (h === "wa.me" || h.startsWith("whatsapp.")) return "WhatsApp";
    if (h.startsWith("threads.")) return "Threads";
    if (h.startsWith("google.")) return "Google";
    const first = h.split(".")[0];
    return first ? first.charAt(0).toUpperCase() + first.slice(1) : "Link";
  } catch {
    return "Link";
  }
}
export function collectLinks(r: Record<string, unknown>): LeadFinderLink[] {
  const out: LeadFinderLink[] = [];
  const seen: Record<string, boolean> = {};
  const add = (label: string, urlRaw: unknown): void => {
    const u = safeUrl(urlRaw);
    if (!u || seen[u]) return;
    seen[u] = true;
    out.push({ label: label || labelFromUrl(u), url: u });
  };
  let websiteRaw = firstValue(r, ["website", "website_url", "site_url", "homepage"]);
  if (isObj(websiteRaw)) websiteRaw = firstText(websiteRaw, ["url", "href"]);
  add("Website", typeof websiteRaw === "string" ? websiteRaw : "");
  const sObj = firstValue(r, ["socials", "social_links", "social", "profiles", "links"]);
  if (Array.isArray(sObj)) {
    sObj.forEach((it) => {
      if (typeof it === "string") add("", it);
      else if (isObj(it)) add(firstText(it, ["label", "type", "network", "name", "platform"]), firstText(it, ["url", "href", "link"]));
    });
  } else if (isObj(sObj)) {
    ["linkedin", "instagram", "facebook", "twitter", "x", "youtube", "whatsapp", "threads"].forEach((k) => {
      const val = sObj[k];
      if (typeof val === "string") add("", val);
      else if (isObj(val)) add(firstText(val, ["label", "name", "network"]), firstText(val, ["url", "href", "link"]));
    });
  }
  [["linkedin_url"], ["linkedin"], ["instagram_url"], ["facebook_url"], ["twitter_url"], ["youtube_url"]].forEach((pair) => {
    const v = firstValue(r, [pair[0]]);
    if (typeof v === "string") add("", v);
  });
  return out;
}
export function normalizeEmailStatus(raw: unknown): EmailStatus {
  if (raw === true) return "valid";
  if (raw === false) return "unknown";
  const s = canon(raw);
  if (!s) return "unknown";
  if (["valid", "verified", "deliverable", "ok", "good", "safe", "passed", "pass"].includes(s)) return "valid";
  if (["risky", "risk", "catch_all", "catchall", "accept_all", "role", "role_based", "disposable", "uncertain", "maybe", "greylisted", "low_confidence"].includes(s)) return "risky";
  if (["invalid", "undeliverable", "bounced", "bad", "rejected", "fail", "failed", "not_valid", "dead"].includes(s)) return "invalid";
  return "unknown";
}
export function normResult(input: unknown, index: number): LeadFinderResult {
  const r: Record<string, unknown> = isObj(input) ? input : {};
  const contacts: Record<string, unknown> = isObj(r.contacts) ? r.contacts : {};
  const id = firstText(r, ["id", "result_id", "business_id", "place_id"]) || "row-" + index;
  const name = firstText(r, ["business_name", "name", "title", "display_name", "company_name"]) || "Unnamed business";
  let category = firstText(r, ["category", "primary_category", "category_name", "type"]);
  if (!category && Array.isArray(r.categories) && r.categories.length) category = String(r.categories[0]);
  if (!category && Array.isArray(r.types) && r.types.length) category = String(r.types[0]);
  const area = firstText(r, ["area", "locality", "city", "formatted_address", "address", "address_text"]);
  const rating = firstNumber(r, ["rating", "google_rating", "stars"]);
  const reviews = firstNumber(r, ["reviews_count", "review_count", "user_ratings_total", "ratings_count", "reviews"]);
  const owner = firstText(r, ["owner_name", "owner", "owner.name", "contact_name", "decision_maker"]) || firstText(contacts, ["owner_name", "owner", "name"]);
  const phone = firstText(r, ["phone", "phone_number", "formatted_phone_number", "mobile", "owner_phone"]) || firstText(contacts, ["phone", "phone_number", "mobile"]);
  const email = firstText(r, ["email", "owner_email", "contact_email"]) || firstText(contacts, ["email"]);
  let evRaw: unknown = firstValue(r, ["email_status", "email_verified", "email_verdict", "verification", "verify_status", "email.status", "email.status_label"]);
  if (evRaw === null) evRaw = firstValue(contacts, ["email_status", "status", "verified"]);
  if (isObj(evRaw)) evRaw = firstText(evRaw, ["status", "verdict", "result", "label"]);
  const emailStatus = normalizeEmailStatus(evRaw);
  const brief = firstText(r, ["ai_research_brief", "research_brief", "ai_brief", "brief", "ai_summary", "summary", "research.brief", "ai_research.brief"]);
  const outreach = firstText(r, ["suggested_outreach", "outreach_line", "personal_outreach", "personalised_outreach", "personalized_outreach", "suggested_line", "outreach.suggested_line", "ai_research.suggested_outreach"]);
  const addedRaw = firstValue(r, ["added_to_leads", "added", "is_added", "in_leads"]);
  return {
    id, name, category, area, rating, reviews, owner, phone, email, emailStatus,
    links: collectLinks(r), brief, outreach, added: addedRaw === true,
  };
}
function countFrom(raw: Record<string, unknown>, c: Record<string, unknown>, keys: string[]): number | null {
  for (const k of keys) {
    let v = c[k];
    if (v === undefined || v === null) v = raw[k];
    if (typeof v === "number" && Number.isFinite(v)) return v;
    if (typeof v === "string" && v.trim() !== "" && Number.isFinite(Number(v))) return Number(v);
  }
  return null;
}
function countsFor(raw: Record<string, unknown>): LeadFinderCounts {
  const c: Record<string, unknown> = isObj(raw.counts) ? raw.counts : {};
  return {
    businesses: countFrom(raw, c, ["businesses", "businesses_count", "business_count", "total_businesses", "businesses_found", "total"]),
    emails_valid: countFrom(raw, c, ["emails_valid", "valid_emails", "email_valid", "emails_valid_count", "valid"]),
    emails_risky: countFrom(raw, c, ["emails_risky", "risky_emails", "risky"]),
    emails_invalid: countFrom(raw, c, ["emails_invalid", "invalid_emails", "email_invalid", "emails_invalid_count", "invalid"]),
    emails_unknown: countFrom(raw, c, ["emails_unknown", "unknown_emails", "emails_unverified", "unknown"]),
  };
}
export function normalizeJob(input: unknown, opts?: { fallbackId?: string; assumeQueued?: boolean }): LeadFinderJob {
  const o = opts || {};
  const raw: Record<string, unknown> = isObj(input) ? input : {};
  const id = firstText(raw, ["id", "job_id", "jobId", "uuid"]) || o.fallbackId || "";
  const statusRaw = firstText(raw, ["status", "state", "job_status"]);
  const status = normJobStatus(statusRaw) || (o.assumeQueued ? "pending" : "");
  const stages = normStages(raw);
  const resultsRaw = firstValue(raw, ["results", "leads", "items", "businesses", "rows"]);
  const results = Array.isArray(resultsRaw) ? resultsRaw.filter(isObj).map(normResult) : [];
  const counts = countsFor(raw);
  if (results.length) {
    if (counts.businesses === null) counts.businesses = results.length;
    const hasAnyEmail = counts.emails_valid !== null || counts.emails_risky !== null || counts.emails_invalid !== null || counts.emails_unknown !== null;
    if (!hasAnyEmail) {
      let v = 0, ri = 0, inv = 0, un = 0;
      results.forEach((r) => {
        if (r.emailStatus === "valid") v++;
        else if (r.emailStatus === "risky") ri++;
        else if (r.emailStatus === "invalid") inv++;
        else un++;
      });
      counts.emails_valid = v; counts.emails_risky = ri; counts.emails_invalid = inv; counts.emails_unknown = un;
    }
  }
  return {
    id, status, statusRaw,
    business_type: firstText(raw, ["business_type", "business", "query", "keyword", "category", "search_query"]),
    area: firstText(raw, ["area", "locality", "location", "city", "search_area"]),
    radius_km: firstNumber(raw, ["radius_km", "radius", "distance_km"]),
    limit: firstNumber(raw, ["limit", "requested_limit", "max_results"]),
    created_at: firstText(raw, ["created_at", "created", "started_at", "submitted_at"]),
    stages, results, counts,
  };
}
export function normalizeJobsResponse(data: unknown): LeadFinderJob[] {
  const list = Array.isArray(data) ? data : firstValue(data, ["jobs", "items", "results", "data", "data.jobs", "data.items"]);
  if (!Array.isArray(list)) return [];
  return list.filter(isObj).map((raw) => normalizeJob(raw, {}));
}
export function isLeadFinderJobRunning(job: LeadFinderJob | null): boolean {
  if (!job) return false;
  const s = canon(job.status);
  if (["done", "completed", "complete", "finished", "success", "succeeded", "delivered", "blocked", "failed", "error", "cancelled", "canceled", "partial"].includes(s)) return false;
  if (["pending", "queued", "created", "new", "running", "in_progress", "processing", "active", "working"].includes(s)) return true;
  return job.stages.some((st) => st.status === "running");
}
export function jobMetaText(job: LeadFinderJob): string {
  const parts: string[] = [];
  parts.push(job.business_type || "Business type -");
  parts.push(job.area || "Area -");
  parts.push(job.radius_km !== null ? job.radius_km + " km radius" : "Radius -");
  parts.push(job.limit !== null ? "limit " + job.limit : "Limit -");
  if (job.created_at) parts.push(fmtJobDate(job.created_at));
  return parts.join(" \u00b7 ");
}

/* ------------------------------------------------------------------- api */
export async function fetchLeadFinderJobs(): Promise<LeadFinderJob[]> {
  const data = await getJson<unknown>(API + "/jobs");
  return normalizeJobsResponse(data);
}
export async function fetchLeadFinderJob(id: string): Promise<LeadFinderJob> {
  const data = await getJson<unknown>(API + "/jobs/" + encodeURIComponent(id));
  const raw = isObj(data) && isObj(data.job) ? data.job : data;
  const job = normalizeJob(raw, { fallbackId: id });
  if (!job.id) job.id = id;
  return job;
}
export async function createLeadFinderJob(input: NewLeadFinderJob): Promise<LeadFinderJob> {
  const data = await postJson<unknown>(API + "/jobs", input);
  const raw = isObj(data) && isObj(data.job) ? data.job : data;
  const job = normalizeJob(raw, { assumeQueued: true });
  if (!job.id) job.id = firstText(data, ["id", "job_id", "jobId"]);
  if (!job.id) throw new Error("Job create hua par response me job id nahi mili.");
  return job;
}
export async function addLeadFinderResults(jobId: string, resultIds: string[]): Promise<{ added: number; message: string }> {
  const data = await postJson<unknown>(API + "/jobs/" + encodeURIComponent(jobId) + "/add-to-leads", { result_ids: resultIds });
  let added: number | null = null;
  if (isObj(data)) {
    if (typeof data.added_count === "number") added = data.added_count;
    else if (Array.isArray(data.added)) added = data.added.length;
    else if (typeof data.added === "number") added = data.added;
    else if (Array.isArray(data.lead_ids)) added = data.lead_ids.length;
    else if (Array.isArray(data.leads)) added = data.leads.length;
  }
  if (added === null) added = resultIds.length;
  let message = added + " lead" + (added === 1 ? "" : "s") + " me add ho gaye.";
  if (isObj(data) && typeof data.message === "string" && data.message.trim()) message = data.message.trim();
  if (isObj(data) && Array.isArray(data.skipped) && data.skipped.length) message += " " + data.skipped.length + " skip hue.";
  return { added, message };
}
export function classifyLeadFinderError(err: unknown): LeadFinderError {
  let status: number | null = null;
  let detail = "Request failed";
  if (err instanceof ApiError) { status = err.status; detail = err.message || detail; }
  else if (err instanceof Error) { detail = err.message || detail; }
  const lower = detail.toLowerCase();
  if (status === 401 || status === 403) {
    return { kind: "auth", status, title: "Sign in chahiye (HTTP " + status + ")", detail: "Workspace session se sign in karke page reload karo. " + detail };
  }
  if (status === 404 || status === 405 || status === 501) {
    return { kind: "pending", status, title: "Backend pending", detail: "Lead Finder API abhi backend me nahi hai (HTTP " + status + "). API aane par ye screen khud live ho jayegi." };
  }
  if (/api[_ ]?key|not configured|configured nahi|missing key|no key|key missing|credential|provider key|google key|maps key/i.test(lower)) {
    return { kind: "config", status, title: "Backend pending / key configured nahi", detail };
  }
  if (status === null && err instanceof TypeError) {
    return { kind: "error", status: null, title: "API tak nahi pahuncha", detail: "Network request fail hui: " + detail };
  }
  return { kind: "error", status, title: "API error" + (status ? " (HTTP " + status + ")" : ""), detail };
}
