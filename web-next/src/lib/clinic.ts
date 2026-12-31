import { getJson } from "./api";
import type {
  ActivityItem,
  AgentDetail,
  Company,
  CompanyOverview,
  PendingApproval,
  Workforce,
  WorkforceDepartment,
} from "./types";

/** GET /api/industry-demo?pack=clinic — same pack-scoped payload as the legacy app. */
export interface IndustryDemoResponse {
  pack?: string;
  company?: Company;
  services?: Array<{ key?: string; title?: string; desc?: string; icon?: string }>;
  departments?: WorkforceDepartment[];
  agents?: AgentDetail[];
  kpis?: Record<string, number | string | null | undefined>;
  recent_activity?: ActivityItem[];
  connectors?: unknown[];
  templates?: Record<string, unknown>;
  pending?: PendingApproval[];
}

export interface ClinicData {
  demo: IndustryDemoResponse | null;
  workforce: Workforce | null;
  overview: CompanyOverview | null;
  errors: string[];
}

function reasonText(reason: unknown): string {
  if (reason instanceof Error) return reason.message;
  return String(reason);
}

/**
 * Live clinic pack reads. Every call is honest: a failed endpoint leaves its
 * slice null and the UI marks the affected panel instead of fabricating data.
 */
export async function loadClinicData(): Promise<ClinicData> {
  const [demo, workforce, overview] = await Promise.allSettled([
    getJson<IndustryDemoResponse>("/api/industry-demo?pack=clinic"),
    getJson<Workforce>("/api/company/workforce?limit=200&pack=clinic"),
    getJson<CompanyOverview>("/api/company/overview?days=30&pack=clinic"),
  ]);
  const errors: string[] = [];
  if (demo.status === "rejected") errors.push("industry-demo: " + reasonText(demo.reason));
  if (workforce.status === "rejected") errors.push("workforce: " + reasonText(workforce.reason));
  if (overview.status === "rejected") errors.push("overview: " + reasonText(overview.reason));
  return {
    demo: demo.status === "fulfilled" ? demo.value : null,
    workforce: workforce.status === "fulfilled" ? workforce.value : null,
    overview: overview.status === "fulfilled" ? overview.value : null,
    errors,
  };
}
