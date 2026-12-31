"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties, PointerEvent as ReactPointerEvent } from "react";
import { loadClinicData } from "@/lib/clinic";
import type { IndustryDemoResponse } from "@/lib/clinic";
import type { ActivityItem, AgentDetail, Company, CompanyOverview, Workforce } from "@/lib/types";

type TabId = "overview" | "architecture" | "studio";
type ViewId = "campus" | "drone" | "floorplan";

type ZoneColors = { top: string; front: string; side: string; back: string; edge: string };
type Zone = {
  id: string;
  num: string;
  name: string;
  short: string;
  x: number;
  z: number;
  w: number;
  d: number;
  h: number;
  depts: string[];
  desc: string;
  colors: ZoneColors;
};
type Point3 = { x: number; y: number; z: number };
type Projected = { x: number; y: number; depth: number };
type Face = { zone: Zone; pts: Projected[]; depth: number; fill: string; opacity: number; kind: string };
type DeptLite = { key?: string; id?: string; name?: string; count?: number; working?: number; online?: number; idle?: number };

const ZONES: Zone[] = [
  {
    id: "reception", num: "01", name: "Reception Atrium", short: "Reception",
    x: -350, z: 125, w: 230, d: 180, h: 82, depts: ["frontdesk"],
    desc: "Patient intake, appointment routing and the front-desk handoff.",
    colors: { top: "#38bdf8", front: "#0e7490", side: "#0c4a6e", back: "#083344", edge: "#7dd3fc" },
  },
  {
    id: "triage", num: "02", name: "Triage & ECG Bay", short: "Triage",
    x: -80, z: 125, w: 220, d: 180, h: 74, depts: [],
    desc: "Triage and ECG bay. No clinic pack agent or device feed is mapped yet.",
    colors: { top: "#fb923c", front: "#9a3412", side: "#7c2d12", back: "#431407", edge: "#fdba74" },
  },
  {
    id: "outpatient", num: "03", name: "Outpatient Suites", short: "Outpatient",
    x: 205, z: 130, w: 240, d: 180, h: 70, depts: ["appointments"],
    desc: "Outpatient consultation suites and appointment coordination.",
    colors: { top: "#a78bfa", front: "#5b21b6", side: "#4c1d95", back: "#2e1065", edge: "#c4b5fd" },
  },
  {
    id: "consult", num: "04", name: "Consult & AI Scribe", short: "Consult",
    x: -245, z: -120, w: 250, d: 190, h: 86, depts: [],
    desc: "Consult room and AI Clinical Scribe. Clinical note contracts are pending.",
    colors: { top: "#34d399", front: "#047857", side: "#065f46", back: "#022c22", edge: "#6ee7b7" },
  },
  {
    id: "lab", num: "05", name: "Lab & Post-Visit", short: "Lab",
    x: 120, z: -120, w: 300, d: 190, h: 80, depts: ["followup", "reviews"],
    desc: "Lab reports, post-visit follow-up and patient feedback.",
    colors: { top: "#f472b6", front: "#9d174d", side: "#831843", back: "#4c0519", edge: "#f9a8d4" },
  },
];

const ROUTE = ["reception", "triage", "consult", "lab"];
const VIEWS: Record<ViewId, { yaw: number; pitch: number }> = {
  campus: { yaw: -0.62, pitch: 0.96 },
  drone: { yaw: -0.35, pitch: 1.02 },
  floorplan: { yaw: 0, pitch: Math.PI / 2 },
};
const KPI_DEFS = [
  { key: "appointments_booked", label: "Appointments booked", suffix: "" },
  { key: "no_show_rate", label: "No-show rate", suffix: "" },
  { key: "first_reply_seconds", label: "First reply time", suffix: "s" },
];

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

function zoneById(id: string): Zone {
  return ZONES.find((zone) => zone.id === id) ?? ZONES[0];
}

function titleCase(value: string | undefined): string {
  return String(value ?? "").replace(/[_-]+/g, " ").replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function initials(name: string | undefined): string {
  const parts = String(name ?? "?").trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return "?";
  return (parts[0].charAt(0) + (parts[1] ? parts[1].charAt(0) : "")).toUpperCase();
}

function mergeAgents(demo: IndustryDemoResponse | null, workforce: Workforce | null): AgentDetail[] {
  const demoAgents = demo?.agents ?? [];
  const wfAgents = workforce?.employees ?? [];
  if (!wfAgents.length) return demoAgents;
  return wfAgents.map((employee): AgentDetail => {
    const extra = demoAgents.find((item) => item.name === employee.name);
    return {
      ...(extra ?? {}),
      ...employee,
      skills: extra?.skills ?? [],
      tools: extra?.tools ?? [],
    };
  });
}

function departmentsFor(
  demo: IndustryDemoResponse | null,
  workforce: Workforce | null,
  overview: CompanyOverview | null
): DeptLite[] {
  if (workforce?.departments?.length) return workforce.departments;
  if (demo?.departments?.length) return demo.departments;
  if (overview?.departments?.length) return overview.departments;
  return [];
}

function activitiesFor(
  demo: IndustryDemoResponse | null,
  workforce: Workforce | null,
  overview: CompanyOverview | null
): ActivityItem[] {
  if (overview?.recent_activity?.length) return overview.recent_activity;
  if (demo?.recent_activity?.length) return demo.recent_activity;
  if (workforce?.recent_activity?.length) return workforce.recent_activity;
  return [];
}

function companyFor(
  demo: IndustryDemoResponse | null,
  workforce: Workforce | null,
  overview: CompanyOverview | null
): Company {
  return demo?.company ?? workforce?.company ?? overview?.company ?? {};
}

function deptName(key: string | undefined, depts: DeptLite[]): string {
  if (!key) return "Clinic";
  const found = depts.find((dept) => dept.key === key || dept.id === key || dept.name === key);
  return found?.name || found?.key || titleCase(key);
}

function extractPatientName(items: ActivityItem[], demo: IndustryDemoResponse | null): string {
  for (const item of items) {
    const match = String(item.title || "").match(/^New lead:\s*(.+)$/i);
    if (match?.[1]) return match[1].trim();
  }
  for (const pending of demo?.pending ?? []) {
    const name = pending.leads?.name;
    if (name) return String(name);
  }
  return "";
}

function statusClass(status: string | undefined): string {
  const low = String(status ?? "").toLowerCase();
  if (/work|active|online|running/.test(low)) return "live";
  if (/idle|pause|wait|pending/.test(low)) return "gold";
  if (/fail|error/.test(low)) return "red";
  return "muted";
}

function project(point: Point3, yaw: number, pitch: number, zoom: number): Projected {
  const cosY = Math.cos(yaw), sinY = Math.sin(yaw);
  const x1 = point.x * cosY - point.z * sinY;
  const z1 = point.x * sinY + point.z * cosY;
  const cosP = Math.cos(pitch), sinP = Math.sin(pitch);
  const y2 = point.y * cosP - z1 * sinP;
  const z2 = point.y * sinP + z1 * cosP;
  const perspective = 1500 / (1900 - z2);
  const scale = perspective * zoom * 0.9;
  return { x: 500 + x1 * scale, y: 335 - y2 * scale, depth: z2 };
}

function pointsAttr(points: Projected[]): string {
  return points.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
}

function faceList(zone: Zone, yaw: number, pitch: number, zoom: number, flat: boolean): Face[] {
  const x1 = zone.x - zone.w / 2, x2 = zone.x + zone.w / 2;
  const z1 = zone.z - zone.d / 2, z2 = zone.z + zone.d / 2;
  const v: Point3[] = [
    { x: x1, y: 0, z: z1 }, { x: x2, y: 0, z: z1 }, { x: x2, y: 0, z: z2 }, { x: x1, y: 0, z: z2 },
    { x: x1, y: zone.h, z: z1 }, { x: x2, y: zone.h, z: z1 }, { x: x2, y: zone.h, z: z2 }, { x: x1, y: zone.h, z: z2 },
  ];
  const defs: Array<{ idx: number[]; fill: string; opacity: number; kind: string }> = [
    { idx: [4, 5, 6, 7], fill: zone.colors.top, opacity: 0.90, kind: "top" },
    { idx: [3, 2, 6, 7], fill: zone.colors.front, opacity: 0.72, kind: "front" },
    { idx: [0, 1, 5, 4], fill: zone.colors.back, opacity: 0.48, kind: "back" },
    { idx: [0, 3, 7, 4], fill: zone.colors.side, opacity: 0.66, kind: "left" },
    { idx: [1, 2, 6, 5], fill: zone.colors.side, opacity: 0.56, kind: "right" },
  ];
  const visible = flat ? defs.filter((def) => def.kind === "top") : defs;
  return visible.map((def) => {
    const pts = def.idx.map((index) => project(v[index], yaw, pitch, zoom));
    const depth = pts.reduce((sum, p) => sum + p.depth, 0) / pts.length;
    return { zone, pts, depth, fill: def.fill, opacity: def.opacity, kind: def.kind };
  });
}

function PendingCard({ title, detail }: { title: string; detail: string }) {
  return (
    <div className="cl-pending">
      <span className="cl-pending-badge">Backend pending</span>
      <h4>{title}</h4>
      <p>{detail}</p>
    </div>
  );
}

function AgentRow({ agent, depts }: { agent: AgentDetail; depts: DeptLite[] }) {
  const tags = [...(agent.skills ?? []).slice(0, 3), ...(agent.tools ?? []).slice(0, 3)];
  return (
    <div className="cl-agent-row">
      <div className="cl-agent-avatar">{initials(agent.name)}</div>
      <div className="cl-agent-main">
        <div className="cl-agent-name">
          <span>{agent.name || "Clinic agent"}</span>
          <span className={`cl-chip ${statusClass(agent.status)}`}>{agent.status || "unknown"}</span>
        </div>
        <div className="cl-agent-role">
          {agent.role || "Clinic agent"} · {deptName(agent.department, depts)}
        </div>
        <div className="cl-agent-task">
          {agent.current_task ? String(agent.current_task) : "Waiting for work — no active task reported."}
        </div>
        {tags.length > 0 && (
          <div className="cl-tag-row">
            {tags.map((tag, index) => (
              <span className="cl-tag" key={`${tag}-${index}`}>{tag}</span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function ActivityList({ items, depts, limit }: { items: ActivityItem[]; depts: DeptLite[]; limit: number }) {
  if (!items.length) {
    return (
      <div className="cl-empty">
        No clinic pack activity returned yet. The backend returns an empty feed for an unseeded pack; nothing is fabricated here.
      </div>
    );
  }
  return (
    <div className="cl-activity-list">
      {items.slice(0, limit).map((item, index) => {
        const meta: string[] = [];
        if (item.department) meta.push(deptName(item.department, depts));
        if (item.ago_minutes != null) meta.push(`${item.ago_minutes}m ago`);
        return (
          <div className="cl-activity-item" key={`${item.title}-${index}`}>
            <span className="cl-activity-dot" />
            <div>
              <div className="cl-activity-title">{item.title || "Clinic activity"}</div>
              <div className="cl-activity-meta">{meta.join(" · ")}</div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

function kpiDisplay(value: number | string | null | undefined, suffix: string): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") {
    const rounded = Math.round(value * 100) / 100;
    return `${rounded}${suffix}`;
  }
  return value;
}

export default function ClinicCampusView() {
  const [tab, setTab] = useState<TabId>("architecture");
  const [view, setView] = useState<ViewId>("campus");
  const [yaw, setYaw] = useState(VIEWS.campus.yaw);
  const [pitch, setPitch] = useState(VIEWS.campus.pitch);
  const [zoom, setZoom] = useState(1);
  const [selectedId, setSelectedId] = useState("reception");
  const [follow, setFollow] = useState(false);
  const [liveStep, setLiveStep] = useState(0);
  const [demo, setDemo] = useState<IndustryDemoResponse | null>(null);
  const [workforce, setWorkforce] = useState<Workforce | null>(null);
  const [overview, setOverview] = useState<CompanyOverview | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const canvasRef = useRef<HTMLDivElement | null>(null);
  const dragRef = useRef({ active: false, moved: false, x: 0, y: 0, yaw: 0, pitch: 0 });

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      const data = await loadClinicData();
      if (cancelled) return;
      setDemo(data.demo);
      setWorkforce(data.workforce);
      setOverview(data.overview);
      setErrors(data.errors);
      setLoading(false);
    };
    void load();
    const id = window.setInterval(() => {
      if (!document.hidden) void load();
    }, 15000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, []);

  useEffect(() => {
    if (!follow) return;
    let step = 0;
    setLiveStep(0);
    setSelectedId(ROUTE[0]);
    const id = window.setInterval(() => {
      step = (step + 1) % ROUTE.length;
      setLiveStep(step);
      setSelectedId(ROUTE[step]);
    }, 2800);
    return () => window.clearInterval(id);
  }, [follow]);

  useEffect(() => {
    if (view !== "drone") return;
    const id = window.setInterval(() => {
      if (dragRef.current.active) return;
      setYaw((value) => (value + 0.006) % (Math.PI * 2));
    }, 60);
    return () => window.clearInterval(id);
  }, [view]);

  useEffect(() => {
    const el = canvasRef.current;
    if (!el) return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      setZoom((value) => clamp(value - event.deltaY * 0.0012, 0.65, 1.45));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);

  const agents = useMemo(() => mergeAgents(demo, workforce), [demo, workforce]);
  const depts = useMemo(() => departmentsFor(demo, workforce, overview), [demo, workforce, overview]);
  const acts = useMemo(() => activitiesFor(demo, workforce, overview), [demo, workforce, overview]);
  const company = useMemo(() => companyFor(demo, workforce, overview), [demo, workforce, overview]);
  const kpis = demo?.kpis ?? {};
  const patientName = useMemo(() => extractPatientName(acts, demo), [acts, demo]);

  const selectedZone = zoneById(selectedId);
  const routeZone = zoneById(ROUTE[liveStep]);
  const patientHere = follow && routeZone.id === selectedZone.id;
  const zoneAgents = agents.filter((agent) => selectedZone.depts.includes(agent.department ?? ""));
  const followAgents = agents.filter((agent) => ["followup", "reviews"].includes(agent.department ?? ""));
  const zoneActs = acts.filter((item) => selectedZone.depts.includes(item.department ?? ""));

  const faces = useMemo(() => {
    const flat = Math.abs(Math.cos(pitch)) < 0.08;
    const list: Face[] = [];
    ZONES.forEach((zone) => {
      faceList(zone, yaw, pitch, zoom, flat).forEach((face) => list.push(face));
    });
    list.sort((a, b) => a.depth - b.depth);
    return list;
  }, [yaw, pitch, zoom]);

  const flat = Math.abs(Math.cos(pitch)) < 0.08;
  const slabPts = [
    { x: -545, y: -8, z: -270 }, { x: 430, y: -8, z: -270 },
    { x: 430, y: -8, z: 270 }, { x: -545, y: -8, z: 270 },
  ].map((p) => project(p, yaw, pitch, zoom));
  const routePts = ROUTE.map((id) => {
    const zone = zoneById(id);
    return project({ x: zone.x, y: 2, z: zone.z }, yaw, pitch, zoom);
  });
  const selBasePts = [
    { x: selectedZone.x - selectedZone.w / 2 - 10, y: 1, z: selectedZone.z - selectedZone.d / 2 - 10 },
    { x: selectedZone.x + selectedZone.w / 2 + 10, y: 1, z: selectedZone.z - selectedZone.d / 2 - 10 },
    { x: selectedZone.x + selectedZone.w / 2 + 10, y: 1, z: selectedZone.z + selectedZone.d / 2 + 10 },
    { x: selectedZone.x - selectedZone.w / 2 - 10, y: 1, z: selectedZone.z + selectedZone.d / 2 + 10 },
  ].map((p) => project(p, yaw, pitch, zoom));

  const selectZone = useCallback((id: string, keepFollow: boolean) => {
    if (!keepFollow) setFollow(false);
    setSelectedId(id);
  }, []);

  const changeView = (next: ViewId) => {
    setView(next);
    setYaw(VIEWS[next].yaw);
    setPitch(VIEWS[next].pitch);
    setZoom(1);
  };

  const handleFaceClick = (id: string) => {
    if (dragRef.current.moved) {
      dragRef.current.moved = false;
      return;
    }
    selectZone(id, false);
  };

  const onPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.button > 0) return;
    dragRef.current = {
      active: true,
      moved: false,
      x: event.clientX,
      y: event.clientY,
      yaw,
      pitch,
    };
    event.currentTarget.classList.add("is-dragging");
    try { event.currentTarget.setPointerCapture(event.pointerId); } catch { /* ignore */ }
  };

  const onPointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag.active) return;
    const dx = event.clientX - drag.x;
    const dy = event.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 5) drag.moved = true;
    setYaw(drag.yaw + dx * 0.008);
    setPitch(clamp(drag.pitch + dy * 0.005, 0.2, Math.PI / 2 - 0.02));
  };

  const endDrag = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (!dragRef.current.active) return;
    dragRef.current.active = false;
    event.currentTarget.classList.remove("is-dragging");
    try { event.currentTarget.releasePointerCapture(event.pointerId); } catch { /* ignore */ }
  };

  const sourceClass = loading
    ? "cl-pill"
    : (demo || workforce || overview)
      ? (errors.length ? "cl-pill is-degraded" : "cl-pill is-live")
      : "cl-pill is-degraded";
  const sourceLabel = loading
    ? "Loading clinic pack…"
    : (demo || workforce || overview)
      ? (errors.length ? "Clinic pack · partial data" : "Clinic pack live")
      : "Clinic pack unavailable";

  const panel = (
    <aside className="cl-panel" aria-live="polite">
      <div className="cl-panel-head">
        <div className="cl-panel-title">
          <span className="cl-chip" style={{ borderColor: `${selectedZone.colors.edge}66`, color: selectedZone.colors.edge }}>
            Zone {selectedZone.num}
          </span>
          <h2>{selectedZone.name}</h2>
        </div>
        <p className="cl-panel-sub">{selectedZone.desc}</p>
      </div>

      <div className="cl-pcard">
        <div className="cl-pcard-head">
          <h3>Patient in this zone</h3>
          <span className={`cl-chip ${patientHere ? "live" : "muted"}`}>{patientHere ? "Route preview" : "Idle"}</span>
        </div>
        {patientHere ? (
          <>
            <div className="cl-agent-row">
              <div className="cl-agent-avatar">{initials(patientName || "P")}</div>
              <div className="cl-agent-main">
                <div className="cl-agent-name">
                  <span>{patientName || "Clinic enquiry"}</span>
                  <span className="cl-chip live">Following</span>
                </div>
                <div className="cl-agent-role">Guided route · step {liveStep + 1} of {ROUTE.length}</div>
                <div className="cl-agent-task">{routeZone.name} → next stop in the preview.</div>
              </div>
            </div>
            <p className="cl-desc" style={{ marginTop: 9, marginBottom: 0 }}>
              The name comes from the latest clinic pack enquiry when present. Movement is a UI route preview because no live patient-location API exists.
            </p>
          </>
        ) : (
          <p className="cl-desc" style={{ marginBottom: 0 }}>
            {follow ? `The followed patient is currently in ${routeZone.name}.` : "Follow live patient is off. Turn it on to trace Reception → Triage → Consult → Lab."}
          </p>
        )}
      </div>

      <div className="cl-pcard">
        <div className="cl-pcard-head">
          <h3>Agents in this zone</h3>
          <span className="cl-chip muted">{zoneAgents.length} live</span>
        </div>
        {zoneAgents.length ? (
          <div className="cl-agent-list">
            {zoneAgents.map((agent) => <AgentRow agent={agent} depts={depts} key={String(agent.id ?? agent.name)} />)}
          </div>
        ) : (
          <PendingCard
            title="No clinic pack agent mapped here"
            detail="The clinic pack roster covers Reception, Appointment diary, Appointment follow-up, Clinic billing and Patient feedback. No clinical triage, consult-scribe or lab role exists in the pack yet."
          />
        )}
      </div>

      <PendingCard
        title="AI Clinical Scribe · consult notes"
        detail="No clinic API returns consult transcripts, scribe summaries or clinical notes. This panel stays visibly pending; nothing is generated or guessed."
      />
      <PendingCard
        title="Lab reports"
        detail="No lab order, result or report endpoint exists for the clinic pack. Lab report data stays Backend pending."
      />

      <div className="cl-pcard">
        <div className="cl-pcard-head">
          <h3>Follow-up & post-visit</h3>
          <span className={`cl-chip ${followAgents.length ? "live" : "muted"}`}>
            {followAgents.length} agent{followAgents.length === 1 ? "" : "s"}
          </span>
        </div>
        {followAgents.length ? (
          <div className="cl-agent-list">
            {followAgents.map((agent) => <AgentRow agent={agent} depts={depts} key={String(agent.id ?? agent.name)} />)}
          </div>
        ) : (
          <PendingCard title="Follow-up agent unavailable" detail="No follow-up or patient-feedback agent is present in the clinic pack workforce response." />
        )}
        <p className="cl-desc" style={{ marginTop: 9, marginBottom: 0 }}>
          Agent status and current task are live from workforce. Reminder delivery receipts and appointment follow-up history have no clinic read contract.
        </p>
      </div>

      <div className="cl-pcard">
        <div className="cl-pcard-head">
          <h3>{zoneActs.length ? "Activity in this zone" : "Latest clinic activity"}</h3>
          <span className="cl-chip muted">{zoneActs.length || acts.length}</span>
        </div>
        <ActivityList items={zoneActs.length ? zoneActs : acts} depts={depts} limit={6} />
      </div>

      {errors.length > 0 && (
        <div className="cl-pending">
          <span className="cl-pending-badge">Read issue</span>
          <h4>Some live reads failed</h4>
          <p>{errors.join(" · ")}</p>
        </div>
      )}
    </aside>
  );

  return (
    <div className="cl-page cl-page-embedded">
      <main className="cl-wrap cl-main">
        <section className="cl-hero">
          <div>
            <span className="cl-kicker">Clinic pack · Aarogya Clinic</span>
            <h1>Every room, agent and handoff in one live clinic view.</h1>
            <p>
              Click a room to inspect the clinic pack roster and activity. Live values come from the clinic pack APIs;
              clinical features without a read contract stay clearly marked <strong>Backend pending</strong>.
            </p>
          </div>
          <div className="cl-hero-side">
            <span className={sourceClass} title={errors.join(" · ")}>{sourceLabel}</span>
            <div className="cl-tabs" role="tablist" aria-label="Clinic campus tabs">
              {(["overview", "architecture", "studio"] as TabId[]).map((id) => (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  aria-selected={tab === id}
                  className={`cl-tab${tab === id ? " is-active" : ""}`}
                  onClick={() => setTab(id)}
                >
                  {id === "overview" ? "Overview" : id === "architecture" ? "3D Architecture" : "Agent Studio"}
                </button>
              ))}
            </div>
          </div>
        </section>

        {tab === "overview" && (
          <section className="cl-tabpane" role="tabpanel">
            <div className="cl-overview-grid">
              <div className="cl-card">
                <div className="cl-card-head">
                  <div>
                    <h2>Clinic snapshot</h2>
                    <p className="cl-section-note">
                      {[company.name || "Clinics Demo", company.industry_label || "Clinics", "pack=clinic"].join(" · ")}
                    </p>
                  </div>
                  <span className="cl-chip muted">Read only</span>
                </div>
                <div className="cl-stat-grid">
                  {KPI_DEFS.map((def) => {
                    const value = kpis[def.key];
                    const missing = value === null || value === undefined;
                    return (
                      <div className="cl-stat" key={def.key}>
                        <div className="cl-stat-label">{def.label}</div>
                        <div className="cl-stat-value">{kpiDisplay(value, def.suffix)}</div>
                        <div className="cl-stat-note">{missing ? "Not tracked by backend yet" : "Live from clinic pack KPIs"}</div>
                      </div>
                    );
                  })}
                </div>
              </div>

              <div className="cl-card">
                <div className="cl-card-head">
                  <div>
                    <h2>Departments</h2>
                    <p className="cl-section-note">Clinic pack departments and workforce counts.</p>
                  </div>
                </div>
                <div className="cl-dept-grid">
                  {depts.length ? depts.map((dept, index) => {
                    const parts: string[] = [];
                    if (dept.count != null) parts.push(`${dept.count} agents`);
                    if (dept.working != null) parts.push(`${dept.working} working`);
                    if (dept.online != null) parts.push(`${dept.online} online`);
                    return (
                      <div className="cl-dept" key={dept.key || dept.id || index}>
                        <div className="cl-dept-name">{dept.name || dept.key || "Department"}</div>
                        <div className="cl-dept-meta">{parts.length ? parts.join(" · ") : "Counts not returned"}</div>
                      </div>
                    );
                  }) : <div className="cl-empty">No clinic departments returned.</div>}
                </div>
              </div>
            </div>

            <div className="cl-two">
              <div className="cl-card">
                <div className="cl-card-head">
                  <div>
                    <h2>Recent clinic activity</h2>
                    <p className="cl-section-note">Latest pack-scoped events returned by the backend.</p>
                  </div>
                </div>
                <ActivityList items={acts} depts={depts} limit={8} />
              </div>
              <div className="cl-stack">
                <PendingCard
                  title="Clinical operations depth"
                  detail="No clinic API returns appointment slots, triage queue, consult notes, lab orders/reports or post-visit delivery status. The overview only shows pack roster, activity and tracked KPIs."
                />
                <PendingCard
                  title="Review-request KPI"
                  detail="review_requests_sent has only a formula contract in the clinic pack and is not displayed until the backend implements a recorded value."
                />
                <PendingCard
                  title="Reminder delivery receipts"
                  detail="Clinic pack appointment reminders and patient feedback requests have no read-only delivery history contract in this build."
                />
              </div>
            </div>
          </section>
        )}

        {tab === "architecture" && (
          <section className="cl-tabpane" role="tabpanel">
            <div className="cl-arch-grid">
              <div className="cl-stage-card">
                <div className="cl-stage-toolbar">
                  <div className="cl-viewswitch" role="group" aria-label="3D view mode">
                    {(["campus", "drone", "floorplan"] as ViewId[]).map((id) => (
                      <button
                        key={id}
                        type="button"
                        className={`cl-seg${view === id ? " is-active" : ""}`}
                        onClick={() => changeView(id)}
                      >
                        {id === "campus" ? "Campus" : id === "drone" ? "Drone tour" : "Floorplan"}
                      </button>
                    ))}
                  </div>
                  <div className="cl-zoom" role="group" aria-label="Zoom controls">
                    <button type="button" className="cl-icon-btn" aria-label="Zoom out" onClick={() => setZoom((z) => clamp(z - 0.12, 0.65, 1.45))}>−</button>
                    <span className="cl-zoom-label">{Math.round(zoom * 100)}%</span>
                    <button type="button" className="cl-icon-btn" aria-label="Zoom in" onClick={() => setZoom((z) => clamp(z + 0.12, 0.65, 1.45))}>+</button>
                  </div>
                </div>

                <div className="cl-stage">
                  <div
                    className="cl-canvas-wrap"
                    ref={canvasRef}
                    aria-label="Interactive 3D clinic campus. Drag to orbit, click a room to inspect."
                    onPointerDown={onPointerDown}
                    onPointerMove={onPointerMove}
                    onPointerUp={endDrag}
                    onPointerCancel={endDrag}
                  >
                    <svg viewBox="0 0 1000 680" role="img" aria-label="3D clinic campus with five clickable zones">
                      <polygon points={pointsAttr(slabPts)} fill="#061a2a" stroke="#18425f" strokeWidth={1.2} />
                      {!flat && (
                        <polyline points={pointsAttr(routePts)} fill="none" stroke="rgba(125,211,252,0.26)" strokeWidth={2} strokeDasharray="7 9" />
                      )}
                      <polygon
                        points={pointsAttr(selBasePts)}
                        fill={selectedZone.colors.top}
                        fillOpacity={0.08}
                        stroke={selectedZone.colors.edge}
                        strokeWidth={2}
                        strokeDasharray="8 6"
                      />
                      {faces.map((face, index) => {
                        const selected = face.zone.id === selectedId;
                        const style: CSSProperties = {
                          fill: face.fill,
                          fillOpacity: selected ? Math.min(1, face.opacity + 0.08) : face.opacity,
                          stroke: selected ? "#ffffff" : face.zone.colors.edge,
                          strokeWidth: selected ? 2.4 : 1.15,
                          strokeOpacity: selected ? 1 : 0.42,
                          filter: selected
                            ? `drop-shadow(0 0 10px ${face.zone.colors.edge}) drop-shadow(0 0 22px ${face.zone.colors.edge}80)`
                            : undefined,
                        };
                        return (
                          <polygon
                            key={`${face.zone.id}-${face.kind}-${index}`}
                            className={`cl-face${selected ? " is-selected" : ""}`}
                            points={pointsAttr(face.pts)}
                            style={style}
                            onClick={() => handleFaceClick(face.zone.id)}
                          />
                        );
                      })}
                    </svg>

                    <div className="cl-labels">
                      {ZONES.map((zone) => {
                        const pos = project({ x: zone.x, y: zone.h + 28, z: zone.z }, yaw, pitch, zoom);
                        const selected = zone.id === selectedId;
                        return (
                          <button
                            type="button"
                            key={zone.id}
                            className={`cl-label${selected ? " is-selected" : ""}`}
                            aria-pressed={selected}
                            title={zone.name}
                            onClick={() => selectZone(zone.id, false)}
                            style={{
                              left: `${(pos.x / 1000 * 100).toFixed(2)}%`,
                              top: `${(pos.y / 680 * 100).toFixed(2)}%`,
                              boxShadow: selected
                                ? `0 0 0 2px rgba(125,211,252,.24), 0 0 28px ${zone.colors.edge}`
                                : undefined,
                            }}
                          >
                            <span className="cl-label-num">{zone.num}</span>
                            <span className="cl-label-long">{zone.name}</span>
                            <span className="cl-label-short">{zone.short}</span>
                          </button>
                        );
                      })}
                    </div>

                    {follow && (() => {
                      const activeZone = zoneById(ROUTE[liveStep]);
                      const ppos = project({ x: activeZone.x, y: activeZone.h + 65, z: activeZone.z }, yaw, pitch, zoom);
                      return (
                        <div
                          className="cl-patient-dot"
                          aria-hidden="true"
                          style={{
                            left: `${(ppos.x / 1000 * 100).toFixed(2)}%`,
                            top: `${(ppos.y / 680 * 100).toFixed(2)}%`,
                          }}
                        >
                          {initials(patientName || "P")}
                        </div>
                      );
                    })()}
                  </div>
                  <div className="cl-stage-hint">Drag to orbit · scroll or +/− to zoom · click a room or label to inspect</div>
                </div>

                <div className="cl-routebar">
                  <label className="cl-switch">
                    <input type="checkbox" checked={follow} onChange={(event) => setFollow(event.target.checked)} />
                    <span className="cl-switch-track" aria-hidden="true"><span /></span>
                    <span>Follow live patient</span>
                  </label>
                  <div className="cl-route-status">
                    {follow ? (
                      <>
                        <strong>Following {patientName || "clinic enquiry"}</strong> ·{" "}
                        <span className="cl-route-step">Step {liveStep + 1} of {ROUTE.length} · {routeZone.name}</span>
                        <div className="cl-route-progress"><span style={{ width: `${((liveStep + 1) / ROUTE.length * 100).toFixed(0)}%` }} /></div>
                        <div style={{ marginTop: 4 }}>Guided route preview — no live patient-location API.</div>
                      </>
                    ) : (
                      <>
                        <strong>Route preview ready</strong> · Reception → Triage → Consult → Lab
                        <div className="cl-route-progress"><span style={{ width: "0%" }} /></div>
                      </>
                    )}
                  </div>
                </div>

                <div className="cl-zone-strip" role="group" aria-label="Clinic zones">
                  {ZONES.map((zone) => {
                    const active = zone.id === selectedId;
                    return (
                      <button
                        type="button"
                        key={zone.id}
                        className={`cl-zone-chip${active ? " is-active" : ""}`}
                        aria-pressed={active}
                        title={zone.name}
                        onClick={() => selectZone(zone.id, false)}
                      >
                        <span className="cl-zone-chip-top">
                          <span className="cl-zone-chip-dot" style={{ background: zone.colors.top, boxShadow: `0 0 8px ${zone.colors.top}` }} />
                          <span className="cl-zone-chip-num">{zone.num}</span>
                        </span>
                        <strong>{zone.short}</strong>
                      </button>
                    );
                  })}
                </div>
              </div>

              {panel}
            </div>
          </section>
        )}

        {tab === "studio" && (
          <section className="cl-tabpane" role="tabpanel">
            <div className="cl-card">
              <div className="cl-card-head">
                <div>
                  <h2>Clinic pack agents</h2>
                  <p className="cl-section-note">Live roster from the clinic pack workforce. No mock agents are added.</p>
                </div>
                <span className="cl-chip muted">{agents.length} agent{agents.length === 1 ? "" : "s"}</span>
              </div>
              <div className="cl-agent-grid">
                {agents.length ? agents.map((agent) => (
                  <div className="cl-agent-card" key={String(agent.id ?? agent.name)}>
                    <AgentRow agent={agent} depts={depts} />
                  </div>
                )) : <div className="cl-empty">No clinic pack agents returned yet.</div>}
              </div>
            </div>
            <div className="cl-studio-note">
              <PendingCard
                title="Agent Studio editing & workflow dispatch"
                detail="The clinic pack roster is live read-only. No clinic-scoped write contract exists here for editing prompts/voices, adding agents or dispatching a clinic workflow."
              />
            </div>
          </section>
        )}

        <footer className="cl-footer">
          <span>
            Clinic pack front-end · live reads only from <code>/api/industry-demo?pack=clinic</code>,{" "}
            <code>/api/company/workforce?pack=clinic</code> and <code>/api/company/overview?pack=clinic</code>.
          </span>
          <a href="/ghar-leads.html?pack=clinic">Open Clinic pack CRM →</a>
        </footer>
      </main>
    </div>
  );
}
