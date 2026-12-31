import type {
  ActivationPayload,
  AgentDetail,
  AuthMe,
  LoginPayload,
  LoginResponse,
  RegisterPayload,
  RegisterResponse,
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
  IntegrationsResponse,
  PropertiesResponse,
  VisitsResponse,
  Visit,
  CreateVisitPayload,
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

const TOKEN_KEYS = ["api_token", "token", "access_token", "auth_token"] as const;

function cleanToken(value: unknown): string | null {
  const token = String(value == null ? "" : value).trim().replace(/^Bearer\s+/i, "");
  return token || null;
}

/** Save the login token under the same key the legacy onboarding client reads. */
export function saveAuthToken(token: string): boolean {
  const value = cleanToken(token);
  if (!value || typeof window === "undefined") return false;
  try {
    window.localStorage.setItem("api_token", value);
    return true;
  } catch {
    /* fall through to sessionStorage */
  }
  try {
    window.sessionStorage.setItem("api_token", value);
    return true;
  } catch {
    return false;
  }
}

/** Remove every token key either client reads, so logout really signs out locally. */
export function clearAuthTokens(): void {
  if (typeof window === "undefined") return;
  for (const key of TOKEN_KEYS) {
    try { window.localStorage.removeItem(key); } catch { /* ignore */ }
    try { window.sessionStorage.removeItem(key); } catch { /* ignore */ }
  }
}

/**
 * Reports endpoints are authenticated (current_user). The legacy web app may
 * expose a global apiToken(); otherwise we look for a session token saved by
 * the login screen or onboarding auth panel. When either is missing the request
 * simply goes without an Authorization header and the backend decides.
 */
export async function readAuthToken(): Promise<string | null> {
  if (typeof window === "undefined") return null;
  const w = window as TokenWindow;
  try {
    if (typeof w.apiToken === "function") {
      const token = cleanToken(await w.apiToken());
      if (token) return token;
    }
  } catch {
    /* fall through to storage */
  }
  try {
    for (const key of TOKEN_KEYS) {
      const token = cleanToken(window.localStorage.getItem(key) || window.sessionStorage.getItem(key));
      if (token) return token;
    }
  } catch {
    /* storage unavailable */
  }
  return null;
}

const readToken = readAuthToken;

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

async function authPost<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(API_BASE + path, {
    method: "POST",
    cache: "no-store",
    credentials: "same-origin",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new ApiError(res.status, await detailOf(res));
  return (await res.json()) as T;
}

/** POST /api/auth/login {email, password} -> {token}. */
export function login(payload: LoginPayload): Promise<LoginResponse> {
  return authPost<LoginResponse>("/api/auth/login", payload);
}

/** POST /api/auth/register {email, password, name?, company, industry} -> {token, tenant_id}. */
export function registerAccount(payload: RegisterPayload): Promise<RegisterResponse> {
  return authPost<RegisterResponse>("/api/auth/register", payload);
}

/** POST /api/auth/logout (Bearer) -> {ok, revoked}. Revokes exactly this token. */
export async function logout(): Promise<{ ok: boolean; revoked: boolean }> {
  const token = await readAuthToken();
  const headers: Record<string, string> = { Accept: "application/json" };
  if (token) headers.Authorization = "Bearer " + token;
  const res = await fetch(API_BASE + "/api/auth/logout", {
    method: "POST",
    cache: "no-store",
    credentials: "same-origin",
    headers,
  });
  if (!res.ok) throw new ApiError(res.status, await detailOf(res));
  return (await res.json()) as { ok: boolean; revoked: boolean };
}

/** GET /api/me (Bearer) -> current user; used to restore/confirm the session. */
export async function authMe(): Promise<AuthMe> {
  const token = await readAuthToken();
  const headers: Record<string, string> = { Accept: "application/json" };
  if (token) headers.Authorization = "Bearer " + token;
  const res = await fetch(API_BASE + "/api/me", {
    method: "GET",
    cache: "no-store",
    credentials: "same-origin",
    headers,
  });
  if (!res.ok) throw new ApiError(res.status, await detailOf(res));
  return (await res.json()) as AuthMe;
}

export const api = {
  bootstrap: () => getJson<Bootstrap>("/api/bootstrap"),
  kpis: () => getJson<Kpis>("/api/kpis"),
  overview: (days: number) => getJson<CompanyOverview>("/api/company/overview?days=" + days),
  workforce: (limit = 200) => getJson<Workforce>("/api/company/workforce?limit=" + limit),
  dispatch: (department: string, instruction: string) =>
    postJson<DispatchResult>("/api/company/workforce/dispatch", { department, instruction }),
  leads: (limit = 50) => getJson<LeadsResponse>("/api/leads?limit=" + limit),
  properties: (limit = 100) => getJson<PropertiesResponse>("/api/properties?limit=" + limit),
  visits: (limit = 100) => getJson<VisitsResponse>("/api/visits?limit=" + limit),
  createVisit: (payload: CreateVisitPayload) => postJson<Visit>("/api/visits", payload),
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
  login,
  register: registerAccount,
  logout,
  me: authMe,
  agents: async (): Promise<AgentDetail[]> => {
    const data = await getJson<AgentDetail[] | { agents?: AgentDetail[] }>("/api/agents");
    return Array.isArray(data) ? data : data.agents ?? [];
  },
  reportsDigest: () => getJson<ReportsDigest>("/api/reports/digest"),
  integrations: () => getJson<IntegrationsResponse>("/api/integrations"),
};

/** /api/reports/* only accepts 7 or 30 days. */
export type ReportWindow = 7 | 30;

export function isPendingApproval(value: PendingApproval): boolean {
  return typeof value.thread_id === "string" && value.thread_id.length > 0;
}
