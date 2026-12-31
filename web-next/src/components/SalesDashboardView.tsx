"use client";

import { useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { errText, fmtDateTime, countOf } from "@/lib/presales";
import { compact } from "@/lib/format";
import { PendingPanel, SkeletonCards } from "@/components/Skeleton";
import type { Lead, ReportsDigest, ReportsSummary, Visit, Workforce } from "@/lib/types";
import PresalesNav from "@/components/PresalesNav";

const WINDOWS: Array<7 | 30> = [7, 30];

function pretty(value: unknown): string {
  return String(value || "").replace(/_/g, " ");
}

function statusTone(status: unknown): string {
  const s = String(status || "").toLowerCase();
  if (s === "completed") return "badge ok";
  if (s === "no_show" || s === "cancelled" || s === "offline") return "badge warm";
  if (s === "working" || s === "busy" || s === "running") return "badge ok";
  return "badge";
}

function percent(value: unknown): string {
  const n = countOf(value);
  return n === null ? "—" : Math.round(n * 100) + "%";
}

export default function SalesDashboardView() {
  const [days, setDays] = useState<7 | 30>(30);
  const [summary, setSummary] = useState<ReportsSummary | null>(null);
  const [digest, setDigest] = useState<ReportsDigest | null>(null);
  const [visits, setVisits] = useState<Visit[] | null>(null);
  const [workforce, setWorkforce] = useState<Workforce | null>(null);
  const [leads, setLeads] = useState<Lead[]>([]);
  const [errors, setErrors] = useState<{ summary: string; digest: string; visits: string; workforce: string }>({ summary: "", digest: "", visits: "", workforce: "" });
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    (async () => {
      const [s, d, v, w, l] = await Promise.allSettled([
        api.reportsSummary(days),
        api.reportsDigest(),
        api.visits(200),
        api.workforce(200),
        api.leads(200),
      ]);
      if (cancelled) return;
      const next = { summary: "", digest: "", visits: "", workforce: "" };
      if (s.status === "fulfilled") setSummary(s.value); else { setSummary(null); next.summary = errText(s.reason); }
      if (d.status === "fulfilled") setDigest(d.value); else { setDigest(null); next.digest = errText(d.reason); }
      if (v.status === "fulfilled") setVisits(Array.isArray(v.value.visits) ? v.value.visits : []); else { setVisits(null); next.visits = errText(v.reason); }
      if (w.status === "fulfilled") setWorkforce(w.value); else { setWorkforce(null); next.workforce = errText(w.reason); }
      setLeads(l.status === "fulfilled" && Array.isArray(l.value.leads) ? l.value.leads : []);
      setErrors(next);
      setLoading(false);
    })();
    return () => { cancelled = true; };
  }, [days]);

  const totals = summary?.totals ?? null;
  const leadName = (id: number) => {
    const lead = leads.find((l) => String(l.id) === String(id));
    return lead ? lead.name : "Lead #" + id;
  };

  const visitCounts = useMemo(() => {
    const out: Record<string, number> = { scheduled: 0, completed: 0, no_show: 0, cancelled: 0 };
    for (const v of visits || []) {
      const key = String(v.status || "scheduled");
      out[key] = (out[key] || 0) + 1;
    }
    return out;
  }, [visits]);

  const upcoming = useMemo(
    () => (visits || [])
      .filter((v) => String(v.status || "scheduled") === "scheduled")
      .sort((a, b) => new Date(a.slot_at).getTime() - new Date(b.slot_at).getTime())
      .slice(0, 8),
    [visits]
  );

  const employees = workforce?.employees ?? [];
  const perfError = errors.workforce;
  const anyError = Boolean(errors.summary || errors.digest || errors.visits || errors.workforce);

  return (
    <div className="page presales-page">
      <div className="page-head">
        <div>
          <span className="kicker">Presales · Sales</span>
          <h1>Sales dashboard</h1>
          <p>Site visits, pipeline stages and agent performance in one view. Visits, summary metrics and live team presence come from APIs; stage counts and per-agent scorecards are labelled Backend pending.</p>
        </div>
        <div className="seg" role="group" aria-label="Report window">
          {WINDOWS.map((w) => (
            <button key={w} type="button" className={days === w ? "on" : undefined} onClick={() => setDays(w)}>Last {w} days</button>
          ))}
        </div>
      </div>

      <PresalesNav active="/sales-dashboard" />

      {loading && !summary ? <SkeletonCards count={6} label="Loading sales dashboard…" /> : (
        <div className="stats">
          <div className="stat"><span className="label">Leads</span><b>{summary ? compact(totals?.leads) : "—"}</b><small>{summary ? "new leads · last " + days + " days" : "summary API did not answer"}</small></div>
          <div className="stat"><span className="label">Site visits booked</span><b>{summary ? compact(totals?.visits_booked) : "—"}</b><small>{summary ? "visits created in window" : "summary API did not answer"}</small></div>
          <div className="stat"><span className="label">Visits completed</span><b>{summary ? compact(totals?.visits_completed) : "—"}</b><small>{summary ? "counted by visit slot day" : "summary API did not answer"}</small></div>
          <div className="stat"><span className="label">No-show</span><b>{summary ? compact(totals?.visits_no_show) : "—"}</b><small>{summary ? "counted by visit slot day" : "summary API did not answer"}</small></div>
          <div className="stat"><span className="label">Follow-ups due now</span><b>{summary ? compact(totals?.followups_due) : "—"}</b><small>{summary ? "current snapshot" : "summary API did not answer"}</small></div>
          <div className="stat"><span className="label">Visit completion rate</span><b>{summary ? percent(totals?.visit_completion_rate) : "—"}</b><small>{summary ? "completed ÷ (completed + no-show)" : "summary API did not answer"}</small></div>
        </div>
      )}

      <section className="card">
        <div className="card-head"><h2>Pipeline stages</h2><span className="badge warm">Backend pending</span></div>
        <PendingPanel title="Lead pipeline stage counts">
          No endpoint returns how many leads sit in each stage, and the lead list does not include the status field. Stage counts for new, contacted, qualified, visit booked, negotiation, won and lost stay hidden rather than guessed.
        </PendingPanel>
      </section>

      <div className="grid two">
        <section className="card">
          <div className="card-head"><h2>Site visits</h2><span className="badge ok">Live · /api/visits</span></div>
          {errors.visits ? (
            <p className="state error">Visits API did not answer: {errors.visits}</p>
          ) : visits === null ? (
            <p className="state">Loading visits…</p>
          ) : (
            <>
              <div className="ps-signals ps-signals-2">
                <div className="ps-signal"><span>Scheduled</span><b>{visitCounts.scheduled || 0}</b><small>visit rows</small></div>
                <div className="ps-signal"><span>Completed</span><b>{visitCounts.completed || 0}</b><small>visit rows</small></div>
                <div className="ps-signal"><span>No-show</span><b>{visitCounts.no_show || 0}</b><small>visit rows</small></div>
                <div className="ps-signal"><span>Cancelled</span><b>{visitCounts.cancelled || 0}</b><small>visit rows</small></div>
              </div>
              {digest ? (
                <p className="note ps-today-line">Today: {digest.visits_booked_today ?? "—"} booked · {digest.visits_completed_today ?? "—"} completed · {digest.visits_no_show_today ?? "—"} no-show · {digest.followups_due ?? "—"} follow-ups due</p>
              ) : null}
              <h3 className="ps-subhead">Next scheduled visits</h3>
              {upcoming.length === 0 ? (
                <p className="empty">No scheduled visits in the latest visits response.</p>
              ) : (
                <ul className="list">
                  {upcoming.map((v) => (
                    <li className="row" key={v.id}>
                      <div className="grow"><b>{leadName(v.lead_id)} · Property #{v.property_id}</b><small>{fmtDateTime(v.slot_at)}</small></div>
                      <span className={statusTone(v.status || "scheduled")}>{pretty(v.status || "scheduled")}</span>
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </section>

        <section className="card">
          <div className="card-head"><h2>Agent performance</h2><span className="badge warm">Performance pending</span></div>
          <PendingPanel title="Per-agent performance scorecard">
            Calls made, leads handled, visits converted and average response time per agent are not exposed by any API. Workforce data gives live presence only, shown below as status, current task and last active.
          </PendingPanel>
          {errors.workforce ? (
            <p className="state error">Workforce API did not answer: {errors.workforce}</p>
          ) : workforce === null ? (
            <p className="state">Loading team presence…</p>
          ) : (
            <>
              <div className="ps-signals ps-signals-2 ps-team-signals">
                <div className="ps-signal"><span>Team members</span><b>{workforce.summary.total}</b><small>roster rows</small></div>
                <div className="ps-signal"><span>Working</span><b>{workforce.summary.working}</b><small>live status</small></div>
                <div className="ps-signal"><span>Ready / idle</span><b>{workforce.summary.idle}</b><small>live status</small></div>
                <div className="ps-signal"><span>Online</span><b>{workforce.summary.online}</b><small>live status</small></div>
              </div>
              {employees.length === 0 ? (
                <p className="empty">No agents are on this workspace roster yet.</p>
              ) : (
                <div className="table-wrap ps-team-table">
                  <table className="leads">
                    <thead><tr><th>Agent</th><th>Department</th><th>Live status</th><th>Current task</th><th>Last active</th></tr></thead>
                    <tbody>
                      {employees.map((e) => (
                        <tr key={String(e.id)}>
                          <td><b>{e.name}</b><small className="ps-sub">{e.role}</small></td>
                          <td>{pretty(e.department)}</td>
                          <td><span className={statusTone(e.status)}>{pretty(e.status)}</span></td>
                          <td className="ps-task-cell">{e.current_task || "—"}</td>
                          <td>{fmtDateTime(e.last_active)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </section>
      </div>

      {anyError ? (
        <div className="card">
          <p className="state error">{[
            errors.summary ? "Summary: " + errors.summary : "",
            errors.digest ? "Digest: " + errors.digest : "",
            errors.visits ? "Visits: " + errors.visits : "",
            perfError ? "Workforce: " + perfError : "",
          ].filter(Boolean).join(" · ")}</p>
        </div>
      ) : null}
    </div>
  );
}
