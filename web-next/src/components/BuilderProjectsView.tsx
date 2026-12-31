"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { inr } from "@/lib/format";
import type { Lead, Property, Visit } from "@/lib/types";
import { EmptyPanel, ErrorPanel, PendingPanel, SkeletonCards, SkeletonRows } from "@/components/Skeleton";

type LoadState = "loading" | "ok" | "error";

function errText(reason: unknown): string {
  return reason instanceof Error ? reason.message : String(reason);
}

function tomorrowISO(): string {
  const d = new Date();
  d.setDate(d.getDate() + 1);
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return d.getFullYear() + "-" + m + "-" + day;
}

function fmtDateTime(value: unknown): string {
  if (!value) return "—";
  const d = new Date(String(value));
  if (Number.isNaN(d.getTime())) return String(value);
  try {
    return d.toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
  } catch {
    return d.toISOString().slice(0, 16).replace("T", " ");
  }
}

function statusOf(p: Property): string {
  return String(p.status || "active").toLowerCase();
}

export default function BuilderProjectsView() {
  const [properties, setProperties] = useState<Property[]>([]);
  const [leads, setLeads] = useState<Lead[]>([]);
  const [visits, setVisits] = useState<Visit[]>([]);
  const [pState, setPState] = useState<LoadState>("loading");
  const [lState, setLState] = useState<LoadState>("loading");
  const [vState, setVState] = useState<LoadState>("loading");
  const [pError, setPError] = useState("");
  const [lError, setLError] = useState("");
  const [vError, setVError] = useState("");
  const [selectedId, setSelectedId] = useState<number | null>(null);

  const [leadId, setLeadId] = useState("");
  const [propertyId, setPropertyId] = useState("");
  const [slotDate, setSlotDate] = useState(tomorrowISO);
  const [slotTime, setSlotTime] = useState("10:00");
  const [booking, setBooking] = useState(false);
  const [bookError, setBookError] = useState("");
  const [booked, setBooked] = useState<Visit | null>(null);

  const load = useCallback(async () => {
    setPState("loading");
    setLState("loading");
    setVState("loading");
    setPError("");
    setLError("");
    setVError("");
    const [p, l, v] = await Promise.allSettled([api.properties(100), api.leads(100), api.visits(100)]);
    if (p.status === "fulfilled") {
      setProperties(Array.isArray(p.value.properties) ? p.value.properties : []);
      setPState("ok");
    } else {
      setProperties([]);
      setPError(errText(p.reason));
      setPState("error");
    }
    if (l.status === "fulfilled") {
      setLeads(Array.isArray(l.value.leads) ? l.value.leads : []);
      setLState("ok");
    } else {
      setLeads([]);
      setLError(errText(l.reason));
      setLState("error");
    }
    if (v.status === "fulfilled") {
      setVisits(Array.isArray(v.value.visits) ? v.value.visits : []);
      setVState("ok");
    } else {
      setVisits([]);
      setVError(errText(v.reason));
      setVState("error");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (selectedId === null && properties.length) setSelectedId(properties[0].id);
  }, [properties, selectedId]);

  const active = useMemo(() => properties.filter((p) => statusOf(p) === "active"), [properties]);
  const sold = useMemo(() => properties.filter((p) => statusOf(p) === "sold"), [properties]);
  const archived = useMemo(() => properties.filter((p) => statusOf(p) === "archived"), [properties]);
  const activeValue = useMemo(() => active.reduce((sum, p) => sum + (typeof p.price === "number" ? p.price : 0), 0), [active]);
  const selected = useMemo(
    () => properties.find((p) => String(p.id) === String(selectedId)) || properties[0] || null,
    [properties, selectedId]
  );

  const propById = (id: unknown) => properties.find((p) => String(p.id) === String(id));
  const leadById = (id: unknown) => leads.find((l) => String(l.id) === String(id));

  async function refreshVisits() {
    try {
      const data = await api.visits(100);
      setVisits(Array.isArray(data.visits) ? data.visits : []);
      setVState("ok");
      setVError("");
    } catch (e) {
      setVError(errText(e));
      setVState("error");
    }
  }

  async function bookVisit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBookError("");
    setBooked(null);
    if (!leadId || !propertyId || !slotDate || !slotTime) {
      setBookError("Existing lead, active listing, date aur time select karo.");
      return;
    }
    const local = new Date(slotDate + "T" + slotTime + ":00");
    if (Number.isNaN(local.getTime())) {
      setBookError("Date/time valid nahi hai.");
      return;
    }
    setBooking(true);
    try {
      const visit = await api.createVisit({ lead_id: Number(leadId), property_id: Number(propertyId), slot_at: local.toISOString() });
      setBooked(visit);
      await refreshVisits();
    } catch (e) {
      setBookError(errText(e) || "Booking failed");
    } finally {
      setBooking(false);
    }
  }

  const loading = pState === "loading";

  return (
    <div className="page builder-page">
      <div className="page-head">
        <div>
          <span className="kicker">Real Estate · Builder desk</span>
          <h1>Builder projects</h1>
          <p>Live inventory rows from /api/properties and site visits from /api/visits. Builder project, tower, unit and price-sheet APIs are still pending.</p>
        </div>
        <span className={pState === "error" ? "pill err" : "pill"}><i />{pState === "error" ? "API unavailable" : pState === "loading" ? "Loading…" : "Live · " + properties.length + " properties"}</span>
      </div>

      <div className="suite-links" aria-label="Real estate suite links">
        <Link href="/channel-partners">Channel partners</Link>
        <Link href="/rental-management">Rental management</Link>
        <a href="/builder-projects.html">Legacy builder page</a>
      </div>

      <div className="stats">
        <div className="stat"><span className="label">Available properties</span><b>{loading || pState === "error" ? "—" : active.length}</b><small>{pState === "error" ? "API unavailable" : "status = active"}</small></div>
        <div className="stat"><span className="label">Sold</span><b>{loading || pState === "error" ? "—" : sold.length}</b><small>{pState === "error" ? "API unavailable" : "status = sold"}</small></div>
        <div className="stat"><span className="label">Archived / blocked</span><b>{loading || pState === "error" ? "—" : archived.length}</b><small>{pState === "error" ? "API unavailable" : "status = archived"}</small></div>
        <div className="stat"><span className="label">Active inventory value</span><b>{loading || pState === "error" ? "—" : inr(activeValue)}</b><small>{pState === "error" ? "API unavailable" : "sum of live active prices"}</small></div>
      </div>

      <section className="card">
        <div className="card-head">
          <div><h3>Live listings</h3><p className="state">/api/properties?limit=100</p></div>
          {pState === "ok" ? <span className="badge ok">Live API</span> : null}
        </div>
        {pState === "loading" ? <SkeletonCards count={3} label="Loading builder properties" /> : null}
        {pState === "error" ? <ErrorPanel title="Property API did not answer." message={pError} onRetry={() => void load()} /> : null}
        {pState === "ok" && !properties.length ? <EmptyPanel>Abhi koi property backend me nahi hai. Pehle Listings se inventory add karo.</EmptyPanel> : null}
        {pState === "ok" && properties.length > 0 ? (
          <>
            <div className="res-project-row" role="tablist" aria-label="Properties">
              {properties.map((p) => (
                <button key={p.id} type="button" className={"res-project-btn" + (String(p.id) === String(selected?.id) ? " on" : "")} onClick={() => setSelectedId(p.id)}>
                  {p.title || "Property #" + p.id}
                </button>
              ))}
            </div>
            {selected ? (
              <div className="meta-grid">
                <div className="meta-item"><span>Title</span><b>{selected.title || "—"}</b></div>
                <div className="meta-item"><span>Locality</span><b>{[selected.area || selected.locality, selected.city].filter(Boolean).join(", ") || "—"}</b></div>
                <div className="meta-item"><span>Configuration</span><b>{(selected.bhk ?? "—") + " BHK" + (selected.area_sqft ? " · " + selected.area_sqft.toLocaleString("en-IN") + " sq ft" : "")}</b></div>
                <div className="meta-item"><span>Price</span><b>{inr(selected.price)}</b></div>
                <div className="meta-item"><span>Status</span><b><span className={statusOf(selected) === "active" ? "badge ok" : statusOf(selected) === "sold" ? "badge warm" : "badge"}>{statusOf(selected)}</span></b></div>
              </div>
            ) : null}
            <div className="res-booked-list">
              {properties.map((p) => (
                <div className="res-booked" key={p.id}>
                  <div>
                    <b>{p.title || "Property #" + p.id}</b> · {[p.area || p.locality, p.city].filter(Boolean).join(", ")}
                    <span className="res-booked-sub">{p.property_type || "Property"} · {p.bhk ?? "—"} BHK · {inr(p.price)}</span>
                  </div>
                  <span className="badge">{statusOf(p)}</span>
                </div>
              ))}
            </div>
          </>
        ) : null}
      </section>

      <section className="card">
        <div className="card-head">
          <div><h3>Builder project, tower and unit controls</h3><p className="state">No project inventory API exists yet.</p></div>
          <span className="badge warm">Backend pending</span>
        </div>
        <PendingPanel title="Builder projects, towers and units API">
          Backend sirf /api/properties expose karta hai. Project inventory, tower grids, unit-level status aur price sheets disabled rahenge jab tak builder endpoints nahi aate.
        </PendingPanel>
        <div className="pending-grid">
          <PendingPanel title="Tower / unit map">Tower-wise units aur availability ka koi backend record nahi hai. Yahan koi number invent nahi kiya gaya.</PendingPanel>
          <PendingPanel title="Price sheet">Price sheet rows backend se nahi aa rahe; isliye table blank rakhi gayi hai.</PendingPanel>
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <div><h3>Book a site visit</h3><p className="state">POST /api/visits — existing lead, active property, slot_at.</p></div>
          <span className="badge">{vState === "ok" ? visits.length + " visits" : vState === "loading" ? "Loading visits…" : "Visits API unavailable"}</span>
        </div>
        <form className="visit-form" onSubmit={(e) => void bookVisit(e)} noValidate>
          <div className="field">
            <label htmlFor="wnBvLead">Lead</label>
            <select id="wnBvLead" value={leadId} onChange={(e) => setLeadId(e.target.value)} disabled={lState === "loading"}>
              <option value="">{lState === "loading" ? "Leads loading…" : lState === "error" ? "Leads API unavailable" : leads.length ? "Choose a lead" : "No leads in CRM yet"}</option>
              {leads.map((l) => <option key={l.id} value={l.id}>{(l.name || "Lead #" + l.id) + " · " + (l.phone || l.source || "")}</option>)}
            </select>
            {lState === "error" ? <span className="state error">Leads API: {lError}</span> : null}
          </div>
          <div className="field">
            <label htmlFor="wnBvProperty">Active listing</label>
            <select id="wnBvProperty" value={propertyId} onChange={(e) => setPropertyId(e.target.value)} disabled={pState === "loading"}>
              <option value="">{pState === "loading" ? "Properties loading…" : pState === "error" ? "Properties API unavailable" : active.length ? "Choose an active listing" : "No active listing"}</option>
              {active.map((p) => <option key={p.id} value={p.id}>{(p.title || "Property #" + p.id) + " · " + inr(p.price)}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor="wnBvDate">Date</label>
            <input id="wnBvDate" type="date" value={slotDate} onChange={(e) => setSlotDate(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="wnBvTime">Time</label>
            <input id="wnBvTime" type="time" value={slotTime} onChange={(e) => setSlotTime(e.target.value)} />
          </div>
          <div className="actions visit-actions">
            <button className="btn primary" type="submit" disabled={booking || pState !== "ok" || lState !== "ok"}>{booking ? "Booking…" : "Book site visit"}</button>
          </div>
        </form>
        {bookError ? <p className="state error" role="alert">{bookError}</p> : null}
        {booked ? (
          <div className="panel-ok" role="status">
            <b>Site visit booked.</b> {propById(booked.property_id)?.title || "Property"} · {leadById(booked.lead_id)?.name || "Lead"} · {fmtDateTime(booked.slot_at)}
            <div>VISIT-{booked.id} · {booked.status || "scheduled"}</div>
          </div>
        ) : null}
      </section>

      <section className="card">
        <div className="card-head">
          <div><h3>Booked site visits</h3><p className="state">/api/visits?limit=100</p></div>
        </div>
        {vState === "loading" ? <SkeletonRows rows={3} label="Loading site visits" /> : null}
        {vState === "error" ? <ErrorPanel title="Visits API did not answer." message={vError} onRetry={() => void refreshVisits()} /> : null}
        {vState === "ok" && !visits.length ? <EmptyPanel>Abhi koi site visit booked nahi hai. Upar form se real visit create karo.</EmptyPanel> : null}
        {vState === "ok" && visits.length > 0 ? (
          <div className="res-booked-list">
            {visits.map((v) => (
              <div className="res-booked" key={v.id}>
                <div>
                  <b>{propById(v.property_id)?.title || "Property #" + v.property_id}</b> · {leadById(v.lead_id)?.name || "Lead #" + v.lead_id}
                  <span className="res-booked-sub">{fmtDateTime(v.slot_at)}</span>
                </div>
                <span className="badge">VISIT-{v.id} · {v.status || "scheduled"}</span>
              </div>
            ))}
          </div>
        ) : null}
      </section>
    </div>
  );
}
