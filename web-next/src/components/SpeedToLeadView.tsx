"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { countOf, errText, fmtDateTime, localDayISO, presalesApi, secondsLabel } from "@/lib/presales";
import { compact } from "@/lib/format";
import { PendingPanel, SkeletonCards } from "@/components/Skeleton";
import type { Lead, ReportsDaily, ReportsSummary } from "@/lib/types";
import PresalesNav from "@/components/PresalesNav";

export default function SpeedToLeadView() {
  const [day, setDay] = useState<string>(() => localDayISO());
  const [daily, setDaily] = useState<ReportsDaily | null>(null);
  const [summary, setSummary] = useState<ReportsSummary | null>(null);
  const [leads, setLeads] = useState<Lead[] | null>(null);
  const [dailyError, setDailyError] = useState("");
  const [summaryError, setSummaryError] = useState("");
  const [leadsError, setLeadsError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const [s, l] = await Promise.allSettled([api.reportsSummary(7), api.leads(200)]);
      if (cancelled) return;
      if (s.status === "fulfilled") setSummary(s.value); else { setSummary(null); setSummaryError(errText(s.reason)); }
      if (l.status === "fulfilled") setLeads(Array.isArray(l.value.leads) ? l.value.leads : []); else { setLeads(null); setLeadsError(errText(l.reason)); }
      setLoading(false);
    })();
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (!day) return;
    let cancelled = false;
    setDaily(null);
    (async () => {
      try {
        const data = await presalesApi.dailyReport(day);
        if (!cancelled) { setDaily(data); setDailyError(""); }
      } catch (e) {
        if (!cancelled) { setDaily(null); setDailyError(errText(e)); }
      }
    })();
    return () => { cancelled = true; };
  }, [day]);

  const median = countOf(daily?.median_first_reply_seconds);
  const replies = countOf(summary?.totals?.replies);
  const rows = leads || [];
  const allError = Boolean(dailyError && summaryError && leadsError);
  const pillText = loading ? "Loading…" : allError ? "APIs unavailable" : "Live metrics + pending call log";

  return (
    <div className="page presales-page">
      <div className="page-head">
        <div>
          <span className="kicker">Presales · Speed-to-lead</span>
          <h1>Speed-to-lead call status</h1>
          <p>Har nayi enquiry par call hua ya nahi, kitne seconds me aur kis bhasha me. Per-enquiry call data ka backend read contract abhi nahi hai; live median first-reply metric aur enquiry inbox neeche hain.</p>
        </div>
        <div className="ps-head-tools">
          <span className={allError ? "pill err" : "pill"}><i />{pillText}</span>
          <div className="ps-day-picker">
            <label htmlFor="stl-day">Report day</label>
            <input id="stl-day" type="date" value={day} onChange={(ev) => setDay(ev.target.value)} />
          </div>
        </div>
      </div>

      <PresalesNav active="/speed-to-lead" />

      <PendingPanel title="Per-enquiry call status, seconds to call and call language">
        No read API returns call attempts per lead. The voice endpoints only accept worker records, and the lead list carries no call fields. Call status, seconds-to-call and language columns stay Backend pending until that contract exists; no call outcome is mocked.
      </PendingPanel>

      {loading && !daily ? <SkeletonCards count={4} label="Loading speed-to-lead metrics…" /> : (
        <div className="stats">
          <div className="stat">
            <span className="label">Median first reply</span>
            <b>{daily ? secondsLabel(daily.median_first_reply_seconds) : "—"}</b>
            <small>{daily ? (median === null ? "not tracked for " + day : "selected day · /api/reports/daily") : dailyError ? "daily report API did not answer" : "Loading…"}</small>
          </div>
          <div className="stat">
            <span className="label">Replies tracked · 7d</span>
            <b>{summary ? compact(replies) : "—"}</b>
            <small>{summary ? (replies === null ? "reply tracking not enabled yet" : "latest reply per lead in window") : summaryError ? "summary API did not answer" : "Loading…"}</small>
          </div>
          <div className="stat">
            <span className="label">Enquiries in inbox</span>
            <b>{leads ? compact(leads.length) : "—"}</b>
            <small>{leads ? "latest " + leads.length + " rows from /api/leads" : leadsError ? "leads API did not answer" : "Loading…"}</small>
          </div>
          <div className="stat">
            <span className="label">Call outcome coverage</span>
            <b>—</b>
            <small>Backend pending · no call read API yet</small>
          </div>
        </div>
      )}

      <section className="card">
        <div className="card-head"><h2>New enquiries</h2><span className="badge ok">Live leads · pending call fields</span></div>
        <p className="note">Live rows from <code>GET /api/leads</code>, newest first. Call columns stay pending per row because no API reports whether that enquiry was called.</p>
        {leadsError ? (
          <p className="state error">Leads API did not answer: {leadsError}</p>
        ) : leads === null ? (
          <p className="state">Loading enquiries…</p>
        ) : rows.length === 0 ? (
          <p className="empty">No enquiries yet. New leads will appear here as soon as they land.</p>
        ) : (
          <div className="table-wrap">
            <table className="leads">
              <thead><tr><th>Enquiry</th><th>Source</th><th>Received</th><th>Call status</th><th>Seconds to call</th><th>Language</th></tr></thead>
              <tbody>
                {rows.map((l) => (
                  <tr key={l.id}>
                    <td><Link className="lead-link" href={"/leads/" + l.id}><b>{l.name}</b></Link></td>
                    <td><span className="badge warm">{l.source}</span></td>
                    <td title={l.created_at || undefined}>{fmtDateTime(l.created_at)}</td>
                    <td><span className="badge warm">Backend pending</span></td>
                    <td>—</td>
                    <td>—</td>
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
