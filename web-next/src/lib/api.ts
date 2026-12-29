import type {
  ActivationPayload,
  AgentDetail,
  ApprovalDecision,
  Bootstrap,
  OnboardingActivation,
  Industry,
  OnboardingPreview,
  ReportsDigest,
  CompanyOverview,
  DispatchResult,
  Kpis,
  LeadsResponse,
  PendingApproval,
  ReportsSummary,
  TopServices,
  Workforce,
} from "./types";

/** Same-origin /api/* by default; next.config.mjs proxies to the FastAPI backend. */
const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

type TokenWindow = Window & { apiToken?: () => Promise<string | null> | string | null };

/**
 * Reports endpoints are authenticated (current_user). The legacy web app may
 * expose a global apiToken(); otherwise we look for a session token saved by
 * the login screen. When either is missing the request simply goes without
 * an Authorization header and the backend decides.
 */
async function readToken(): Promise<string | null> {
  if (typeof window === "undefined") return null;
  const w = window as TokenWindow;
  try {
    if (typeof w.apiToken === "function") {
      const token = await w.apiToken();
      if (token) return token;
    }
  } catch {
    /* fall through to storage */
  }
  try {
    return window.localStorage.getItem("api_token") || window.localStorage.getItem("token");
  } catch {
    return null;
  }
}

async function detailOf(res: Response): Promise<string> {
  try {
    const body: unknown = await res.json();
    if (body && typeof body === "object" && "detail" in body) {
      const detail = (body as { detail: unknown }).detail;
      if (typeof detail === "string") return detail;
      if (Array.isArray(detail)) {
        const parts: string[] = [];
        for (const item of detail) {
          if (item && typeof item === "object" && "msg" in item) {
            const msg = (item as { msg: unknown }).msg;
            if (typeof msg === "string") parts.push(msg);
          }
        }
        if (parts.length) return parts.join("; ");
      }
    }
  } catch {
    /* non-JSON error body */
  }
  return "HTTP " + res.status;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = await readToken();
  const baseHeaders: Record<string, string> = { Accept: "application/json" };
  if (init?.headers) Object.assign(baseHeaders, init.headers as Record<string, string>);

  const attempt = (withToken: boolean): Promise<Response> =>
    fetch(API_BASE + path, {
      ...init,
      cache: "no-store",
      headers: withToken && token ? { ...baseHeaders, Authorization: "Bearer " + token } : baseHeaders,
    });

  let res = await attempt(Boolean(token));
  if (!res.ok && token) res = await attempt(false);
  if (!res.ok) throw new ApiError(res.status, await detailOf(res));
  if (res.status === 204) return undefined as unknown as T;
  return (await res.json()) as T;
}

export function getJson<T>(path: string): Promise<T> {
  return request<T>(path, { method: "GET" });
}

export function postJson<T>(path: string, body?: unknown): Promise<T> {
  if (body === undefined) return request<T>(path, { method: "POST" });
  return request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

/**
 * Activate the signed-in tenant's onboarding (POST /api/tenants/me/onboarding/activate).
 * Always sends the Bearer token when one exists; never retries without it, so a
 * missing/expired session surfaces as a clear 401 instead of silently failing.
 */
export async function activateOnboarding(payload: ActivationPayload): Promise<OnboardingActivation> {
  const token = await readToken();
  const headers: Record<string, string> = { Accept: "application/json", "Content-Type": "application/json" };
  if (token) headers.Authorization = "Bearer " + token;
  const res = await fetch(API_BASE + "/api/tenants/me/onboarding/activate", {
    method: "POST",
    cache: "no-store",
    credentials: "same-origin",
    headers,
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new ApiError(res.status, await detailOf(res));
  return (await res.json()) as OnboardingActivation;
}

export const api = {
  bootstrap: () => getJson<Bootstrap>("/api/bootstrap"),
  kpis: () => getJson<Kpis>("/api/kpis"),
  overview: (days: number) => getJson<CompanyOverview>("/api/company/overview?days=" + days),
  workforce: (limit = 200) => getJson<Workforce>("/api/company/workforce?limit=" + limit),
  dispatch: (department: string, instruction: string) =>
    postJson<DispatchResult>("/api/company/workforce/dispatch", { department, instruction }),
  leads: (limit = 50) => getJson<LeadsResponse>("/api/leads?limit=" + limit),
  reportsSummary: (days: ReportWindow) => getJson<ReportsSummary>("/api/reports/summary?days=" + days),
  topServices: (days: ReportWindow) => getJson<TopServices>("/api/reports/top-services?days=" + days),
  /** Legacy pending-approval route: /api/approvals/{thread_id}?decision=approve|reject */
  decidePending: (threadId: string, decision: "approve" | "reject") =>
    postJson<ApprovalDecision>("/api/approvals/" + encodeURIComponent(threadId) + "?decision=" + decision),
  industries: async (): Promise<Industry[]> => {
    const data = await getJson<Industry[] | { industries?: Industry[] }>("/api/industries");
    return Array.isArray(data) ? data : data.industries ?? [];
  },
  onboardingPreview: (industry: string, activities: string[] = []) =>
    postJson<OnboardingPreview>("/api/onboarding/preview", { industry, activities }),
  activateOnboarding: (payload: ActivationPayload) => activateOnboarding(payload),
  agents: async (): Promise<AgentDetail[]> => {
    const data = await getJson<AgentDetail[] | { agents?: AgentDetail[] }>("/api/agents");
    return Array.isArray(data) ? data : data.agents ?? [];
  },
  reportsDigest: () => getJson<ReportsDigest>("/api/reports/digest"),
};

/** /api/reports/* only accepts 7 or 30 days. */
export type ReportWindow = 7 | 30;

export function isPendingApproval(value: PendingApproval): boolean {
  return typeof value.thread_id === "string" && value.thread_id.length > 0;
}
