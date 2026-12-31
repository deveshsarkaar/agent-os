"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { localDayISO, presalesApi, countOf } from "@/lib/presales";
import type { ReportsDaily, ReportsDigest, ReportsSummary } from "@/lib/types";
import { SkeletonCards } from "@/components/Skeleton";
import PresalesNav from "@/components/PresalesNav";

const SCREENS = [
  {
    href: "/leads",
    kicker: "Lead detail",
    title: "One enquiry, every signal",
    body: "Open any lead for live name, phone, source, budget, message, linked site visits and follow-ups. Score, grade, location, intent and next best action stay marked Backend pending until their read API exists.",
    badge: "Budget + profile live",
  },
  {
    href: "/campaigns/cold-outreach",
    kicker: "Campaigns",
    title: "Cold lead outreach",
    body: "Old database, new conversation. Watch real outreach workflow runs, configured sending channels and stored send records; audience building is backend pending.",
    badge: "Runs + sends live",
  },
  {
    href: "/campaigns/lead-recycling",
    kicker: "Campaigns",
    title: "Lead recycling",
    body: "Lost and no-response leads for a new launch. See the live lead-pool snapshot and the due follow-up queue; the recycling segment itself is backend pending.",
    badge: "Pool snapshot live",
  },
  {
    href: "/campaigns/site-visit-reminders",
    kicker: "Campaigns",
    title: "Site visit reminders",
    body: "Reminder timeline built from live visit slots and stored follow-up tasks, with the 24-hour reminder window computed from each slot.",
    badge: "Timeline live",
  },
  {
    href: "/sales-dashboard",
    kicker: "Sales",
    title: "Sales dashboard",
    body: "Site visit outcomes, the lead pipeline and the team in one view. Visits and live agent presence are live; per-stage counts and per-agent performance are backend pending.",
    badge: "Visits + presence live",
  },
  {
    href: "/speed-to-lead",
    kicker: "Speedy response",
    title: "Speed-to-lead call status",
    body: "Newest enquiries beside the live median first-reply metric. Per-enquiry call status, seconds to call and call language have no read API yet and stay pending.",
    badge: "Daily median live",
  },
];

export default function PresalesHubView() {
  const [digest, setDigest] = useState<ReportsDigest | null>(null);
  const [daily, setDaily] = useState<ReportsDaily | null>(null);
  const [summary, setSummary] = useState<ReportsSummary | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const [d, day, s] = await Promise.allSettled([
        api.reportsDigest(),
        presalesApi.dailyReport(localDayISO()),
        api.reportsSummary(7),
      ]);
      if (cancelled) return;
      setDigest(d.status === "fulfilled" ? d.value : null);
      setDaily(day.status === "fulfilled" ? day.value : null);
      setSummary(s.status === "fulfilled" ? s.value : null);
      setLoading(false);
    })();
    return () => { cancelled = true; };
  }, []);

  const live = Boolean(digest || daily || summary);
  const median = countOf(daily?.median_first_reply_seconds);
  const replies = countOf(summary?.totals?.replies);

  return (
    <div className="page presales-page">
      <div className="page-head">
        <div>
          <span className="kicker">Real Estate · Presales command centre</span>
          <h1>Presales, at a glance</h1>
          <p>One hub for lead detail, campaigns, sales and speed-to-lead. Every number is read from an existing API; screens say Backend pending where the contract is missing.</p>
        </div>
        <span className={live ? "pill" : "pill err"}><i />{loading ? "Loading…" : live ? "Live · connected" : "APIs unavailable"}</span>
      </div>

      <PresalesNav active="/presales" />

      {loading ? <SkeletonCards count={4} label="Loading today's presales snapshot…" /> : (
        <div className="stats">
          <div className="stat">
            <span className="label">New leads today</span>
            <b>{digest ? digest.leads_today : "—"}</b>
            <small>{digest ? "from /api/reports/digest" : "digest API did not answer"}</small>
          </div>
          <div className="stat">
            <span className="label">Site visits booked today</span>
            <b>{digest ? digest.visits_booked_today ?? "—" : "—"}</b>
            <small>{digest ? "completed " + (digest.visits_completed_today ?? "—") + " · no-show " + (digest.visits_no_show_today ?? "—") : "digest API did not answer"}</small>
          </div>
          <div className="stat">
            <span className="label">Follow-ups due</span>
            <b>{digest ? digest.followups_due ?? "—" : "—"}</b>
            <small>{digest ? "open follow-up tasks due now" : "digest API did not answer"}</small>
          </div>
          <div className="stat">
            <span className="label">Median first reply</span>
            <b>{median === null ? "—" : Math.round(median * 10) / 10 + "s"}</b>
            <small>{daily ? (median === null ? "not tracked for today" : "today · /api/reports/daily") : "daily report API did not answer"}</small>
          </div>
          <div className="stat">
            <span className="label">Replies tracked · 7d</span>
            <b>{replies === null ? "—" : replies.toLocaleString("en-IN")}</b>
            <small>{replies === null ? "reply tracking not enabled yet" : "latest reply per lead in window"}</small>
          </div>
        </div>
      )}

      <div className="ps-card-grid">
        {SCREENS.map((screen) => (
          <Link key={screen.href} href={screen.href} className="ps-link-card">
            <span className="kicker">{screen.kicker}</span>
            <b>{screen.title}</b>
            <p>{screen.body}</p>
            <span className="ps-link-foot">
              <span className="badge warm">{screen.badge}</span>
              <em>Open →</em>
            </span>
          </Link>
        ))}
      </div>
    </div>
  );
}
