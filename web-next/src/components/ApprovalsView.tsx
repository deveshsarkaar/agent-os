"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { PendingApproval } from "@/lib/types";
import { titleCase } from "@/lib/format";

function errText(reason: unknown): string {
  if (reason instanceof Error) return reason.message;
  return String(reason);
}

function dedupe(rows: PendingApproval[]): PendingApproval[] {
  const seen = new Set<string>();
  const out: PendingApproval[] = [];
  for (const row of rows) {
    const key = row.thread_id || String(row.run_id);
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(row);
  }
  return out;
}

export default function ApprovalsView() {
  const [pending, setPending] = useState<PendingApproval[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<Record<string, boolean>>({});
  const [notes, setNotes] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    try {
      const data = await api.bootstrap();
      setPending(dedupe(data.pending || []));
      setError(null);
    } catch (e) {
      setError(errText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function decide(row: PendingApproval, decision: "approve" | "reject") {
    const key = row.thread_id || String(row.run_id);
    setBusy((b) => ({ ...b, [key]: true }));
    setNotes((n) => ({ ...n, [key]: "" }));
    try {
      await api.decidePending(row.thread_id, decision);
      setNotes((n) => ({ ...n, [key]: decision === "approve" ? "Approved." : "Rejected." }));
      await load();
    } catch (e) {
      setNotes((n) => ({ ...n, [key]: "Could not update: " + errText(e) }));
    } finally {
      setBusy((b) => ({ ...b, [key]: false }));
    }
  }

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <span className="kicker">Your decision</span>
          <h1>Approvals</h1>
          <p>Work that is waiting for a human before anything is sent. Approve or reject — the backend records who decided.</p>
        </div>
        <span className="pill"><i />{pending ? pending.length + " pending" : "loading"}</span>
      </div>

      <section className="card">
        {error ? (
          <p className="state error">Approvals API did not answer: {error}</p>
        ) : pending === null ? (
          <p className="state">Loading pending approvals…</p>
        ) : pending.length === 0 ? (
          <p className="empty">Nothing waiting for your decision.</p>
        ) : (
          pending.map((p) => {
            const key = p.thread_id || String(p.run_id);
            const lead = p.leads || {};
            const heading = lead.name || lead.company || "Lead";
            const body = lead.message || lead.interest || "Outreach message awaiting approval";
            const note = notes[key] || "";
            const done = note === "Approved." || note === "Rejected.";
            return (
              <div className={"approval" + (done ? " done" : "")} key={key}>
                <div className="card-head" style={{ marginBottom: 0 }}>
                  <h3>{heading}</h3>
                  <span className="badge">{lead.channel ? titleCase(lead.channel) : "Outreach"}</span>
                </div>
                <p>{body}{lead.phone ? " · " + lead.phone : ""} · run #{p.run_id}</p>
                <div className="actions">
                  <button className="btn primary small" type="button" disabled={Boolean(busy[key])} onClick={() => void decide(p, "approve")}>
                    Approve
                  </button>
                  <button className="btn ghost small" type="button" disabled={Boolean(busy[key])} onClick={() => void decide(p, "reject")}>
                    Reject
                  </button>
                  {note ? <span className={done ? "state ok" : "state error"}>{note}</span> : null}
                </div>
              </div>
            );
          })
        )}
      </section>
    </div>
  );
}
