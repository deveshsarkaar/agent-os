"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import AgentWorkPanel from "@/components/AgentWorkPanel";
import type { Company, CompanyOverview, Employee, Kpis, Workforce } from "@/lib/types";
import { ago, colorFor, compact, initials, inr, isWorking, pct, statusWord, titleCase } from "@/lib/format";

const RANGES = [7, 30, 90];

/** Default task per real-estate department (same wording the legacy page dispatches). */
const DEPARTMENTS = [
  { key: "leads", short: "Leads", task: "Reply to new property enquiries and capture budget, area and BHK." },
  { key: "calling", short: "Calling", task: "Call new leads and confirm budget, area and site-visit intent." },
  { key: "followup", short: "Follow-up", task: "Follow up on site visits and nudge warm buyers." },
  { key: "crm", short: "CRM", task: "Keep lead records, property matches and visit notes up to date." },
  { key: "outreach", short: "Outreach", task: "Draft personalised outreach for fresh property matches." },
  { key: "content", short: "Content", task: "Create property highlights and area guides for social." },
];

function errText(reason: unknown): string {
  if (reason instanceof Error) return reason.message;
  return String(reason);
}

export default function HomeView() {
  const [days, setDays] = useState(30);
  const [overview, setOverview] = useState<CompanyOverview | null>(null);
  const [workforce, setWorkforce] = useState<Workforce | null>(null);
  const [kpis, setKpis] = useState<Kpis | null>(null);
  const [pendingCount, setPendingCount] = useState<number | null>(null);
  const [live, setLive] = useState<"connecting" | "connected" | "degraded">("connecting");
  const [error, setError] = useState<string | null>(null);
  const [dispatching, setDispatching] = useState(false);
  const [dispatchNote, setDispatchNote] = useState<string | null>(null);
  const [selectedAgent, setSelectedAgent] = useState<Employee | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const [boot, k, w, o] = await Promise.allSettled([
        api.bootstrap(),
        api.kpis(),
        api.workforce(),
        api.overview(days),
      ]);
      if (cancelled) return;
      setPendingCount(boot.status === "fulfilled" ? boot.value.pending.length : null);
      if (k.status === "fulfilled") setKpis(k.value);
      if (w.status === "fulfilled") setWorkforce(w.value);
      if (o.status === "fulfilled") {
        setOverview(o.value);
        setError(null);
      } else {
        setError(errText(o.reason));
      }
      setLive(w.status === "fulfilled" && o.status === "fulfilled" ? "connected" : "degraded");
    })();
    return () => {
      cancelled = true;
    };
  }, [days]);

  useEffect(() => {
    const id = window.setInterval(async () => {
      if (document.hidden) return;
      try {
        const [w, o] = await Promise.all([api.workforce(), api.overview(days)]);
        setWorkforce(w);
        setOverview(o);
        setLive("connected");
      } catch {
        setLive("degraded");
      }
    }, 8000);
    return () => window.clearInterval(id);
  }, [days]);

  const refresh = useCallback(async () => {
    try {
      const [w, o] = await Promise.all([api.workforce(), api.overview(days)]);
      setWorkforce(w);
      setOverview(o);
    } catch {
      /* keep last good snapshot */
    }
  }, [days]);

  async function startWorkday() {
    setDispatching(true);
    setDispatchNote(null);
    const queued: string[] = [];
    const failed: string[] = [];
    for (const dept of DEPARTMENTS) {
      try {
        const res = await api.dispatch(dept.key, dept.task);
        queued.push(dept.short + " #" + res.run_id);
      } catch (e) {
        failed.push(dept.short + ": " + errText(e));
      }
    }
    setDispatchNote(
      queued.length
        ? "Queued " + queued.join(", ") + (failed.length ? " · not queued: " + failed.join("; ") : "")
        : failed.join("; ") || "Nothing queued"
    );
    setDispatching(false);
    await refresh();
  }

  const company: Company = overview?.company ?? workforce?.company ?? {};
  const business = overview?.business ?? null;
  const campaigns = overview?.campaigns ?? null;
  const departments: Array<{ key: string; name: string; count: number; online: number; working: number }> =
    overview?.departments ?? workforce?.departments ?? [];
  const activity = overview?.recent_activity ?? [];
  const employees = workforce?.employees ?? [];
  const onDuty = [...employees].sort((a, b) => Number(isWorking(b.status)) - Number(isWorking(a.status))).slice(0, 12);
  const leadsByDay = business?.leads_by_day ?? [];
  const maxDay = leadsByDay.reduce((m, d) => Math.max(m, d.count), 1);

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <span className="kicker">Live office</span>
          <h1>{company.brand_name || company.name || "Ghar Leads"}</h1>
          <p>{company.tagline || "Har property, sahi grahak tak"} — every number below is counted from backend rows.</p>
        </div>
        <span className={live === "connected" ? "pill" : "pill err"}>
          <i />
          {live === "connected" ? "Live · connected" : live === "connecting" ? "Connecting…" : "Overview mode"}
        </span>
      </div>

      <nav className="suite-links" aria-label="Agent OS suites and entry points">
        <Link href="/clinic">Clinic 3D campus</Link>
        <Link href="/lead-finder">Lead Finder (prospecting)</Link>
        <Link href="/presales">Presales command centre</Link>
        <Link href="/builder-projects">Builder projects</Link>
        <Link href="/channel-partners">Channel partners</Link>
        <Link href="/rental-management">Rental management</Link>
        <Link href="/settings/connectors">Settings → Connectors</Link>
        <a href="/real-estate-office.html">Real Estate demo →</a>
        <a href="/ghar-leads.html#talk">Talk to your team →</a>
      </nav>

      {error && !overview ? (
        <div className="card">
          <p className="state error">Overview API did not answer: {error}</p>
        </div>
      ) : null}
      {!overview && !error ? <p className="state">Loading live data…</p> : null}

      <div className="stats">
        <div className="stat">
          <span className="label">Leads today</span>
          <b>{compact(kpis?.leads_today)}</b>
          <small>{kpis?.leads_foot || "waiting for data"}</small>
        </div>
        <div className="stat">
          <span className="label">First reply</span>
          <b>{kpis?.first_reply_seconds === null || kpis?.first_reply_seconds === undefined ? "—" : kpis.first_reply_seconds + "s"}</b>
          <small>{kpis?.first_reply_seconds === null ? "not tracked yet" : "average seconds"}</small>
        </div>
        <div className="stat">
          <span className="label">Site visits booked</span>
          <b>{compact(kpis?.visits_booked)}</b>
          <small>all time, from visit workflows</small>
        </div>
        <div className="stat">
          <span className="label">Approvals waiting</span>
          <b>{compact(kpis?.approvals_waiting)}</b>
          <small>
            <Link href="/approvals">{pendingCount === null ? "Open approvals" : pendingCount + " in your queue →"}</Link>
          </small>
        </div>
        <div className="stat">
          <span className="label">Active campaigns</span>
          <b>{compact(campaigns?.active_count)}</b>
          <small>{compact(campaigns?.running_count)} running now</small>
        </div>
      </div>

      <div className="grid two">
        <section className="card">
          <div className="card-head">
            <h2>Business pulse</h2>
            <div className="seg" role="group" aria-label="Reporting period">
              {RANGES.map((r) => (
                <button key={r} type="button" className={days === r ? "on" : undefined} onClick={() => setDays(r)}>
                  {r} days
                </button>
              ))}
            </div>
          </div>
          <div className="stats">
            <div className="stat">
              <span className="label">{business?.revenue_label || "Revenue (won deals)"}</span>
              <b>{inr(business?.revenue_amount, business?.revenue_currency)}</b>
              {business?.revenue_amount === null ? <small>no won deals yet</small> : (
                <small><em className={"trend" + (pct(business?.revenue_growth_pct).startsWith("-") ? " neg" : "")}>{pct(business?.revenue_growth_pct) || "no change"}</em> vs previous period</small>
              )}
            </div>
            <div className="stat">
              <span className="label">Total leads</span>
              <b>{compact(business?.leads_total)}</b>
              <small><em className={"trend" + (pct(business?.leads_growth_pct).startsWith("-") ? " neg" : "")}>{pct(business?.leads_growth_pct) || "no change"}</em> vs previous period</small>
            </div>
          </div>
          <div className="bars" aria-label="Leads per day">
            {leadsByDay.length === 0 ? <p className="empty">No daily lead series yet.</p> : leadsByDay.map((d) => (
              <div key={d.date} className={"bar-col" + (d.count === 0 ? " zero" : "")} title={d.date + ": " + d.count + " leads"}>
                <i style={{ height: Math.round((d.count / maxDay) * 100) + "%" }} />
                <span>{d.date.slice(8, 10)}</span>
              </div>
            ))}
          </div>
        </section>

        <section className="card">
          <div className="card-head">
            <h2>Employees on duty</h2>
            <span className="badge">{workforce ? workforce.summary.working + " working / " + workforce.summary.total + " total" : "loading"}</span>
          </div>
          {onDuty.length === 0 ? (
            <p className="empty">The backend returned no roster for this tenant yet.</p>
          ) : (
            <ul className="list">
              {onDuty.map((e) => (
                <li className="row" key={String(e.id)}>
                  <button type="button" className="row-btn" onClick={() => setSelectedAgent(e)} aria-label={"Open work screen for " + e.name}>
                    <span className="avatar" style={{ background: colorFor(e.department + e.name) }}>{initials(e.name)}</span>
                    <span className="grow">
                      <b>{e.name}</b>
                      <small>{e.role} · {titleCase(e.department)} · {isWorking(e.status) && e.current_task ? e.current_task : statusWord(e.status)}</small>
                    </span>
                    <span className={isWorking(e.status) ? "badge ok" : "badge"}>{statusWord(e.status)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <div className="actions" style={{ marginTop: 12 }}>
            <button className="btn primary" type="button" onClick={startWorkday} disabled={dispatching}>
              {dispatching ? "Dispatching…" : "Start AI workday"}
            </button>
          </div>
          {dispatchNote ? <p className="state" style={{ marginTop: 10 }}>{dispatchNote}</p> : null}
        </section>
      </div>

      <section className="card">
        <div className="card-head">
          <h2>Departments</h2>
          <span className="badge">{departments.length} teams</span>
        </div>
        {departments.length === 0 ? <p className="empty">No departments yet.</p> : (
          <div className="dep-grid">
            {departments.map((d) => (
              <div className="dep" key={d.key}>
                <b>{d.name}</b>
                <span>{d.count} people · {d.online} online</span>
                <div className={d.working > 0 ? "working" : ""}>{d.working} working</div>
              </div>
            ))}
          </div>
        )}
      </section>

      <div className="grid two">
        <section className="card">
          <div className="card-head">
            <h2>Active campaigns</h2>
            <span className="badge">{campaigns ? campaigns.items.length : 0} in view</span>
          </div>
          {!campaigns || campaigns.items.length === 0 ? (
            <p className="empty">No active campaign in the database yet. Queue the first outreach run and it will appear here.</p>
          ) : (
            <ul className="list">
              {campaigns.items.map((it, idx) => (
                <li className="row" key={it.name + it.channel + it.status + idx}>
                  <span className="grow">
                    <b>{it.name}</b>
                    <small>{it.channel} · {it.status} · sent {it.sent} · replied {it.replied === null ? "—" : it.replied}</small>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="card">
          <div className="card-head">
            <h2>Recent activity</h2>
            <span className="badge">last {days} days</span>
          </div>
          {activity.length === 0 ? (
            <p className="empty">No activity yet. New leads and agent work will show here.</p>
          ) : (
            <ul className="list">
              {activity.slice(0, 8).map((a, idx) => (
                <li className="row" key={String(a.created_at) + idx}>
                  <span className="grow">
                    <b>{a.title}</b>
                    <small>{titleCase(a.department || "general")}</small>
                  </span>
                  <span className="when">{ago(a.ago_minutes, a.created_at)}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
      <AgentWorkPanel agent={selectedAgent} onClose={() => setSelectedAgent(null)} />
    </div>
  );
}
