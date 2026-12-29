"use client";

import { useEffect, useState } from "react";
import { api, ApiError, type ReportWindow } from "@/lib/api";
import type { ReportsSummary, TopServices } from "@/lib/types";
import { compact, inr, num, pct } from "@/lib/format";

const WINDOWS: ReportWindow[] = [7, 30];

function errText(reason: unknown): string {
  if (reason instanceof ApiError) {
    return reason.status === 401
      ? "HTTP 401 — this endpoint needs a signed-in session. Sign in again, then reload."
      : reason.message;
  }
  if (reason instanceof Error) return reason.message;
  return String(reason);
}

export default function ReportsView() {
  const [days, setDays] = useState<ReportWindow>(30);
  const [summary, setSummary] = useState<ReportsSummary | null>(null);
  const [top, setTop] = useState<TopServices | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    (async () => {
      const [s, t] = await Promise.allSettled([api.reportsSummary(days), api.topServices(days)]);
      if (cancelled) return;
      if (s.status === "fulfilled") {
        setSummary(s.value);
        setError(null);
      } else {
        setSummary(null);
        setError(errText(s.reason));
      }
      setTop(t.status === "fulfilled" ? t.value : null);
      setLoading(false);
    })();
    return () => {
      cancelled = true;
    };
  }, [days]);

  const totals = summary?.totals ?? null;
  const previous = summary?.previous ?? null;
  const series = summary?.series ?? summary?.days ?? [];
  const maxLeads = series.reduce((m, d) => Math.max(m, d.leads), 1);
  const services = top?.services ?? [];
  const maxService = services.reduce((m, s) => Math.max(m, s.count), 1);

  const leadsNow = num(totals?.leads);
  const leadsPrev = num(previous?.leads);
  const leadChange = pct(leadsNow !== null && leadsPrev !== null && leadsPrev > 0 ? ((leadsNow - leadsPrev) / leadsPrev) * 100 : null);

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <span className="kicker">Reports</span>
          <h1>Performance</h1>
          <p>Counted from stored rows for this tenant. A metric the backend does not track stays a dash, never a zero.</p>
        </div>
        <div className="seg" role="group" aria-label="Report window">
          {WINDOWS.map((w) => (
            <button key={w} type="button" className={days === w ? "on" : undefined} onClick={() => setDays(w)}>
              Last {w} days
            </button>
          ))}
        </div>
      </div>

      {error ? <div className="card"><p className="state error">Reports API did not answer: {error}</p></div> : null}
      {loading && !summary ? <p className="state">Loading report…</p> : null}

      {totals ? (
        <>
          <div className="stats">
            <div className="stat">
              <span className="label">Total leads</span>
              <b>{compact(totals.leads)}</b>
              <small>{leadChange ? <em className={leadChange.startsWith("-") ? "trend neg" : "trend"}>{leadChange}</em> : "no previous-period base"} {leadChange ? "vs previous period" : ""}</small>
            </div>
            <div className="stat">
              <span className="label">Replies</span>
              <b>{compact(totals.replies)}</b>
              <small>{totals.replies === null ? "not tracked yet" : "first replies sent"}</small>
            </div>
            <div className="stat">
              <span className="label">Site visits</span>
              <b>{compact(totals.visits)}</b>
              <small>{totals.visits === null ? "not tracked yet" : "visits created in window"}</small>
            </div>
            <div className="stat">
              <span className="label">Meetings</span>
              <b>{compact(totals.meetings)}</b>
              <small>{totals.meetings === null ? "not tracked yet" : "meetings started in window"}</small>
            </div>
            <div className="stat">
              <span className="label">Approvals pending</span>
              <b>{compact(totals.approvals_pending)}</b>
              <small>waiting on a human decision</small>
            </div>
            <div className="stat">
              <span className="label">Cost per lead</span>
              <b>{inr(totals.cost_per_lead)}</b>
              <small>{totals.cost_per_lead === null ? "no usage records in window" : "from metered usage"}</small>
            </div>
          </div>

          <section className="card">
            <div className="card-head">
              <h2>Leads per day</h2>
              <span className="badge">last {summary?.window_days ?? days} days</span>
            </div>
            {series.length === 0 ? <p className="empty">No daily series returned.</p> : (
              <div className="bars">
                {series.map((d) => (
                  <div key={d.date} className={"bar-col" + (d.leads === 0 ? " zero" : "")} title={d.date + ": " + d.leads + " leads · " + d.runs + " runs · " + d.visits_booked + " visits booked"}>
                    <i style={{ height: Math.round((d.leads / maxLeads) * 100) + "%" }} />
                    <span>{d.date.slice(8, 10)}</span>
                  </div>
                ))}
              </div>
            )}
            <p className="note" style={{ marginTop: 10 }}>Leads created on each day. Hover a bar for runs and visits booked that day.</p>
          </section>

          <section className="card">
            <div className="card-head">
              <h2>Top services</h2>
              <span className="badge">{top ? top.services.length + " departments" : "unavailable"}</span>
            </div>
            {services.length === 0 ? <p className="empty">Top services API did not return a ranking for this window.</p> : (
              <div className="services">
                {services.map((s) => (
                  <div className="service" key={s.department_key}>
                    <span style={{ minWidth: 140 }}>{s.name}</span>
                    <span className="track"><i style={{ width: Math.round((s.count / maxService) * 100) + "%" }} /></span>
                    <em>{s.count}</em>
                  </div>
                ))}
              </div>
            )}
            <p className="note" style={{ marginTop: 10 }}>Leads for the leads desk, workflow runs attributed to every other department.</p>
          </section>
        </>
      ) : null}
    </div>
  );
}
