"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { ActivityItem, AgentDetail, BackendEvent, Employee, ReportsDigest, Workforce } from "@/lib/types";
import { colorFor, initials } from "@/lib/format";

type PanelStatus = "idle" | "loading" | "ok" | "error";

function clean(value: unknown): string {
  return String(value == null ? "" : value).replace(/\s+/g, " ").trim();
}

function metric(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "number") return Number.isFinite(value) ? String(value) : "—";
  const s = clean(value);
  if (!s || s === "null" || s === "undefined" || s === "NaN") return "—";
  return s;
}

function taskMeta(value: unknown): { text: string; empty: boolean } {
  const t = clean(value);
  if (!t || /^waiting for work$/i.test(t) || /^no current task$/i.test(t) || /^no task$/i.test(t)) {
    return { text: "abhi koi task nahi", empty: true };
  }
  return { text: t, empty: false };
}

function statusMeta(value: unknown): { label: string; cls: string } {
  const s = clean(value).toLowerCase();
  if (!s) return { label: "—", cls: "neutral" };
  if (["working", "busy", "running"].includes(s)) return { label: "Kaam chal raha hai", cls: "work" };
  if (s === "idle" || s === "online" || s === "ready") return { label: "Online · ready", cls: "on" };
  if (s === "offline") return { label: "Offline", cls: "off" };
  return { label: clean(value), cls: "neutral" };
}

function deptName(value: unknown): string {
  const map: Record<string, string> = { leads: "Leads", calling: "Calling", followup: "Follow-up", crm: "CRM", outreach: "Outreach", content: "Content" };
  const key = clean(value).toLowerCase();
  return map[key] || clean(value) || "—";
}

function timeAgo(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  const date = new Date(typeof value === "number" ? (value < 1e12 ? value * 1000 : value) : String(value));
  if (Number.isNaN(date.getTime())) return "—";
  const mins = Math.max(0, Math.round((Date.now() - date.getTime()) / 60000));
  if (mins < 1) return "abhi";
  if (mins < 60) return mins + " min pehle";
  if (mins < 1440) return Math.round(mins / 60) + " ghante pehle";
  return Math.round(mins / 1440) + " din pehle";
}

function agoText(item: ActivityItem): string {
  if (!item) return "";
  if (typeof item.ago_minutes === "number" && Number.isFinite(item.ago_minutes)) {
    const m = Math.max(0, Math.round(item.ago_minutes));
    if (m < 1) return "abhi";
    if (m < 60) return m + " min pehle";
    if (m < 1440) return Math.round(m / 60) + " ghante pehle";
    return Math.round(m / 1440) + " din pehle";
  }
  return timeAgo(item.created_at);
}

function lastActiveText(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  const date = new Date(typeof value === "number" ? (value < 1e12 ? value * 1000 : value) : String(value));
  if (Number.isNaN(date.getTime())) return "—";
  try {
    return date.toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
  } catch {
    return date.toISOString().slice(0, 16).replace("T", " ");
  }
}

function idKey(value: unknown): string {
  return String(value == null ? "" : value).replace(/[^0-9a-zA-Z]/g, "").toLowerCase();
}

interface AgentRef { id: string | number; name?: string; department?: string }

function sameAgent(a: { id?: string | number } | null, ref: AgentRef | null): boolean {
  if (!a || !ref) return false;
  if (String(a.id) === String(ref.id)) return true;
  const ak = idKey(a.id);
  const rk = idKey(ref.id);
  if (ak && ak === rk) return true;
  if (ak && rk && ak.replace(/^ag/, "") === rk.replace(/^ag/, "")) return true;
  return false;
}

function findAgent<T extends { id?: string | number; name?: string; department?: string }>(list: T[] | null | undefined, ref: AgentRef): T | null {
  if (!Array.isArray(list) || !ref) return null;
  for (const item of list) if (sameAgent(item, ref)) return item;
  const rn = clean(ref.name).toLowerCase();
  const rd = clean(ref.department).toLowerCase();
  if (rn) {
    for (const item of list) {
      if (clean(item.name).toLowerCase() === rn && (!rd || clean(item.department).toLowerCase() === rd)) return item;
    }
  }
  return null;
}

function eventTitle(ev: BackendEvent | null | undefined): string {
  if (!ev) return "Event";
  const p = (ev.payload && typeof ev.payload === "object" ? ev.payload : {}) as Record<string, unknown>;
  const kind = clean(ev.kind) || "event";
  if (p.title) return kind + " · " + clean(p.title);
  if (p.step) return kind + " · " + clean(p.step);
  if (p.workflow) return kind + " · " + clean(p.workflow);
  if (p.agent) return kind + " · " + clean(p.agent);
  if (p.property_id) return kind + " · property #" + clean(p.property_id);
  if (p.visit_id) return kind + " · visit #" + clean(p.visit_id);
  if (p.run_id) return kind + " · run #" + clean(p.run_id);
  if (p.reason) return kind + " · " + clean(p.reason);
  return kind;
}

function eventMatchesAgent(ev: BackendEvent, agent: AgentRef): boolean {
  if (!ev || !agent) return false;
  const p = (ev.payload && typeof ev.payload === "object" ? ev.payload : {}) as Record<string, unknown>;
  if (p.agent_id) {
    const pid = idKey(p.agent_id);
    const aid = idKey(agent.id);
    if (String(p.agent_id) === String(agent.id) || pid === aid || pid.replace(/^ag/, "") === aid.replace(/^ag/, "")) return true;
  }
  if (p.agent && agent.name && clean(p.agent).toLowerCase() === clean(agent.name).toLowerCase()) return true;
  return false;
}

function eventTime(ev: BackendEvent): string {
  if (!ev) return "—";
  if (typeof ev.ts === "number") return timeAgo(ev.ts);
  return "abhi";
}

export default function AgentWorkPanel({ agent, onClose }: { agent: Employee | null; onClose?: () => void }) {
  const [detail, setDetail] = useState<AgentDetail | null>(null);
  const [activity, setActivity] = useState<ActivityItem[]>([]);
  const [digest, setDigest] = useState<ReportsDigest | null>(null);
  const [status, setStatus] = useState<PanelStatus>("idle");
  const [lastUpdated, setLastUpdated] = useState(0);
  const [events, setEvents] = useState<BackendEvent[]>([]);

  useEffect(() => {
    if (!agent) {
      setDetail(null);
      setActivity([]);
      setDigest(null);
      setEvents([]);
      setStatus("idle");
      setLastUpdated(0);
      return;
    }
    let cancelled = false;
    const ref = agent;
    setDetail({ ...ref });
    setActivity([]);
    setDigest(null);
    setEvents([]);
    setStatus("loading");
    setLastUpdated(0);

    async function refresh() {
      const [agentsRes, wfRes, digestRes] = await Promise.allSettled([
        api.agents(),
        api.workforce(200),
        api.reportsDigest(),
      ]);
      if (cancelled) return;
      if (agentsRes.status === "rejected" && wfRes.status === "rejected") {
        setStatus("error");
        return;
      }
      const agents = agentsRes.status === "fulfilled" ? agentsRes.value : null;
      const wf: Workforce | null = wfRes.status === "fulfilled" ? wfRes.value : null;
      const dig: ReportsDigest | null = digestRes.status === "fulfilled" ? digestRes.value : null;
      const live = agents ? findAgent(agents, ref) : null;
      const emp = wf ? findAgent(wf.employees, ref) : null;
      const merged: AgentDetail = { ...ref, ...(live || {}) };
      if (emp) {
        if (emp.status !== undefined) merged.status = emp.status;
        if (emp.current_task !== undefined && !live) merged.current_task = emp.current_task;
        if (emp.last_active !== undefined) merged.last_active = emp.last_active;
      }
      if (live || emp) setDetail(merged);
      else setDetail((prev) => prev || { ...ref });
      if (wf && Array.isArray(wf.recent_activity)) {
        const dept = clean((live || emp || ref).department).toLowerCase();
        setActivity(wf.recent_activity.filter((row) => clean(row.department).toLowerCase() === dept));
      }
      if (dig) setDigest(dig);
      setStatus("ok");
      setLastUpdated(Date.now());
    }

    void refresh();
    let source: EventSource | null = null;
    if (typeof window !== "undefined" && typeof EventSource !== "undefined") {
      try {
        source = new EventSource("/api/events");
        source.onmessage = (msg) => {
          if (cancelled || !msg.data) return;
          try {
            const ev = JSON.parse(msg.data) as BackendEvent;
            setEvents((prev) => [ev, ...prev].slice(0, 40));
            if (eventMatchesAgent(ev, ref)) void refresh();
          } catch {
            /* ignore malformed event frame */
          }
        };
      } catch {
        source = null;
      }
    }
    const timer = window.setInterval(() => {
      if (!document.hidden) void refresh();
    }, 10000);
    const onVisibility = () => {
      if (!document.hidden) void refresh();
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      if (source) source.close();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [agent]);

  useEffect(() => {
    if (!agent) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose?.();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [agent, onClose]);

  if (!agent) return null;

  const current = detail || { ...agent };
  const tm = taskMeta(current.current_task);
  const sm = statusMeta(current.status);
  const stats = current.stats && typeof current.stats === "object" ? current.stats : {};
  const runs = stats.runs_today !== undefined ? stats.runs_today : current.runs_today;
  const tools = Array.isArray(current.tools) ? current.tools.map(clean).filter(Boolean) : [];
  const skills = Array.isArray(current.skills) ? current.skills.map(clean).filter(Boolean) : [];
  const dept = deptName(current.department);
  const ownEvents = events.filter((ev) => eventMatchesAgent(ev, { id: current.id, name: current.name, department: current.department })).slice(0, 4);
  const eventFeed = ownEvents.length ? ownEvents : events.slice(0, 3);
  const liveLabel = status === "ok"
    ? "Live · " + (lastUpdated ? timeAgo(lastUpdated) : "abhi update hua")
    : status === "error"
      ? "Live update nahi mila"
      : "Sync ho raha hai…";

  return (
    <div className="aw-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose?.(); }}>
      <aside className="aw-drawer" role="dialog" aria-modal="true" aria-label={"Agent work screen: " + current.name}>
        <div className="aw-head">
          <span className="avatar" style={{ background: colorFor((current.department || "") + current.name) }}>{initials(current.name)}</span>
          <div className="aw-grow">
            <h2>{current.name}</h2>
            <p>{current.role || "—"} · {dept}</p>
          </div>
          <button type="button" className="btn ghost small" onClick={() => onClose?.()}>Close</button>
        </div>

        <div className="aw-work">
          <div className="aw-work-head">
            <span className="aw-title">Kaam ki live jankari</span>
            <span className={"aw-live " + (status === "ok" ? "" : status)}><i />{liveLabel}</span>
          </div>

          <div className="aw-task">
            <div className="aw-task-top">
              <span className={"aw-status " + sm.cls}>{sm.label}</span>
              <span className="aw-task-label">Current task</span>
            </div>
            <div className={"aw-task-value" + (tm.empty ? " empty" : "")}>{tm.text}</div>
          </div>

          <div className="aw-grid">
            <div className="aw-stat"><b>{metric(stats.done_today)}</b><span>Tasks done</span></div>
            <div className="aw-stat"><b>{metric(stats.failed_today)}</b><span>Tasks failed</span></div>
            <div className="aw-stat"><b>{metric(runs)}</b><span>Runs aaj</span></div>
          </div>

          <div className="aw-team">
            Team aaj: <b>{digest ? metric(digest.runs_today) : "—"}</b> runs · <b>{digest ? metric(digest.leads_today) : "—"}</b> naye leads <span>(company-wide)</span>
          </div>

          {skills.length ? (
            <div className="aw-sec">
              <h5>Skills</h5>
              <div className="aw-chips">{skills.map((skill) => <span className="aw-chip" key={skill}>{skill}</span>)}</div>
            </div>
          ) : null}

          <div className="aw-sec">
            <h5>Tools &amp; permissions <em>live agent row</em></h5>
            {tools.length
              ? <div className="aw-chips">{tools.map((tool) => <span className="aw-chip" key={tool}>{tool}</span>)}</div>
              : <div className="aw-empty"><b>—</b> Is teammate ko abhi koi tool/permission nahi mili.</div>}
          </div>

          <div className="aw-sec">
            <h5>Live activity</h5>
            <div className="aw-rows">
              <div className="aw-row"><span>Last activity</span><b>{lastActiveText(current.last_active)}</b></div>
            </div>
          </div>

          <div className="aw-sec">
            <h5>Live events <em>SSE /api/events</em></h5>
            {eventFeed.length ? (
              <ul className="aw-acts">
                {eventFeed.map((ev, idx) => (
                  <li key={(ev.id || "") + idx}><i /><div><b>{eventTitle(ev)}</b><span>{eventTime(ev)}{ownEvents.length ? " · is agent ka event" : " · company event"}</span></div></li>
                ))}
              </ul>
            ) : <div className="aw-empty"><b>—</b> Abhi koi live backend event nahi aaya.</div>}
          </div>

          <div className="aw-sec">
            <h5>Department activity <em>{dept} team se</em></h5>
            {activity.length ? (
              <ul className="aw-acts">
                {activity.slice(0, 3).map((row, idx) => (
                  <li key={(row.created_at || "") + idx}><i /><div><b>{row.title || row.kind || "Activity"}</b><span>{agoText(row)}</span></div></li>
                ))}
              </ul>
            ) : <div className="aw-empty"><b>—</b> Is department ki abhi koi activity record nahi hai.</div>}
          </div>
        </div>
      </aside>
    </div>
  );
}
