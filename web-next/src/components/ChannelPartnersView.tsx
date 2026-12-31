"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { inr, initials } from "@/lib/format";
import type { Lead } from "@/lib/types";
import { EmptyPanel, ErrorPanel, PendingPanel, SkeletonRows } from "@/components/Skeleton";

type LoadState = "loading" | "ok" | "error";

function errText(reason: unknown): string {
  return reason instanceof Error ? reason.message : String(reason);
}

function fmtDate(value: unknown): string {
  if (!value) return "Date n/a";
  const d = new Date(String(value));
  if (Number.isNaN(d.getTime())) return String(value);
  try {
    return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
  } catch {
    return String(value).slice(0, 10);
  }
}

export default function ChannelPartnersView() {
  const [leads, setLeads] = useState<Lead[]>([]);
  const [state, setState] = useState<LoadState>("loading");
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [tier, setTier] = useState<"all" | "warm" | "new">("all");

  const load = useCallback(async () => {
    setState("loading");
    setError("");
    try {
      const data = await api.leads(100);
      setLeads(Array.isArray(data.leads) ? data.leads : []);
      setState("ok");
    } catch (e) {
      setLeads([]);
      setError(errText(e));
      setState("error");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return leads.filter((l) => {
      if (tier === "warm" && !/warm|hot|qualified|visit/i.test(String(l.status || l.message || ""))) return false;
      if (tier === "new" && String(l.status || "").toLowerCase() !== "new") return false;
      if (!q) return true;
      return [l.name, l.phone, l.source, l.message].join(" ").toLowerCase().includes(q);
    });
  }, [leads, query, tier]);

  return (
    <div className="page channel-page">
      <div className="page-head">
        <div>
          <span className="kicker">Real Estate · Channel partners</span>
          <h1>Channel partners</h1>
          <p>Live CRM leads from /api/leads. Broker roster, lead routing and commission ledger APIs are backend pending — no sample brokers or commissions.</p>
        </div>
        <span className={state === "error" ? "pill err" : "pill"}><i />{state === "error" ? "Leads API unavailable" : state === "loading" ? "Loading…" : "Live · " + leads.length + " leads"}</span>
      </div>

      <div className="suite-links" aria-label="Real estate suite links">
        <Link href="/builder-projects">Builder projects</Link>
        <Link href="/rental-management">Rental management</Link>
        <a href="/channel-partners.html">Legacy partners page</a>
      </div>

      <div className="stats">
        <div className="stat"><span className="label">Brokers</span><b>—</b><small>Backend pending</small></div>
        <div className="stat"><span className="label">Live CRM leads</span><b>{state === "ok" ? leads.length : "—"}</b><small>{state === "error" ? "API unavailable" : state === "loading" ? "Loading…" : "Live /api/leads"}</small></div>
        <div className="stat"><span className="label">Conversion</span><b>—</b><small>Broker routing pending</small></div>
        <div className="stat"><span className="label">Commission due</span><b>—</b><small>Ledger API pending</small></div>
      </div>

      <section className="card">
        <div className="card-head">
          <div><h3>Broker roster</h3><p className="state">No broker records, tiers, RERA numbers or conversion stats exist in the backend yet.</p></div>
          <span className="badge warm">Backend pending</span>
        </div>
        <PendingPanel title="Broker roster API pending">Broker list aur unke stats backend se nahi aa rahe. Is page par koi broker invent nahi kiya jayega.</PendingPanel>
        <div className="actions" role="tablist" aria-label="Broker tier filters">
          {(["all", "warm", "new"] as const).map((key) => (
            <button key={key} type="button" className={tier === key ? "btn primary small" : "btn ghost small"} onClick={() => setTier(key)}>
              {key === "all" ? "All leads" : key === "warm" ? "Warm" : "New"}
            </button>
          ))}
          <button type="button" className="btn small" disabled title="Lead routing API backend pending">Auto-assign · Backend pending</button>
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <div><h3>Live CRM leads</h3><p className="state">Search real leads; routing is not available until broker assignment API exists.</p></div>
          <span className="badge ok">/api/leads</span>
        </div>
        <div className="field">
          <label htmlFor="wnBrokerSearch">Search leads</label>
          <input id="wnBrokerSearch" type="search" placeholder="Name, phone, source ya message" value={query} onChange={(e) => setQuery(e.target.value)} autoComplete="off" />
        </div>
        {state === "loading" ? <SkeletonRows rows={5} label="Loading channel partner leads" /> : null}
        {state === "error" ? <ErrorPanel title="Leads API did not answer." message={error} onRetry={() => void load()} /> : null}
        {state === "ok" && leads.length === 0 ? <EmptyPanel>Abhi backend me koi lead nahi hai.</EmptyPanel> : null}
        {state === "ok" && leads.length > 0 && filtered.length === 0 ? <EmptyPanel>Is search/filter se koi lead match nahi hua.</EmptyPanel> : null}
        {state === "ok" && filtered.length > 0 ? (
          <div className="lead-cards">
            {filtered.map((l) => (
              <div className="res-lead" key={l.id}>
                <span className="res-lead-mark" aria-hidden="true">{initials(l.name)}</span>
                <div className="res-lead-main">
                  <b>{l.name || "Lead #" + l.id}</b>
                  <span>{l.message || l.source || "CRM lead"} · {l.budget ? inr(l.budget) : "Budget n/a"}</span>
                </div>
                <div className="res-lead-side">
                  <span>{l.source || "Lead"}</span>
                  <b>{fmtDate(l.created_at)}</b>
                </div>
                <span className="badge">Routing pending</span>
              </div>
            ))}
          </div>
        ) : null}
      </section>

      <section className="card">
        <div className="card-head">
          <div><h3>Commission ledger</h3><p className="state">No commission endpoint exists yet.</p></div>
          <span className="badge warm">Backend pending</span>
        </div>
        <PendingPanel title="Commission ledger API pending">Commission amounts, due dates aur reminders ke liye backend ledger nahi hai. Kuch bhi sample deals se calculate nahi kiya gaya.</PendingPanel>
      </section>
    </div>
  );
}
