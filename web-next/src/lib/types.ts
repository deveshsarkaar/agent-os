/**
 * Response types for the Agent OS FastAPI backend (platform-foundation).
 * Field names mirror app/company/*, app/reports/summary.py, app/leads/*,
 * app/main.py (/api/bootstrap, /api/kpis). Metrics the backend does not
 * track are null, never zero.
 */

export interface Company {
  name?: string;
  brand_name?: string;
  tagline?: string;
  owner_name?: string;
  initials?: string;
  pack_key?: string;
  industry_label?: string;
  location?: string;
  logo_url?: string;
}

export interface OverviewDepartment {
  key: string;
  name: string;
  count: number;
  online: number;
  working: number;
}

export interface BusinessDayPoint {
  date: string;
  count: number;
}

export interface BusinessPulse {
  revenue_amount: number | null;
  revenue_currency: string;
  revenue_label: string;
  revenue_growth_pct: number | null;
  leads_total: number;
  leads_growth_pct: number | null;
  leads_by_day: BusinessDayPoint[];
}

export interface CampaignItem {
  name: string;
  status: string;
  channel: string;
  sent: number;
  replied: number | null;
}

export interface Campaigns {
  active_count: number;
  running_count: number;
  items: CampaignItem[];
}

export interface ActivityItem {
  kind: string;
  title: string;
  department: string;
  ago_minutes: number | null;
  created_at: string | null;
}

export interface CompanyOverview {
  company: Company;
  departments: OverviewDepartment[];
  business: BusinessPulse;
  campaigns: Campaigns;
  recent_activity: ActivityItem[];
}

export interface WorkforceDepartment {
  key: string;
  name: string;
  count: number;
  working: number;
  idle: number;
  online: number;
}

export interface Employee {
  id: string | number;
  name: string;
  role: string;
  department: string;
  status: string;
  current_task: string | null;
  gender?: string;
  voice?: string;
  last_active?: string | null;
}

export interface WorkforceSummary {
  total: number;
  working: number;
  idle: number;
  online: number;
}

export interface Workforce {
  company: Company;
  summary: WorkforceSummary;
  departments: WorkforceDepartment[];
  employees: Employee[];
  recent_activity?: ActivityItem[];
}

export interface DispatchResult {
  run_id: number;
  status: string;
  department: string;
  workflow_key: string;
}

export interface Kpis {
  leads_today: number;
  leads_foot: string;
  first_reply_seconds: number | null;
  visits_booked: number;
  cost_per_lead: number | null;
  approvals_waiting: number;
}

export interface LeadPayload {
  name?: string;
  phone?: string;
  email?: string;
  company?: string;
  message?: string;
  channel?: string;
  interest?: string;
  budget?: number | null;
}

export interface PendingApproval {
  thread_id: string;
  run_id: number;
  leads: LeadPayload;
  next?: string[];
}

export interface Bootstrap {
  company?: Company;
  departments?: OverviewDepartment[];
  agents?: Employee[];
  connectors?: unknown[];
  templates?: Record<string, unknown>;
  pending: PendingApproval[];
}

export interface Lead {
  id: number;
  tenant_id: number;
  name: string;
  phone: string;
  source: string;
  message: string;
  budget: number | null;
  created_at: string | null;
  status?: string | null;
}

export interface LeadsResponse {
  leads: Lead[];
}

export interface ReportDay {
  date: string;
  leads: number;
  runs: number;
  approvals: number;
  visits_booked: number;
  followups_completed: number;
}

/** Totals come from app.reports.metrics.window_metrics plus counted fields. */
export interface ReportTotals {
  leads: number | null;
  replies: number | null;
  visits: number | null;
  meetings: number | null;
  cost_per_lead: number | null;
  approvals_pending?: number | null;
  [metric: string]: number | null | undefined;
}

export interface ReportsSummary {
  tenant_id: number;
  window_days: number;
  days: ReportDay[];
  series: ReportDay[];
  totals: ReportTotals;
  previous: ReportTotals;
}

export interface ServiceCount {
  name: string;
  department_key: string;
  count: number;
}

export interface TopServices {
  tenant_id: number;
  window_days: number;
  services: ServiceCount[];
}

export interface ApprovalDecision {
  ok: boolean;
  decision: string;
}

/** Industry catalogue + onboarding preview (GET /api/industries, POST /api/onboarding/preview). */
export interface Industry {
  slug: string;
  name: string;
  summary?: string;
  /** Backend-provided pack key; null when the industry has no pack yet. Use this for ?pack= links. */
  pack_key?: string | null;
}

export interface OnboardingRole {
  slug?: string;
  title?: string;
  purpose?: string;
}

export interface OnboardingDepartment {
  slug?: string;
  name?: string;
  headcount_hint?: number | null;
  roles?: OnboardingRole[];
}

export interface OnboardingPreview {
  industry: string | { slug?: string; name?: string; summary?: string } | null;
  departments: OnboardingDepartment[];
  capabilities?: string[];
}

/** Payload built by the onboarding wizard (POST /api/tenants/me/onboarding/activate). */
export interface ActivationPayload {
  pack_key?: string;
  industry: string;
  custom_industry_name?: string;
  organization_name: string;
  brand_name: string;
  whatsapp_number: string | null;
  category: string;
  activities: string[];
  tools: string[];
  broker_count?: number;
  team_size?: number;
  defaults_used: {
    brand: boolean;
    category: boolean;
    activities: boolean;
    tools: boolean;
    team_size: boolean;
  };
}

export interface ActivationDepartment {
  key: string;
  name: string;
  agents: number;
  agent_names: string[];
}

export interface ActivationOnboarding {
  organization_name: string;
  brand_name?: string | null;
  category?: string | null;
  custom_industry_name?: string | null;
  activities: string[];
  tools: string[];
  team_size?: number | null;
  broker_count?: number | null;
  whatsapp_number_present: boolean;
}

/** Response of POST /api/tenants/me/onboarding/activate. */
export interface OnboardingActivation {
  ok: boolean;
  status: "activated" | "already_active";
  tenant: { tenant_id: number; slug: string; name: string; pack_key: string };
  tenant_id: number;
  slug: string;
  name: string;
  pack_key: string;
  pack?: { key: string; name: string; version: string };
  industry?: string | null;
  departments: ActivationDepartment[];
  departments_seeded: number;
  agents_added: number;
  agents_seeded: number;
  agents_total: number;
  onboarding: ActivationOnboarding;
}

/** Agent work screen: GET /api/agents, /api/company/workforce?limit=200, /api/reports/digest. */
export interface AgentStats {
  done_today?: number | null;
  failed_today?: number | null;
  [key: string]: number | null | undefined;
}

export interface AgentDetail {
  id: string | number;
  name: string;
  role?: string;
  department?: string;
  status?: string;
  current_task?: string | null;
  gender?: string;
  voice?: string;
  skills?: string[];
  tools?: string[];
  stats?: AgentStats;
  runs_today?: number | null;
  last_active?: string | null;
}

export interface ReportsDigest {
  tenant_id: number;
  date: string;
  leads_today: number;
  runs_today: number;
  approvals_created_today?: number;
  approvals_pending?: number;
  conversions_today?: number;
  conversions_note?: string;
  replies_today?: number | null;
  visits_booked_today?: number;
  visits_completed_today?: number;
  visits_no_show_today?: number;
  visits_cancelled_today?: number;
  followups_due?: number;
  followups_completed_today?: number;
  visit_completion_rate?: number | null;
  lead_to_visit_rate?: number | null;
  text?: string;
}


/** Auth payloads and responses (POST /api/auth/login, /api/auth/register, GET /api/me). */
export interface LoginPayload {
  email: string;
  password: string;
}

export interface RegisterPayload {
  email: string;
  password: string;
  name?: string;
  company: string;
  industry: string;
}

export interface LoginResponse {
  token: string;
}

export interface RegisterResponse {
  token: string;
  tenant_id: number;
}

export interface AuthMe {
  id: number;
  email: string;
  name: string;
  tenant_id: number;
}

/** Live backend event delivered by GET /api/events (SSE). */
export interface BackendEvent {
  id?: string;
  ts?: number;
  kind?: string;
  payload?: Record<string, unknown> | null;
}

/** GET /api/integrations catalog item and response. */
export interface IntegrationItem {
  key: string;
  name: string;
  department: string;
  kind: string;
  website?: string;
  implemented: boolean;
  connected: boolean;
  status: string;
}

export interface IntegrationsResponse {
  integrations: IntegrationItem[];
  departments?: Record<string, IntegrationItem[]>;
  count?: number;
}

/** GET /api/properties row (status: active | sold | archived). */
export interface Property {
  id: number;
  tenant_id?: number;
  title?: string;
  description?: string;
  property_type?: string;
  status?: string | null;
  price?: number | null;
  area?: string | null;
  locality?: string | null;
  city?: string | null;
  bhk?: string | number | null;
  area_sqft?: number | null;
  created_at?: string | null;
}

export interface PropertiesResponse {
  properties: Property[];
}

/** GET/POST /api/visits row. */
export interface Visit {
  id: number;
  lead_id: number;
  property_id: number;
  slot_at: string;
  status?: string | null;
  created_at?: string | null;
}

export interface VisitsResponse {
  visits: Visit[];
}

export interface CreateVisitPayload {
  lead_id: number;
  property_id: number;
  slot_at: string;
}


/** GET /api/followups row and list response. */
export interface FollowUpTask {
  id: number;
  tenant_id?: number;
  lead_id: number;
  visit_id: number | null;
  title: string;
  note: string;
  channel: string;
  status: string;
  due_at: string | null;
  completed_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface FollowupsResponse {
  followups: FollowUpTask[];
  total: number;
  limit: number;
  offset: number;
}

/** GET /api/reports/daily?day=YYYY-MM-DD. Untracked values are null, never zero. */
export interface ReportsDaily {
  day: string;
  leads: number | null;
  median_first_reply_seconds: number | null;
  visits_booked: number | null;
  approvals_waiting: number | null;
  cost_per_lead: number | null;
  whatsapp_text?: string;
}

/** GET /api/outreach/status — capability names only, never credential values. */
export interface OutreachChannelStatus {
  status?: string;
  provider?: string;
  credential_source?: string | null;
  reason?: string;
}

export interface OutreachStatus {
  tenant_id: number;
  configured_channel?: string | null;
  channels: Record<string, OutreachChannelStatus>;
}

/** GET /api/outreach/sends row. */
export interface OutreachSend {
  record_id: number;
  tenant_id?: number;
  channel?: string | null;
  recipient?: string | null;
  subject?: string;
  status?: string | null;
  attempts?: number;
  provider_id?: string | null;
  error_code?: string | null;
  error?: string | null;
  created_at?: string | null;
}

export interface OutreachSendsResponse {
  sends: OutreachSend[];
}
