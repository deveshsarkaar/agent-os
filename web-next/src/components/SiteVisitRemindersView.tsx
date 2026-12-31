"use client";

import { useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { errText, fmtDateTime, presalesApi } from "@/lib/presales";
import { PendingPanel, SkeletonCards } from "@/components/Skeleton";
import type { FollowUpTask, Lead, Property, ReportsDigest, Visit } from "@/lib/types";
import PresalesNav from "@/components/PresalesNav";

type EventKind = "window" | "visit" | "task";

interface TimelineEvent {
  key: string;
  at: number;
  kind: EventKind;
  visit: Visit;
  task?: FollowUpTask;
}

function pretty(value: unknown): string {
  return String(value || "").replace(/_/g, " ");
}

function chipTone(status: unknown): string {
  const s = String(status || "").toLowerCase();
  if (s === "completed") return "badge ok";
  if (s === "cancelled" || s === "no_show") return "badge warm";
  return "badge";
}

const DAY_MS = 24 * 60 * 60 * 1000;

export default function SiteVisitRemindersView() {
  const [visits, setVisits] = useState<Visit[] | null>(null);
  const [followups, setFollowups] = useState<FollowUpTask[] | null>(null);
  const [leads, setLeads] = useState<Lead[]>([]);
  const [properties, setProperties] = useState<Property[]>([]);
  const [digest, setDigest] = useState<ReportsDigest | null>(null);
  const [errors, setErrors] = useState<{ visits: string; followups: string; digest: string }>({ visits: "", followups: "", digest: "" });
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const [v, f, l, p, d] = await Promise.allSettled([
        api.visits(200),
        presalesApi.followups({ limit: 200 }),
        api.leads(200),
        api.properties(200),
        api.reportsDigest(),
      ]);
      if (cancelled) return;
      const next = { visits: "", followups: "", digest: "" };
      if (v.status === "fulfilled") setVisits(Array.isArray(v.value.visits) ? v.value.visits : []); else { setVisits(null); next.visits = errText(v.reason); }
      if (f.status === "fulfilled") setFollowups(Array.isArray(f.value.followups) ? f.value.followups : []); else { setFollowups(null); next.followups = errText(f.reason); }
      setLeads(l.status === "fulfilled" && Array.isArray(l.value.leads) ? l.value.leads : []);
      setProperties(p.status === "fulfilled" && Array.isArray(p.value.properties) ? p.value.properties : []);
      if (d.status === "fulfilled") setDigest(d.value); else { setDigest(null); next.digest = errText(d.reason); }
      setErrors(next);
      setLoading(false);
    })();
    return () => { cancelled = true; };
  }, []);

  const leadName = (id: number) => {
    const lead = leads.find((l) => String(l.id) === String(id));
    return lead ? lead.name : "Lead #" + id;
  };
  const propertyTitle = (id: number) => {
    const prop = properties.find((p) => String(p.id) === String(id));
    return prop && prop.title ? prop.title : "Property #" + id;
  };

  const scheduled = useMemo(
    () => (visits || []).filter((v) => String(v.status || "scheduled") === "scheduled"),
    [visits]
  );

  const counts = useMemo(() => {
    const out: Record<string, number> = { scheduled: 0, completed: 0, no_show: 0, cancelled: 0 };
    for (const v of visits || []) {
      const key = String(v.status || "scheduled");
      out[key] = (out[key] || 0) + 1;
    }
    return out;
  }, [visits]);

  const events = useMemo<TimelineEvent[]>(() => {
    if (!visits) return [];
    const cutoff = Date.now() - DAY_MS;
    const active = visits.filter((v) => String(v.status || "scheduled") === "scheduled" && new Date(v.slot_at).getTime() >= cutoff);
    const byId = new Map<string, Visit>();
    const out: TimelineEvent[] = [];
    for (const v of active) {
      byId.set(String(v.id), v);
      const slot = new Date(v.slot_at).getTime();
      if (Number.isNaN(slot)) continue;
      out.push({ key: "window-" + v.id, at: slot - DAY_MS, kind: "window", visit: v });
      out.push({ key: "visit-" + v.id, at: slot, kind: "visit", visit: v });
    }
    for (const t of followups || []) {
      if (t.visit_id === null || t.visit_id === undefined) continue;
      const visit = byId.get(String(t.visit_id));
      if (!visit) continue;
      const at = new Date(t.due_at || "").getTime();
      if (Number.isNaN(at)) continue;
      out.push({ key: "task-" + t.id, at, kind: "task", visit, task: t });
    }
    out.sort((a, b) => a.at - b.at || a.key.localeCompare(b.key));
    return out;
  }, [visits, followups]);

  const taskCountByVisit = useMemo(() => {
    const map: Record<string, number> = {};
    for (const t of followups || []) {
      if (t.visit_id === null || t.visit_id === undefined) continue;
      map[String(t.visit_id)] = (map[String(t.visit_id)] || 0) + 1;
    }
    return map;
  }, [followups]);

  return (
    <div className="page presales-page">
      <div className="page-head">
        <div>
          <span className="kicker">Presales · Campaigns</span>
          <h1>Site visit reminders</h1>
          <p>Reminder timeline from live visit slots and stored follow-up tasks. The 24-hour reminder window is computed as slot minus 24 hours; it is not a delivery receipt.</p>
        </div>
        <span className={errors.visits ? "pill err" : "pill"}><i />{loading ? "Loading…" : errors.visits ? "Visits API unavailable" : "Live · " + (visits ? visits.length : 0) + " visits"}</span>
      </div>

      <PresalesNav active="/campaigns/site-visit-reminders" />

      <PendingPanel title="Reminder delivery log and template status">
        No endpoint exposes whether the 24-hour WhatsApp reminder was actually sent, delivered, read or failed. This timeline only combines live visit rows with real follow-up task rows; computed windows are labelled as such.
      </PendingPanel>

      {loading ? <SkeletonCards count={5} label="Loading visits and follow-ups…" /> : (
        <div className="stats">
          <div className="stat"><span className="label">Scheduled visits</span><b>{visits ? counts.scheduled || 0 : "—"}</b><small>{visits ? "latest 200 from /api/visits" : "visits API did not answer"}</small></div>
          <div className="stat"><span className="label">Completed</span><b>{visits ? counts.completed || 0 : "—"}</b><small>{visits ? "status = completed" : "visits API did not answer"}</small></div>
          <div className="stat"><span className="label">No-show</span><b>{visits ? counts.no_show || 0 : "—"}</b><small>{visits ? "status = no_show" : "visits API did not answer"}</small></div>
          <div className="stat"><span className="label">Cancelled</span><b>{visits ? counts.cancelled || 0 : "—"}</b><small>{visits ? "status = cancelled" : "visits API did not answer"}</small></div>
          <div className="stat"><span className="label">Follow-up tasks due now</span><b>{digest ? digest.followups_due ?? "—" : "—"}</b><small>{digest ? "from /api/reports/digest" : "digest API did not answer"}</small></div>
        </div>
      )}

      <section className="card">
        <div className="card-head"><h2>Reminder timeline</h2><span className="badge ok">Live visits + follow-up tasks</span></div>
        <p className="note">Upcoming scheduled visits and any scheduled slot from the last 24 hours. Each scheduled visit adds a computed reminder-window marker; tasks linked through <code>visit_id</code> appear at their real due time.</p>
        {errors.visits ? (
          <p className="state error">Visits API did not answer: {errors.visits}</p>
        ) : visits === null ? (
          <p className="state">Loading visits…</p>
        ) : events.length === 0 ? (
          <p className="empty">No scheduled visits in the active reminder timeline. Scheduled visits will appear here as soon as /api/visits returns them.</p>
        ) : (
          <ol className="ps-timeline">
            {events.map((ev) => {
              const v = ev.visit;
              const when = fmtDateTime(new Date(ev.at).toISOString());
              if (ev.kind === "window") {
                return (
                  <li className="ps-ev" key={ev.key}>
                    <span className="ps-dot window" aria-hidden="true" />
                    <div className="ps-ev-card">
                      <div className="ps-ev-top"><span className="ps-ev-time">{when}</span><span className="badge">Reminder window</span></div>
                      <b>Reminder window opens — {leadName(v.lead_id)}</b>
                      <p>24 hours before the site visit. Computed from the live slot, not a send record.</p>
                    </div>
                  </li>
                );
              }
              if (ev.kind === "visit") {
                const linked = taskCountByVisit[String(v.id)] || 0;
                return (
                  <li className="ps-ev" key={ev.key}>
                    <span className="ps-dot visit" aria-hidden="true" />
                    <div className="ps-ev-card">
                      <div className="ps-ev-top"><span className="ps-ev-time">{when}</span><span className={chipTone(v.status || "scheduled")}>{pretty(v.status || "scheduled")}</span></div>
                      <b>Site visit — {leadName(v.lead_id)}</b>
                      <p>{propertyTitle(v.property_id)} · Visit #{v.id} · {linked === 0 ? "No linked follow-up task" : linked + " linked follow-up task" + (linked === 1 ? "" : "s")}</p>
                    </div>
                  </li>
                );
              }
              const t = ev.task as FollowUpTask;
              return (
                <li className="ps-ev" key={ev.key}>
                  <span className="ps-dot task" aria-hidden="true" />
                  <div className="ps-ev-card">
                    <div className="ps-ev-top"><span className="ps-ev-time">{when}</span><span className={chipTone(t.status)}>{pretty(t.status)}</span></div>
                    <b>Reminder task — {t.title}</b>
                    <p>{leadName(v.lead_id)} · Channel {t.channel} · Visit #{v.id}{t.note ? " · " + t.note : ""}</p>
                  </div>
                </li>
              );
            })}
          </ol>
        )}
        {errors.followups ? <p className="state error">Follow-ups API did not answer: {errors.followups}. Linked reminder tasks are missing from this timeline.</p> : null}
      </section>
    </div>
  );
}
