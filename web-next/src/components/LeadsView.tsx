"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import type { Lead } from "@/lib/types";
import { ago, inr } from "@/lib/format";

function errText(reason: unknown): string {
  if (reason instanceof Error) return reason.message;
  return String(reason);
}

export default function LeadsView() {
  const [leads, setLeads] = useState<Lead[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.leads(100);
      setLeads(data.leads);
      setError(null);
    } catch (e) {
      setError(errText(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const q = query.trim().toLowerCase();
  const rows = (leads || []).filter((l) => {
    if (!q) return true;
    return [l.name, l.phone, l.source, l.message].some((v) => String(v || "").toLowerCase().includes(q));
  });

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <span className="kicker">Lead inbox</span>
          <h1>Leads</h1>
          <p>Newest enquiries for this tenant, straight from the leads API. Open a name for the full lead detail. Budget stays a dash when the lead did not share it.</p>
        </div>
        <span className="pill"><i />{leads ? leads.length + " leads" : "loading"}</span>
      </div>

      <div className="actions">
        <input
          className="btn"
          style={{ minWidth: 240, cursor: "text" }}
          placeholder="Search name, phone, source or message"
          value={query}
          onChange={(ev) => setQuery(ev.target.value)}
          aria-label="Search leads"
        />
        <button className="btn" type="button" onClick={() => void load()} disabled={loading}>
          {loading ? "Refreshing…" : "Refresh"}
        </button>
      </div>

      <section className="card">
        {error ? (
          <p className="state error">Leads API did not answer: {error}</p>
        ) : leads === null ? (
          <p className="state">Loading leads…</p>
        ) : rows.length === 0 ? (
          <p className="empty">{leads.length === 0 ? "No leads yet. New enquiries will appear here as soon as they land." : "No lead matches this search."}</p>
        ) : (
          <div className="table-wrap">
            <table className="leads">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Contact</th>
                  <th>Source</th>
                  <th>Budget</th>
                  <th>Message</th>
                  <th>Received</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((l) => (
                  <tr key={l.id}>
                    <td><Link className="lead-link" href={"/leads/" + l.id} title="Open lead detail"><b>{l.name}</b></Link></td>
                    <td>{l.phone}</td>
                    <td><span className="badge warm">{l.source}</span></td>
                    <td>{inr(l.budget)}</td>
                    <td className="msg">{l.message || "—"}</td>
                    <td title={l.created_at || undefined}>{ago(null, l.created_at) || "—"}</td>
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
