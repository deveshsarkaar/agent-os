"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { errText, fmtDateTime, presalesApi } from "@/lib/presales";
import { compact } from "@/lib/format";
import { PendingPanel, SkeletonCards } from "@/components/Skeleton";
import type { CompanyOverview, OutreachChannelStatus, OutreachSend, OutreachStatus } from "@/lib/types";
import PresalesNav from "@/components/PresalesNav";

function runTone(status: unknown): string {
  const s = String(status || "").toLowerCase();
  if (s === "completed") return "badge ok";
  if (s === "failed") return "badge warm";
  return "badge";
}

function channelTone(status: unknown): string {
  const s = String(status || "").toLowerCase();
  if (["configured", "ready", "ok", "live", "connected", "active"].includes(s)) return "badge ok";
  if (["not_configured", "disabled", "not_available", "missing"].includes(s)) return "badge warm";
  return "badge";
}

export default function ColdOutreachView() {
  const [overview, setOverview] = useState<CompanyOverview | null>(null);
  const [status, setStatus] = useState<OutreachStatus | null>(null);
  const [sends, setSends] = useState<OutreachSend[] | null>(null);
  const [errors, setErrors] = useState<{ overview: string; status: string; sends: string }>({ overview: "", status: "", sends: "" });
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const [o, s, se] = await Promise.allSettled([
        api.overview(90),
        presalesApi.outreachStatus(),
        presalesApi.outreachSends(25),
      ]);
      if (cancelled) return;
      const next = { overview: "", status: "", sends: "" };
      if (o.status === "fulfilled") setOverview(o.value); else { setOverview(null); next.overview = errText(o.reason); }
      if (s.status === "fulfilled") setStatus(s.value); else { setStatus(null); next.status = errText(s.reason); }
      if (se.status === "fulfilled") setSends(Array.isArray(se.value.sends) ? se.value.sends : []); else { setSends(null); next.sends = errText(se.reason); }
      setErrors(next);
      setLoading(false);
    })();
    return () => { cancelled = true; };
  }, []);

  const items = overview?.campaigns?.items ?? [];
  const sentTotal = items.reduce((sum, item) => sum + (typeof item.sent === "number" ? item.sent : 0), 0);
  const channels = status?.channels ? Object.keys(status.channels) : [];
  const allFailed = !loading && Boolean(errors.overview && errors.status && errors.sends);

  return (
    <div className="page presales-page">
      <div className="page-head">
        <div>
          <span className="kicker">Presales · Campaigns</span>
          <h1>Cold lead outreach</h1>
          <p>Purane database ko nayi baat ke liye wapas contact karna. Yahan live outreach runs, channel readiness aur stored send records dikhte hain; audience selection ka backend contract abhi pending hai.</p>
        </div>
        <span className={allFailed ? "pill err" : "pill"}><i />{loading ? "Loading…" : allFailed ? "APIs unavailable" : "Live APIs + pending gaps"}</span>
      </div>

      <PresalesNav active="/campaigns/cold-outreach" />

      <PendingPanel title="Cold-lead audience, segments and campaign builder">
        No API selects old or dormant leads, scores their last-contact age or creates a cold-outreach audience. Those controls stay disabled here; only real outreach workflow runs and send records are shown below, with no mock contacts.
      </PendingPanel>

      {loading ? <SkeletonCards count={4} label="Loading outreach data…" /> : (
        <div className="stats">
          <div className="stat">
            <span className="label">Outreach runs · 90d</span>
            <b>{overview ? compact(sentTotal) : "—"}</b>
            <small>{overview ? "workflow runs grouped by /api/company/overview" : "overview API did not answer"}</small>
          </div>
          <div className="stat">
            <span className="label">Active now</span>
            <b>{overview ? compact(overview.campaigns.active_count) : "—"}</b>
            <small>{overview ? "running " + overview.campaigns.running_count + " · queued or running" : "overview API did not answer"}</small>
          </div>
          <div className="stat">
            <span className="label">Recent sends</span>
            <b>{sends ? compact(sends.length) : "—"}</b>
            <small>{sends ? "latest rows from /api/outreach/sends" : "outreach sends API did not answer"}</small>
          </div>
          <div className="stat">
            <span className="label">Configured channel</span>
            <b>{status ? status.configured_channel || "None" : "—"}</b>
            <small>{status ? "from /api/outreach/status · names only" : "outreach status API did not answer"}</small>
          </div>
        </div>
      )}

      <section className="card">
        <div className="card-head"><h2>Live outreach runs · last 90 days</h2><span className="badge ok">Live · /api/company/overview</span></div>
        <p className="note">Workflow runs whose key contains campaign or outreach, grouped by status and channel. A run is not the same as a delivered message.</p>
        {errors.overview ? (
          <p className="state error">Overview API did not answer: {errors.overview}</p>
        ) : overview === null ? (
          <p className="state">Loading outreach runs…</p>
        ) : items.length === 0 ? (
          <p className="empty">No campaign or outreach workflow runs were recorded in the last 90 days.</p>
        ) : (
          <div className="table-wrap">
            <table className="leads">
              <thead><tr><th>Campaign / workflow</th><th>Status</th><th>Channel</th><th>Runs</th><th>Replied</th></tr></thead>
              <tbody>
                {items.map((item, index) => (
                  <tr key={item.name + "-" + item.status + "-" + item.channel + "-" + index}>
                    <td><b>{item.name}</b></td>
                    <td><span className={runTone(item.status)}>{item.status}</span></td>
                    <td>{item.channel || "—"}</td>
                    <td>{compact(item.sent)}</td>
                    <td>{item.replied === null || item.replied === undefined ? "—" : compact(item.replied)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <div className="grid two">
        <section className="card">
          <div className="card-head"><h2>Channel readiness</h2><span className="badge ok">Live · /api/outreach/status</span></div>
          <p className="note">Capability status only. Credential values are never returned by this API.</p>
          {errors.status ? (
            <p className="state error">Outreach status API did not answer: {errors.status}</p>
          ) : status === null ? (
            <p className="state">Loading channel status…</p>
          ) : channels.length === 0 ? (
            <p className="empty">No channel capability rows were returned.</p>
          ) : (
            <ul className="list">
              {channels.map((key) => {
                const ch: OutreachChannelStatus = status.channels[key] || {};
                return (
                  <li className="row ps-channel" key={key}>
                    <div className="grow">
                      <b>{key}</b>
                      <small>{ch.provider ? "Provider: " + ch.provider : "Provider not named"}{ch.reason ? " · " + ch.reason : ""}</small>
                    </div>
                    <span className={channelTone(ch.status)}>{ch.status || "unknown"}</span>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <section className="card">
          <div className="card-head"><h2>Recent outreach sends</h2><span className="badge ok">Live · /api/outreach/sends</span></div>
          <p className="note">Stored send records across channels, newest first. Dry-run or unconfigured attempts appear with the status the backend returned.</p>
          {errors.sends ? (
            <p className="state error">Outreach sends API did not answer: {errors.sends}</p>
          ) : sends === null ? (
            <p className="state">Loading send records…</p>
          ) : sends.length === 0 ? (
            <p className="empty">No outreach send records stored for this workspace yet.</p>
          ) : (
            <div className="table-wrap">
              <table className="leads">
                <thead><tr><th>Time</th><th>Channel</th><th>Recipient</th><th>Status</th><th>Tries</th></tr></thead>
                <tbody>
                  {sends.map((s) => (
                    <tr key={s.record_id}>
                      <td>{fmtDateTime(s.created_at)}</td>
                      <td>{s.channel || "—"}</td>
                      <td className="ps-recipient">{s.recipient || "—"}</td>
                      <td>
                        <span className={channelTone(s.status)}>{s.status || "unknown"}</span>
                        {s.error_code || s.error ? <small className="ps-sub">{s.error_code || s.error}</small> : null}
                      </td>
                      <td>{s.attempts === undefined || s.attempts === null ? "—" : s.attempts}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
