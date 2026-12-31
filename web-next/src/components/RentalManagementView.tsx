"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { inr } from "@/lib/format";
import type { Property } from "@/lib/types";
import { EmptyPanel, ErrorPanel, PendingPanel, SkeletonRows } from "@/components/Skeleton";

type LoadState = "loading" | "ok" | "error";

function errText(reason: unknown): string {
  return reason instanceof Error ? reason.message : String(reason);
}

function statusOf(p: Property): string {
  return String(p.status || "active").toLowerCase();
}

function isRental(p: Property): boolean {
  return /rent|lease|rental/i.test([p.property_type, p.title, p.description].filter(Boolean).join(" "));
}

export default function RentalManagementView() {
  const [properties, setProperties] = useState<Property[]>([]);
  const [state, setState] = useState<LoadState>("loading");
  const [error, setError] = useState("");
  const [onlyRentals, setOnlyRentals] = useState(false);

  const load = useCallback(async () => {
    setState("loading");
    setError("");
    try {
      const data = await api.properties(100);
      setProperties(Array.isArray(data.properties) ? data.properties : []);
      setState("ok");
    } catch (e) {
      setProperties([]);
      setError(errText(e));
      setState("error");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const rows = useMemo(() => (onlyRentals ? properties.filter(isRental) : properties), [properties, onlyRentals]);

  return (
    <div className="page rental-page">
      <div className="page-head">
        <div>
          <span className="kicker">Real Estate · Rental desk</span>
          <h1>Rental management</h1>
          <p>Live property rows from /api/properties. Tenant verification, rent ledger and maintenance ticket APIs are backend pending — no sample tenants, rents or tickets.</p>
        </div>
        <span className={state === "error" ? "pill err" : "pill"}><i />{state === "error" ? "Property API unavailable" : state === "loading" ? "Loading…" : "Live · " + properties.length + " properties"}</span>
      </div>

      <div className="suite-links" aria-label="Real estate suite links">
        <Link href="/builder-projects">Builder projects</Link>
        <Link href="/channel-partners">Channel partners</Link>
        <a href="/rental-management.html">Legacy rentals page</a>
      </div>

      <div className="stats">
        <div className="stat"><span className="label">Occupancy</span><b>—</b><small>Tenant API pending</small></div>
        <div className="stat"><span className="label">Rent collected</span><b>—</b><small>Rent ledger pending</small></div>
        <div className="stat"><span className="label">Pending rent</span><b>—</b><small>Rent ledger pending</small></div>
        <div className="stat"><span className="label">Open tickets</span><b>—</b><small>Ticket API pending</small></div>
      </div>

      <section className="card">
        <div className="card-head">
          <div><h3>Properties</h3><p className="state">Live /api/properties?limit=100 rows; rental keyword only filters display, it is not a backend field.</p></div>
          <span className="badge ok">Live API</span>
        </div>
        <div className="actions" role="group" aria-label="Property filter">
          <button type="button" className={onlyRentals ? "btn ghost small" : "btn primary small"} onClick={() => setOnlyRentals(false)}>All properties</button>
          <button type="button" className={onlyRentals ? "btn primary small" : "btn ghost small"} onClick={() => setOnlyRentals(true)}>Rental keyword only</button>
        </div>
        {state === "loading" ? <SkeletonRows rows={5} label="Loading rental properties" /> : null}
        {state === "error" ? <ErrorPanel title="Property API did not answer." message={error} onRetry={() => void load()} /> : null}
        {state === "ok" && properties.length === 0 ? <EmptyPanel>Abhi backend me koi property nahi hai.</EmptyPanel> : null}
        {state === "ok" && properties.length > 0 && rows.length === 0 ? <EmptyPanel>Is filter se koi rental keyword wali property nahi mili.</EmptyPanel> : null}
        {state === "ok" && rows.length > 0 ? (
          <div className="res-booked-list">
            {rows.map((p) => (
              <div className="res-booked" key={p.id}>
                <div>
                  <b>{p.title || "Property #" + p.id}</b> · {[p.area || p.locality, p.city].filter(Boolean).join(", ")}
                  <span className="res-booked-sub">{p.property_type || "Property"} · {p.bhk ?? "—"} BHK · {inr(p.price)}{isRental(p) ? " · rental keyword" : ""}</span>
                </div>
                <span className={statusOf(p) === "active" ? "badge ok" : statusOf(p) === "sold" ? "badge warm" : "badge"}>{statusOf(p)}</span>
              </div>
            ))}
          </div>
        ) : null}
      </section>

      <div className="pending-cards">
        <section className="card">
          <div className="card-head">
            <div><h3>Tenant verification</h3><p className="state">No tenant records or documents exist yet.</p></div>
            <span className="badge warm">Backend pending</span>
          </div>
          <PendingPanel title="Tenant verification API pending">Tenant records, documents aur verification scores backend me nahi hain. Yahan sample tenants nahi dikhaye jayenge.</PendingPanel>
        </section>

        <section className="card">
          <div className="card-head">
            <div><h3>Rent ledger</h3><p className="state">No rent schedule, payment status or reminder endpoint exists yet.</p></div>
            <span className="badge warm">Backend pending</span>
          </div>
          <PendingPanel title="Rent ledger API pending">Rent amounts, due dates aur payment reminders backend ledger ke bina calculate nahi kiye jayenge.</PendingPanel>
        </section>

        <section className="card">
          <div className="card-head">
            <div><h3>Maintenance tickets</h3><p className="state">No ticket create/list/update endpoint exists yet.</p></div>
            <span className="badge warm">Backend pending</span>
          </div>
          <PendingPanel title="Maintenance ticket API pending">Tickets ab device par save nahi hote; backend route aane tak koi ticket create ya list nahi hogi.</PendingPanel>
        </section>
      </div>
    </div>
  );
}
