"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { errText, fmtDateTime, presalesApi } from "@/lib/presales";
import { inr } from "@/lib/format";
import type { FollowUpTask, Lead, Visit } from "@/lib/types";
import { ErrorPanel, PendingPanel } from "@/components/Skeleton";
import PresalesNav from "@/components/PresalesNav";

function visitTone(status: unknown): string {
  const s = String(status || "scheduled").toLowerCase();
  if (s === "completed") return "badge ok";
  if (s === "no_show" || s === "cancelled") return "badge warm";
  return "badge";
}

function followTone(status: unknown): string {
  const s = String(status || "pending").toLowerCase();
  if (s === "completed") return "badge ok";
  if (s === "cancelled") return "badge warm";
  return "badge";
}

function pretty(value: unknown): string {
  return String(value || "").replace(/_/g, " ");
}

export default function LeadDetailView({ leadId }: { leadId: number }) {
  const router = useRouter();
  const [leads, setLeads] = useState<Lead[] | null>(null);
  const [leadsError, setLeadsError] = useState("");
  const [visits, setVisits] = useState<Visit[] | null>(null);
  const [visitsError, setVisitsError] = useState("");
  const [followups, setFollowups] = useState<FollowUpTask[] | null>(null);
  const [followupsError, setFollowupsError] = useState("");

  const loadLeads = useCallback(async () => {
    try {
      const data = await api.leads(200);
      setLeads(Array.isArray(data.leads) ? data.leads : []);
      setLeadsError("");
    } catch (e) {
      setLeads([]);
      setLeadsError(errText(e));
    }
  }, []);

  useEffect(() => { void loadLeads(); }, [loadLeads]);

  useEffect(() => {
    if (!Number.isFinite(leadId) || leadId <= 0) return;
    let cancelled = false;
    setVisits(null);
    setFollowups(null);
    setVisitsError("");
    setFollowupsError("");
    (async () => {
      const [v, f] = await Promise.allSettled([
        presalesApi.visitsForLead(leadId, 50),
        presalesApi.followups({ lead_id: leadId, limit: 50 }),
      ]);
      if (cancelled) return;
      if (v.status === "fulfilled") {
        setVisits(Array.isArray(v.value.visits) ? v.value.visits : []);
      } else {
        setVisits([]);
        setVisitsError(errText(v.reason));
      }
      if (f.status === "fulfilled") {
        setFollowups(Array.isArray(f.value.followups) ? f.value.followups : []);
      } else {
        setFollowups([]);
        setFollowupsError(errText(f.reason));
      }
    })();
    return () => { cancelled = true; };
  }, [leadId]);

  const selected = leads ? leads.find((l) => String(l.id) === String(leadId)) || null : null;
  const validId = Number.isFinite(leadId) && leadId > 0;
  const loading = leads === null;

  return (
    <div className="page presales-page">
      <div className="page-head">
        <div>
          <span className="kicker">Presales · Lead detail</span>
          <h1>{selected ? selected.name : validId ? "Lead #" + leadId : "Lead detail"}</h1>
          <p>One enquiry from <code>GET /api/leads</code> with its live visits and follow-up tasks. Fields the backend does not expose are labelled Backend pending, never estimated from the message.</p>
        </div>
        <span className={leadsError ? "pill err" : "pill"}><i />{loading ? "Loading…" : leadsError ? "API unavailable" : selected ? "Live · lead #" + selected.id : "Lead not found"}</span>
      </div>

      <PresalesNav active="/leads" />

      {leadsError ? (
        <div className="card"><ErrorPanel title="Leads API did not answer:" message={leadsError} onRetry={() => void loadLeads()} /></div>
      ) : loading ? (
        <p className="state">Loading leads…</p>
      ) : leads && leads.length === 0 ? (
        <div className="card"><p className="empty">No leads yet. New enquiries will appear here as soon as they land.</p></div>
      ) : (
        <>
          <div className="card ps-picker-card">
            <label className="ps-picker" htmlFor="ps-lead-picker">
              <span>Choose a lead</span>
              <select
                id="ps-lead-picker"
                value={selected ? String(selected.id) : ""}
                onChange={(ev) => { if (ev.target.value) router.push("/leads/" + ev.target.value); }}
              >
                {!selected ? <option value="">{"Lead #" + leadId + " not in the latest " + leads!.length + " leads"}</option> : null}
                {leads!.map((l) => (
                  <option key={l.id} value={String(l.id)}>{l.name + " · " + l.source + " · #" + l.id}</option>
                ))}
              </select>
            </label>
            <Link href="/leads" className="btn small ghost">Back to leads</Link>
          </div>

          {!validId ? (
            <div className="card"><p className="state error">That lead id is not valid. Pick a lead above.</p></div>
          ) : !selected ? (
            <div className="card"><p className="state error">Lead #{leadId} is not in the latest {leads!.length} rows returned by /api/leads. Pick a lead above.</p></div>
          ) : (
            <>
              <div className="grid two">
                <section className="card">
                  <div className="card-head"><h2>Lead profile</h2><span className="badge ok">Live · /api/leads</span></div>
                  <dl className="kv">
                    <dt>Phone</dt><dd>{selected.phone || "—"}</dd>
                    <dt>Source</dt><dd><span className="badge warm">{selected.source}</span></dd>
                    <dt>Budget</dt><dd>{typeof selected.budget === "number" ? <b>{inr(selected.budget)}</b> : "Not shared"}</dd>
                    <dt>Status</dt><dd>{selected.status ? <span className="badge">{pretty(selected.status)}</span> : <span className="badge warm">Not returned by leads API</span>}</dd>
                    <dt>Received</dt><dd title={selected.created_at || undefined}>{fmtDateTime(selected.created_at)}</dd>
                    <dt>Message</dt><dd className="ps-msg">{selected.message || "—"}</dd>
                  </dl>
                </section>

                <section className="card">
                  <div className="card-head"><h2>Qualification signals</h2><span className="badge warm">Backend pending</span></div>
                  <p className="note">No read contract exposes these fields for one lead yet. Nothing is guessed from the message or shown as device-local data.</p>
                  <div className="ps-signals ps-signals-2">
                    <div className="ps-signal"><span>Lead score</span><b><span className="badge warm">Backend pending</span></b></div>
                    <div className="ps-signal"><span>Grade</span><b><span className="badge warm">Backend pending</span></b></div>
                    <div className="ps-signal"><span>Location</span><b><span className="badge warm">Backend pending</span></b></div>
                    <div className="ps-signal"><span>Intent</span><b><span className="badge warm">Backend pending</span></b></div>
                  </div>
                  <PendingPanel title="Next best action">
                    Next best action needs score, stage and intent, which are not available from any API yet. No recommended action is generated on this screen.
                  </PendingPanel>
                </section>
              </div>

              <div className="grid two">
                <section className="card">
                  <div className="card-head"><h2>Site visits for this lead</h2><span className="badge ok">Live · /api/visits</span></div>
                  {visitsError ? (
                    <p className="state error">Visits API did not answer: {visitsError}</p>
                  ) : visits === null ? (
                    <p className="state">Loading visits…</p>
                  ) : visits.length === 0 ? (
                    <p className="empty">No site visits booked for this lead yet.</p>
                  ) : (
                    <ul className="list">
                      {visits.map((v) => (
                        <li className="row" key={v.id}>
                          <div className="grow">
                            <b>Visit #{v.id} · Property #{v.property_id}</b>
                            <small>{fmtDateTime(v.slot_at)}</small>
                          </div>
                          <span className={visitTone(v.status)}>{pretty(v.status || "scheduled")}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>

                <section className="card">
                  <div className="card-head"><h2>Follow-up tasks for this lead</h2><span className="badge ok">Live · /api/followups</span></div>
                  {followupsError ? (
                    <p className="state error">Follow-ups API did not answer: {followupsError}</p>
                  ) : followups === null ? (
                    <p className="state">Loading follow-ups…</p>
                  ) : followups.length === 0 ? (
                    <p className="empty">No follow-up tasks stored for this lead yet.</p>
                  ) : (
                    <ul className="list">
                      {followups.map((t) => (
                        <li className="row" key={t.id}>
                          <div className="grow">
                            <b>{t.title}</b>
                            <small>Due {fmtDateTime(t.due_at)} · {t.channel}{t.visit_id ? " · Visit #" + t.visit_id : ""}</small>
                          </div>
                          <span className={followTone(t.status)}>{pretty(t.status)}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
}
