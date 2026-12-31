"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, postJson } from "@/lib/api";
import type { Industry, IntegrationItem } from "@/lib/types";
import { SkeletonRows } from "@/components/Skeleton";

type ConnectorStatus = "Connected" | "Key needed" | "Not configured";

const DEPT_NAMES: Record<string, string> = {
  lead_research: "Lead research", outreach: "Outreach", calling: "Calling", sales: "Sales & CRM", content: "Content",
};

const RECOMMENDED: Record<string, string[]> = {
  "real-estate": ["whatsapp_cloud_api", "wabridge", "gmail", "google_maps_places", "razorpay", "hubspot", "exotel", "vapi"],
  healthcare: ["whatsapp_cloud_api", "gmail", "exotel", "vapi", "google_maps_places", "razorpay", "hubspot"],
  education: ["whatsapp_cloud_api", "gmail", "razorpay", "hubspot", "telegram"],
  manufacturing: ["gmail", "zoho_crm", "hubspot", "razorpay", "sendgrid", "whatsapp_cloud_api"],
  ecommerce: ["whatsapp_cloud_api", "gmail", "sendgrid", "razorpay", "stripe", "meta_graph", "instagram_graph", "hubspot"],
  "marketing-agency": ["instagram_graph", "linkedin", "buffer", "publer", "canva", "heygen", "elevenlabs", "google_maps_places", "serper", "firecrawl", "hubspot"],
  "finance-accounting": ["gmail", "zoho_books", "zoho_crm", "hubspot", "razorpay", "stripe", "whatsapp_cloud_api"],
  hospitality: ["whatsapp_cloud_api", "google_maps_places", "razorpay", "instagram_graph", "gmail", "hubspot"],
  recruitment: ["linkedin", "gmail", "hunter_io", "apollo", "telegram", "whatsapp_cloud_api"],
  "professional-services": ["gmail", "hubspot", "razorpay", "google_maps_places", "zoho_crm", "whatsapp_cloud_api"],
  saas: ["hubspot", "pipedrive", "zoho_crm", "stripe", "razorpay", "resend", "gmail", "apollo", "hunter_io"],
  logistics: ["whatsapp_cloud_api", "gmail", "google_maps_places", "razorpay", "zoho_crm"],
  "automotive-dealership": ["whatsapp_cloud_api", "gmail", "google_maps_places", "razorpay", "hubspot"],
  legal: ["gmail", "zoho_crm", "hubspot", "whatsapp_cloud_api", "razorpay"],
  travel: ["whatsapp_cloud_api", "gmail", "google_maps_places", "razorpay", "stripe", "instagram_graph"],
  construction: ["whatsapp_cloud_api", "gmail", "google_maps_places", "razorpay", "zoho_crm"],
  fmcg: ["whatsapp_cloud_api", "gmail", "sendgrid", "zoho_crm", "hubspot", "razorpay"],
  "media-entertainment": ["instagram_graph", "youtube_data", "linkedin", "buffer", "canva", "heygen", "elevenlabs"],
  agriculture: ["whatsapp_cloud_api", "gmail", "google_maps_places", "razorpay"],
  telecom: ["whatsapp_cloud_api", "gmail", "sendgrid", "razorpay", "hubspot", "zoho_crm"],
  "beauty-wellness": ["whatsapp_cloud_api", "instagram_graph", "google_maps_places", "razorpay", "gmail"],
  insurance: ["whatsapp_cloud_api", "gmail", "zoho_crm", "hubspot", "razorpay", "apollo"],
  retail: ["whatsapp_cloud_api", "instagram_graph", "google_maps_places", "razorpay", "stripe", "gmail"],
  events: ["whatsapp_cloud_api", "gmail", "instagram_graph", "razorpay", "google_maps_places"],
  nonprofit: ["gmail", "whatsapp_cloud_api", "sendgrid", "razorpay"],
  "search-visibility-agency": ["serper", "firecrawl", "google_maps_places", "hubspot", "gmail"],
  "energy-utilities": ["whatsapp_cloud_api", "gmail", "zoho_crm", "razorpay", "hubspot"],
};

type RouteKey = "gemini" | "livekit" | "wabridge";

interface KeyField { id: string; label: string; type: string; placeholder?: string; required?: boolean; }

const KEY_ROUTES: Record<RouteKey, { label: string; endpoint: string; note: string; fields: KeyField[] }> = {
  gemini: {
    label: "Gemini (AI provider)", endpoint: "/api/setup/gemini",
    note: "Gemini key route: POST /api/setup/gemini. Key is validated by Google, written to server .env (0600), never echoed.",
    fields: [{ id: "key", label: "Gemini API key", type: "password", placeholder: "Paste API key", required: true }],
  },
  livekit: {
    label: "LiveKit (calling)", endpoint: "/api/setup/livekit",
    note: "LiveKit key route: POST /api/setup/livekit. Requires wss:// URL, API key and secret.",
    fields: [
      { id: "url", label: "LiveKit URL", type: "text", placeholder: "wss://project.livekit.cloud", required: true },
      { id: "api_key", label: "API key", type: "text", placeholder: "API...", required: true },
      { id: "api_secret", label: "API secret", type: "password", placeholder: "API secret", required: true },
    ],
  },
  wabridge: {
    label: "Wabridge (WhatsApp)", endpoint: "/api/setup/wabridge",
    note: "Wabridge key route: POST /api/setup/wabridge. Requires App Key, Auth Key and Device ID.",
    fields: [
      { id: "app_key", label: "App Key", type: "text", placeholder: "App key", required: true },
      { id: "auth_key", label: "Auth Key", type: "password", placeholder: "Auth key", required: true },
      { id: "device_id", label: "Device ID", type: "text", placeholder: "Device ID", required: true },
      { id: "template_id", label: "Template ID (optional)", type: "text", placeholder: "Optional", required: false },
    ],
  },
};

function statusOf(item: IntegrationItem): ConnectorStatus {
  if (item.connected) return "Connected";
  if (item.implemented) return "Key needed";
  return "Not configured";
}

function statusClass(status: ConnectorStatus): string {
  if (status === "Connected") return "badge ok";
  if (status === "Key needed") return "badge warm";
  return "badge";
}

function errText(reason: unknown): string {
  return reason instanceof Error ? reason.message : String(reason);
}

export default function ConnectorsView() {
  const [items, setItems] = useState<IntegrationItem[] | null>(null);
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [industries, setIndustries] = useState<Industry[]>([]);
  const [industry, setIndustry] = useState("real-estate");
  const [routeKey, setRouteKey] = useState<RouteKey>("gemini");
  const [token, setToken] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [formOk, setFormOk] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const loadCatalog = useCallback(async () => {
    try {
      const data = await api.integrations();
      setItems(Array.isArray(data.integrations) ? data.integrations : []);
      setCatalogError(null);
    } catch (e) {
      setItems(null);
      setCatalogError(errText(e));
    }
  }, []);

  useEffect(() => {
    void loadCatalog();
    const params = new URLSearchParams(window.location.search);
    const t = params.get("t");
    if (t) setToken(t);
    const wanted = params.get("industry");
    void (async () => {
      try {
        const [inds, boot] = await Promise.allSettled([api.industries(), api.bootstrap()]);
        const list = inds.status === "fulfilled" ? inds.value : [];
        setIndustries(list);
        let slug = wanted || "";
        if (!slug && boot.status === "fulfilled" && boot.value.company && boot.value.company.pack_key) {
          slug = String(boot.value.company.pack_key).replace(/_/g, "-");
        }
        if (slug) setIndustry(slug);
      } catch {
        /* options default to Real Estate */
      }
    })();
  }, [loadCatalog]);

  const route = KEY_ROUTES[routeKey];
  const departmentOrder = ["lead_research", "outreach", "calling", "sales", "content", "other"];
  const groups = new Map<string, IntegrationItem[]>();
  for (const item of items || []) {
    const dept = item.department || "other";
    if (!groups.has(dept)) groups.set(dept, []);
    groups.get(dept)!.push(item);
  }
  for (const dept of groups.keys()) if (!departmentOrder.includes(dept)) departmentOrder.push(dept);
  const connected = (items || []).filter((x) => statusOf(x) === "Connected").length;
  const needed = (items || []).filter((x) => statusOf(x) === "Key needed").length;
  const unconfigured = (items || []).filter((x) => statusOf(x) === "Not configured").length;
  const byKey = new Map((items || []).map((x) => [x.key, x]));
  const recKeys = RECOMMENDED[industry] || RECOMMENDED["real-estate"];
  const recommended = recKeys.map((key) => byKey.get(key)).filter((x): x is IntegrationItem => Boolean(x));
  const industryOptions = industries.length ? industries : [{ slug: "real-estate", name: "Real Estate" } as Industry];

  async function submitKey(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);
    setFormOk(null);
    if (!token.trim()) { setFormError("Server setup code is required (from the secure /setup link)."); return; }
    for (const field of route.fields) {
      if (field.required && !String(values[field.id] || "").trim()) { setFormError(field.label + " is required."); return; }
    }
    setSaving(true);
    try {
      const body: Record<string, string> = { token: token.trim() };
      for (const field of route.fields) body[field.id] = String(values[field.id] || "").trim();
      await postJson<{ ok: boolean }>(route.endpoint, body);
      setValues({});
      setToken("");
      setFormOk("Saved on server. Key cleared from this form; connector status will refresh from /api/integrations.");
      await loadCatalog();
    } catch (e) {
      setFormError(errText(e));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <span className="kicker">Settings · Connectors</span>
          <h1>Connectors</h1>
          <p>Status comes from GET /api/integrations. Connected means the server already has the credential; Key needed means an adapter exists but its key is missing; Not configured means no adapter exists yet.</p>
        </div>
        <span className={catalogError ? "pill err" : "pill"}><i />{items ? items.length + " connectors" : catalogError ? "catalog unavailable" : "loading"}</span>
      </div>

      <div className="conn-summary">
        <div className="stat"><span>Connected</span><b>{items ? connected : "—"}</b></div>
        <div className="stat"><span>Key needed</span><b>{items ? needed : "—"}</b></div>
        <div className="stat"><span>Not configured</span><b>{items ? unconfigured : "—"}</b></div>
      </div>

      <section className="card">
        <div className="card-head">
          <div><h3>Connect with API key</h3><p className="state">Posts only to existing server setup routes. The key is cleared after submit and never logged or echoed.</p></div>
          <span className="badge warm">Secure server .env</span>
        </div>
        <form onSubmit={(e) => void submitKey(e)} autoComplete="off">
          <div className="conn-form-row">
            <div className="field">
              <label htmlFor="wnConnRoute">Connector</label>
              <select id="wnConnRoute" value={routeKey} onChange={(e) => { setRouteKey(e.target.value as RouteKey); setValues({}); setFormError(null); setFormOk(null); }}>
                <option value="gemini">Gemini (AI provider)</option>
                <option value="livekit">LiveKit (calling)</option>
                <option value="wabridge">Wabridge (WhatsApp)</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="wnConnToken">Server setup code</label>
              <input id="wnConnToken" type="password" autoComplete="off" placeholder="Code from secure /setup link" value={token} onChange={(e) => setToken(e.target.value)} />
            </div>
          </div>
          {route.fields.map((field) => (
            <div className="field" key={field.id}>
              <label htmlFor={"wnConn_" + field.id}>{field.label}</label>
              <input id={"wnConn_" + field.id} type={field.type} autoComplete="off" placeholder={field.placeholder || ""} value={values[field.id] || ""} onChange={(e) => setValues((v) => ({ ...v, [field.id]: e.target.value }))} />
            </div>
          ))}
          <p className="conn-note">{route.note}</p>
          {formError ? <p className="state error">{formError}</p> : null}
          {formOk ? <div className="conn-form-ok">{formOk}</div> : null}
          <div className="actions" style={{ marginTop: 12 }}>
            <button className="btn primary" type="submit" disabled={saving}>{saving ? "Saving on server…" : "Save key securely"}</button>
          </div>
        </form>
      </section>

      <section className="card">
        <div className="card-head">
          <div><h3>Industry-wise recommended connectors</h3><p className="state">Recommendations are mapped per industry; names and status always come live from the backend catalog.</p></div>
          <label className="field" style={{ minWidth: 210 }}>
            <span>Industry</span>
            <select value={industry} onChange={(e) => setIndustry(e.target.value)}>
              {industryOptions.map((x) => <option key={x.slug} value={x.slug}>{x.name || x.slug}</option>)}
            </select>
          </label>
        </div>
        {catalogError ? <p className="state error">Catalog API did not answer: {catalogError}</p> : recommended.length ? (
          <div className="conn-rec-grid">
            {recommended.map((it) => (
              <div className="conn-rec" key={it.key}>
                <div className="conn-rec-top"><b>{it.name}</b><span className={statusClass(statusOf(it))}>{statusOf(it)}</span></div>
                <p>{DEPT_NAMES[it.department] || it.department} · {it.kind}</p>
              </div>
            ))}
          </div>
        ) : <p className="empty">No recommended connector from the live catalog for this industry.</p>}
      </section>

      <section className="card">
        <div className="card-head">
          <div><h3>All connectors</h3><p className="state">Per-connector status from GET /api/integrations.</p></div>
          <span className="badge">{items ? items.length + " live" : "loading"}</span>
        </div>
        {catalogError ? <p className="state error">Connector catalog did not answer: {catalogError}</p> : items === null ? (
          <p className="state">Loading connector catalog…</p>
        ) : items.length === 0 ? (
          <p className="empty">Catalog is empty in the backend.</p>
        ) : (
          departmentOrder.map((dept) => {
            const arr = groups.get(dept);
            if (!arr || !arr.length) return null;
            return (
              <div key={dept}>
                <h4 className="conn-group-title">{DEPT_NAMES[dept] || dept} · {arr.length}</h4>
                <div className="conn-list">
                  {arr.map((it) => {
                    const st = statusOf(it);
                    return (
                      <div className="conn-item" key={it.department + ":" + it.key} data-status={st}>
                        <div className="conn-item-info">
                          <b>{it.name || it.key}</b>
                          <span>{it.kind} · {it.website || "no website"} · {it.implemented ? "adapter ready" : "no adapter yet"}</span>
                        </div>
                        <span className={statusClass(st)}>{st}</span>
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })
        )}
      </section>
    </div>
  );
}
