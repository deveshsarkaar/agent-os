"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { errText, fmtDateTime, presalesApi, countOf } from "@/lib/presales";
import { compact } from "@/lib/format";
import { PendingPanel, SkeletonCards } from "@/components/Skeleton";
import type { FollowUpTask, ReportsSummary } from "@/lib/types";
import PresalesNav from "@/components/PresalesNav";

function tone(status: unknown): string {
  const s = String(status || "").toLowerCase();
  if (s === "completed") return "badge ok";
  if (s === "cancelled") return "badge warm";
  return "badge";
}

export default function LeadRecyclingView() {
  const [summary, setSummary] = useState<ReportsSummary | null>(null);
  const [queue, setQueue] = useState<FollowUpTask[] | null>(null);
  const [summaryError, setSummaryError] = useState("");
  const [queueError, setQueueError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const [s, q] = await Promise.allSettled([
        api.reportsSummary(30),
        presalesApi.followups({ view: "due", limit: 100 }),
      ]);
      if (cancelled) return;
      if (s.status === "fulfilled") setSummary(s.value); else { setSummary(null); setSummaryError(errText(s.reason)); }
      if (q.status === "fulfilled") setQueue(Array.isArray(q.value.followups) ? q.value.followups : []); else { setQueue(null); setQueueError(errText(q.reason)); }
      setLoading(false);
    })();
    return () => { cancelled = true; };
  }, []);

  const totals = summary?.totals ?? null;
  const leads = countOf(totals?.leads);
  const replies = countOf(totals?.replies);
  const due = countOf(totals?.followups_due);
  const completed = countOf(totals?.followups_completed);

  return (
    <div className="page presales-page">
      <div className="page-head">
        <div>
          <span className="kicker">Presales · Campaigns</span>
          <h1>Lead recycling</h1>
          <p>Lost aur no-response leads ko nayi launch ke liye wapas laana. Live lead-pool snapshot aur due follow-up queue neeche hai; recycling segment ka backend contract abhi nahi hai.</p>
        </div>
        <span className={summaryError && queueError ? "pill err" : "pill"}><i />{loading ? "Loading…" : summaryError && queueError ? "APIs unavailable" : "Live APIs + pending gap"}</span>
      </div>

      <PresalesNav active="/campaigns/lead-recycling" />

      <PendingPanel title="Lost and no-response recycling segment">
        No API returns leads whose status is lost, their last outcome or whether they are eligible for re-engagement. The lead list does not include a status field, so no recycling audience or win-back sequence is shown here. Nothing is mocked or stored on the device.
      </PendingPanel>

      {loading ? <SkeletonCards count={4} label="Loading lead pool…" /> : (
        <div className="stats">
          <div className="stat">
            <span className="label">Leads · last 30 days</span>
            <b>{summary ? compact(leads) : "—"}</b>
            <small>{summary ? "new leads counted by /api/reports/summary" : "summary API did not answer: " + summaryError}</small>
          </div>
          <div className="stat">
            <span className="label">Replies recorded · 30d</span>
            <b>{summary && replies !== null ? compact(replies) : "—"}</b>
            <small>{summary ? (replies === null ? "reply tracking not enabled yet" : "latest reply per lead in window") : "summary API did not answer"}</small>
          </div>
          <div className="stat">
            <span className="label">Follow-ups due now</span>
            <b>{summary ? compact(due) : "—"}</b>
            <small>{summary ? "open tasks due at or before now" : "summary API did not answer"}</small>
          </div>
          <div className="stat">
            <span className="label">Follow-ups completed · 30d</span>
            <b>{summary ? compact(completed) : "—"}</b>
            <small>{summary ? "tasks marked completed in window" : "summary API did not answer"}</small>
          </div>
        </div>
      )}

      <section className="card">
        <div className="card-head"><h2>Current follow-up queue · due now</h2><span className="badge ok">Live · /api/followups?view=due</span></div>
        <p className="note">These are real stored follow-up tasks that are open and due. They are a work queue, not a lost/no-response segment.</p>
        {queueError ? (
          <p className="state error">Follow-ups API did not answer: {queueError}</p>
        ) : queue === null ? (
          <p className="state">Loading follow-up queue…</p>
        ) : queue.length === 0 ? (
          <p className="empty">No follow-up tasks are due right now.</p>
        ) : (
          <div className="table-wrap">
            <table className="leads">
              <thead><tr><th>Task</th><th>Lead</th><th>Due</th><th>Channel</th><th>Status</th></tr></thead>
              <tbody>
                {queue.map((t) => (
                  <tr key={t.id}>
                    <td><b>{t.title}</b>{t.note ? <small className="ps-sub">{t.note}</small> : null}</td>
                    <td><a className="lead-link" href={"/leads/" + t.lead_id}>Lead #{t.lead_id}</a></td>
                    <td>{fmtDateTime(t.due_at)}</td>
                    <td>{t.channel}</td>
                    <td><span className={tone(t.status)}>{t.status}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
