"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import Link from "next/link";
import { api, ApiError, clearAuthTokens, readAuthToken, saveAuthToken } from "@/lib/api";
import type { ActivationPayload, Industry, OnboardingActivation, OnboardingPreview } from "@/lib/types";
import { initials, titleCase } from "@/lib/format";
import { EmptyPanel, ErrorPanel, SkeletonCards } from "@/components/Skeleton";

const STEPS = ["Industry", "Company", "Create", "Preview"];
const HERO = [
  { title: <>Apni <span>industry</span> chuno</>, sub: "List live /api/industries se aati hai. Industry se aapke departments, agents aur 3D office ka look decide hota hai." },
  { title: <>Sirf <span>company</span> ka naam batao</>, sub: "Bas company ka naam zaroori hai. Brand, WhatsApp, team size aur tools ke liye koi extra field nahi — backend defaults le lega." },
  { title: <>Apni <span>company</span> create karo</>, sub: "Company create karte hi us industry ke departments aur agents seed ho jate hain. Login ya naya account sirf create ke liye chahiye." },
  { title: <>Aapka <span>3D office</span> aur team</>, sub: "Ye aapki chuni hui industry ka office preview hai. Team backend se aa rahi hai; Start Day daba kar aaj ka kaam queue karo." },
];

type LoadState = "loading" | "ok" | "error";
type PreviewState = "idle" | "loading" | "ok" | "error";
type AuthMode = "login" | "register";

const TASKS: Record<string, string> = {
  leads: "Reply to new property enquiries and capture budget, area and BHK.",
  calling: "Call new leads and confirm budget, area and site-visit intent.",
  followup: "Follow up on site visits and nudge warm buyers.",
  crm: "Keep lead records, property matches and visit notes up to date.",
  outreach: "Draft personalised outreach for fresh property matches.",
  content: "Create property highlights and area guides for social.",
};

function errText(reason: unknown): string {
  return reason instanceof Error ? reason.message : String(reason);
}

function authErrorText(e: unknown): string {
  const status = e instanceof ApiError ? e.status : 0;
  const msg = errText(e);
  if (status === 409) return "Ye email pehle se registered hai — login tab use karo.";
  if (status === 401) return "Email ya password galat hai.";
  if (status === 422) return "Email/password ka format check karo.";
  return msg || "Auth request fail hui — dobara try karo.";
}

export default function OnboardingView() {
  const [step, setStep] = useState(0);
  const [industries, setIndustries] = useState<Industry[]>([]);
  const [indState, setIndState] = useState<LoadState>("loading");
  const [indError, setIndError] = useState("");
  const [query, setQuery] = useState("");
  const [industry, setIndustry] = useState<Industry | null>(null);

  const [company, setCompany] = useState("");
  const [companyError, setCompanyError] = useState("");

  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState("");
  const [activation, setActivation] = useState<OnboardingActivation | null>(null);
  const [authVisible, setAuthVisible] = useState(false);
  const [authMode, setAuthMode] = useState<AuthMode>("register");
  const [authEmail, setAuthEmail] = useState("");
  const [authPassword, setAuthPassword] = useState("");
  const [authName, setAuthName] = useState("");
  const [authBusy, setAuthBusy] = useState(false);
  const [authError, setAuthError] = useState("");

  const [preview, setPreview] = useState<OnboardingPreview | null>(null);
  const [previewState, setPreviewState] = useState<PreviewState>("idle");
  const [previewError, setPreviewError] = useState("");
  const [starting, setStarting] = useState(false);
  const [startNote, setStartNote] = useState("");
  const [startError, setStartError] = useState("");

  const loadIndustries = useCallback(async () => {
    setIndState("loading");
    setIndError("");
    try {
      const rows = await api.industries();
      const list = rows.filter((row) => row && row.slug).slice().sort((a, b) => String(a.name || a.slug).localeCompare(String(b.name || b.slug)));
      setIndustries(list);
      setIndState("ok");
      try {
        const params = new URLSearchParams(window.location.search);
        const wanted = params.get("pack") || params.get("industry") || "";
        if (wanted) {
          const found = list.find((row) => row.slug === wanted || row.pack_key === wanted);
          if (found) setIndustry((prev) => prev || found);
        }
      } catch {
        /* no query string */
      }
    } catch (e) {
      setIndustries([]);
      setIndError(errText(e));
      setIndState("error");
    }
  }, []);

  useEffect(() => {
    void loadIndustries();
  }, [loadIndustries]);

  const loadPreview = useCallback(async (slug: string) => {
    setPreviewState("loading");
    setPreviewError("");
    try {
      const data = await api.onboardingPreview(slug, []);
      setPreview(data);
      setPreviewState("ok");
    } catch (e) {
      setPreview(null);
      setPreviewError(errText(e));
      setPreviewState("error");
    }
  }, []);

  useEffect(() => {
    if (step === 3 && industry && previewState === "idle") void loadPreview(industry.slug);
  }, [step, industry, previewState, loadPreview]);

  const filteredIndustries = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return industries;
    return industries.filter((it) => [it.name, it.slug, it.summary || ""].some((v) => String(v).toLowerCase().includes(q)));
  }, [industries, query]);

  function activateCompany() {
    if (!industry) {
      setCreateError("Pehle industry select karo.");
      return Promise.resolve();
    }
    if (company.trim().length < 2) {
      setCreateError("Company ka naam kam se kam 2 letters ka hona chahiye.");
      return Promise.resolve();
    }
    setCreating(true);
    setCreateError("");
    const payload: ActivationPayload = {
      pack_key: industry.pack_key || industry.slug,
      industry: industry.slug,
      organization_name: company.trim(),
      brand_name: company.trim(),
      whatsapp_number: null,
      category: "",
      activities: [],
      tools: [],
      team_size: 1,
      defaults_used: { brand: true, category: true, activities: true, tools: true, team_size: true },
    };
    return api.activateOnboarding(payload).then((data) => {
      if (data && (data.status === "activated" || data.status === "already_active")) {
        setActivation(data);
        setAuthVisible(false);
        setAuthError("");
        setPreview(null);
        setPreviewState("idle");
        setStep(3);
        void loadPreview(industry.slug);
        return;
      }
      setCreateError("Activation response samajh nahi aaya — dobara try karo.");
    }).catch((e) => {
      if (e instanceof ApiError && e.status === 401) {
        clearAuthTokens();
        setAuthVisible(true);
        setAuthMode("register");
        setCreateError("Company create karne ke liye pehle login karo ya naya account banao.");
        return;
      }
      setCreateError(errText(e) || "Company create nahi ho payi — dobara try karo.");
    }).finally(() => setCreating(false));
  }

  async function handleCreateClick() {
    setCreateError("");
    if (!industry) return;
    const token = await readAuthToken();
    if (!token) {
      setAuthVisible(true);
      setAuthMode("register");
      setCreateError("Company create karne ke liye account banao ya login karo.");
      return;
    }
    await activateCompany();
  }

  async function handleAuthSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!industry) return;
    setAuthError("");
    if (!authEmail.trim() || !authPassword) {
      setAuthError("Email aur password dono chahiye.");
      return;
    }
    setAuthBusy(true);
    try {
      if (authMode === "register") {
        const res = await api.register({ email: authEmail.trim(), password: authPassword, name: authName.trim(), company: company.trim(), industry: industry.slug });
        if (!res || !res.token) throw new Error("Register response me token nahi aaya.");
        saveAuthToken(res.token);
      } else {
        const res = await api.login({ email: authEmail.trim(), password: authPassword });
        if (!res || !res.token) throw new Error("Login response me token nahi aaya.");
        saveAuthToken(res.token);
      }
      await activateCompany();
    } catch (e) {
      setAuthError(authErrorText(e));
    } finally {
      setAuthBusy(false);
    }
  }

  function nextFromIndustry() {
    if (!industry) return;
    setStep(1);
  }

  function nextFromCompany() {
    const name = company.trim();
    if (name.length < 2) {
      setCompanyError("Company ka naam kam se kam 2 letters ka hona chahiye.");
      return;
    }
    setCompanyError("");
    setStep(2);
  }

  const previewDepartments = preview && Array.isArray(preview.departments) ? preview.departments : [];
  const teams = useMemo(() => {
    if (activation && Array.isArray(activation.departments) && activation.departments.length) {
      return activation.departments.map((d) => ({ key: d.key, name: d.name || titleCase(d.key), agents: d.agents, names: Array.isArray(d.agent_names) ? d.agent_names : [] }));
    }
    return previewDepartments.map((d) => ({
      key: d.slug || d.name || "department",
      name: d.name || titleCase(d.slug || ""),
      agents: d.headcount_hint || 0,
      names: Array.isArray(d.roles) ? d.roles.map((r) => r.title || r.slug || "").filter(Boolean) : [],
    }));
  }, [activation, previewDepartments]);

  async function startDay() {
    setStartError("");
    setStartNote("");
    if (!teams.length) {
      setStartError("Koi department preview nahi mila — Start Day ke liye team zaroori hai.");
      return;
    }
    setStarting(true);
    const results = await Promise.allSettled(
      teams.map((team) => api.dispatch(team.key, TASKS[team.key] || ("Start today's work for " + team.name)))
    );
    const queued: string[] = [];
    const failed: string[] = [];
    results.forEach((res, i) => {
      const team = teams[i];
      if (res.status === "fulfilled") queued.push(team.name + " #" + res.value.run_id);
      else failed.push(team.name + ": " + errText(res.reason));
    });
    if (queued.length) setStartNote("Start Day queued: " + queued.join(", ") + (failed.length ? " · not queued: " + failed.join("; ") : ""));
    if (failed.length) setStartError((queued.length ? "Kuch departments queue nahi hue: " : "Start Day fail hua: ") + failed.join("; "));
    setStarting(false);
  }

  const progress = ((step + 1) / STEPS.length) * 100;
  const hero = HERO[step];
  const industryName = industry ? industry.name || titleCase(industry.slug) : "";

  return (
    <div className="page ob-app">
      <Link className="ob-backlink" href="/industries">← Industries</Link>
      <div className="ob-top">
        <div className="ob-kick">Onboarding <span className="ob-sep" aria-hidden="true" /> Step {step + 1} of {STEPS.length}</div>
        <div className="ob-hero"><h1>{hero.title}</h1><p>{hero.sub}</p></div>
        <div className="ob-bar" role="progressbar" aria-valuemin={1} aria-valuemax={STEPS.length} aria-valuenow={step + 1} aria-label="Onboarding progress"><i style={{ width: progress + "%" }} /></div>
        <ol className="ob-steps" aria-label="Onboarding steps">
          {STEPS.map((label, i) => {
            const on = i === step;
            const seen = i < step;
            return (
              <li key={label} className={on ? "on" : seen ? "seen" : undefined}>
                <button type="button" aria-current={on ? "step" : undefined} disabled={!seen} onClick={() => { if (seen) setStep(i); }}>
                  <i>{seen ? "✓" : i + 1}</i><span>{label}</span>
                </button>
              </li>
            );
          })}
        </ol>
      </div>

      <div className="ob-main">
        {step === 0 ? (
          <section className="ob-panel" aria-label="Industry select">
            <label className="ob-search" htmlFor="wnIndSearch">
              <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="M20 20l-3.5-3.5" /></svg>
              <input id="wnIndSearch" type="search" placeholder="Industry dhundo — jaise real estate, clinic, retail" autoComplete="off" aria-label="Search industry" value={query} onChange={(e) => setQuery(e.target.value)} />
            </label>
            {indState === "loading" ? <SkeletonCards count={6} label="Loading industries" /> : null}
            {indState === "error" ? <ErrorPanel title="Industry list load nahi hui." message={indError} onRetry={() => void loadIndustries()} /> : null}
            {indState === "ok" && industries.length === 0 ? <EmptyPanel>Backend se /api/industries khaali aaya.</EmptyPanel> : null}
            {indState === "ok" && industries.length > 0 && filteredIndustries.length === 0 ? <EmptyPanel>Is search se koi industry match nahi hui.</EmptyPanel> : null}
            {indState === "ok" && filteredIndustries.length > 0 ? (
              <>
                <div className="ind-meta"><span>{filteredIndustries.length} industries</span><span>Tap karke select karo</span></div>
                <div className="ind-grid">
                  {filteredIndustries.map((it) => {
                    const name = it.name || titleCase(it.slug);
                    const on = industry?.slug === it.slug;
                    return (
                      <button type="button" key={it.slug} className={"ind-card" + (on ? " on" : "")} aria-pressed={on} onClick={() => setIndustry(it)}>
                        <span className="ind-ini" aria-hidden="true">{initials(name)}</span>
                        <h3>{name}</h3>
                        <p>{it.summary || "Apna AI office aur live team."}</p>
                        <span className="ind-tick" aria-hidden="true">✓</span>
                      </button>
                    );
                  })}
                </div>
              </>
            ) : null}
          </section>
        ) : null}

        {step === 1 ? (
          <section className="ob-panel" aria-label="Company name">
            <div className="ob-pv-ind">
              <span className="ind-ini" aria-hidden="true">{initials(industryName)}</span>
              <div><h2>{industryName}</h2><p>Industry selected hai. Sirf company ka naam chahiye.</p></div>
            </div>
            <div className="ob-field">
              <label className="ob-label" htmlFor="wnCompany"><span>Company name</span><span className="ob-req">Zaroori</span></label>
              <input
                className="ob-input"
                id="wnCompany"
                name="company"
                type="text"
                maxLength={120}
                autoComplete="organization"
                placeholder="Jaise: Sharma Estate Agency"
                value={company}
                onChange={(e) => { setCompany(e.target.value); if (companyError) setCompanyError(""); }}
                onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); nextFromCompany(); } }}
                aria-required="true"
                aria-invalid={Boolean(companyError)}
                aria-describedby="wnCompanyHint"
              />
              {companyError ? <div className="ob-hint ob-err" id="wnCompanyError" role="alert">{companyError}</div> : null}
              <div className="ob-hint" id="wnCompanyHint">Kam se kam 2 letters. Baaki sab optional details backend default se aa jayengi.</div>
            </div>
          </section>
        ) : null}

        {step === 2 ? (
          <section className="ob-panel" aria-label="Company create">
            <div className="ob-summary-card">
              <div><span>Industry</span><b>{industryName}</b></div>
              <div><span>Company</span><b>{company.trim() || "—"}</b></div>
            </div>
            {activation ? (
              <div className="ob-alert ok" role="status">
                <span className="ob-alert-ic" aria-hidden="true">✓</span>
                <div><b>{activation.status === "already_active" ? "Company pehle se active hai" : "Company create ho gayi!"}</b><div>{activation.agents_total} agents · {activation.departments_seeded} departments · pack {activation.pack_key}</div></div>
              </div>
            ) : creating ? (
              <div className="ob-state"><span className="spinner" aria-hidden="true" /><span>Company create ho rahi hai… backend departments aur agents seed kar raha hai.</span></div>
            ) : (
              <>
                {createError ? <div className="ob-alert" role="alert"><span className="ob-alert-ic" aria-hidden="true">!</span><div>{createError}</div></div> : null}
                {!authVisible ? (
                  <div className="ob-create-box">
                    <p>Company create karte hi us industry ke departments aur AI agents aapke office me aa jayenge.</p>
                    <div className="actions">
                      <button className="ob-btn primary" type="button" onClick={() => void handleCreateClick()}>Create company →</button>
                      <button className="ob-btn ghost" type="button" onClick={() => { setAuthVisible(true); setAuthMode("login"); }}>Already have account?</button>
                    </div>
                  </div>
                ) : (
                  <div className="ob-auth-panel">
                    <div className="ob-auth-tabs" role="tablist" aria-label="Auth mode">
                      <button type="button" className={authMode === "register" ? "on" : ""} onClick={() => { setAuthMode("register"); setAuthError(""); }}>Naya account</button>
                      <button type="button" className={authMode === "login" ? "on" : ""} onClick={() => { setAuthMode("login"); setAuthError(""); }}>Login</button>
                    </div>
                    <form onSubmit={(e) => void handleAuthSubmit(e)} noValidate>
                      <div className="ob-field">
                        <label className="ob-label" htmlFor="wnAuthEmail"><span>Email</span><span className="ob-req">Zaroori</span></label>
                        <input className="ob-input" id="wnAuthEmail" type="email" autoComplete="username" placeholder="aap@company.com" value={authEmail} onChange={(e) => setAuthEmail(e.target.value)} />
                      </div>
                      <div className="ob-field">
                        <label className="ob-label" htmlFor="wnAuthPassword"><span>Password</span><span className="ob-req">Zaroori</span></label>
                        <input className="ob-input" id="wnAuthPassword" type="password" autoComplete={authMode === "register" ? "new-password" : "current-password"} placeholder={authMode === "register" ? "Naya password" : "Aapka password"} value={authPassword} onChange={(e) => setAuthPassword(e.target.value)} />
                      </div>
                      {authMode === "register" ? (
                        <div className="ob-field">
                          <label className="ob-label" htmlFor="wnAuthName"><span>Aapka naam</span><span className="ob-opt">Optional</span></label>
                          <input className="ob-input" id="wnAuthName" type="text" autoComplete="name" placeholder="Aapka naam" value={authName} onChange={(e) => setAuthName(e.target.value)} />
                        </div>
                      ) : null}
                      {authError ? <div className="ob-alert" role="alert"><span className="ob-alert-ic" aria-hidden="true">!</span><div>{authError}</div></div> : null}
                      <div className="actions">
                        <button className="ob-btn primary" type="submit" disabled={authBusy || creating}>{authBusy || creating ? "Company create ho rahi hai…" : authMode === "register" ? "Account banao aur company create karo" : "Login aur company create karo"}</button>
                        <button className="ob-btn ghost" type="button" onClick={() => setAuthVisible(false)} disabled={authBusy}>Cancel</button>
                      </div>
                    </form>
                  </div>
                )}
              </>
            )}
          </section>
        ) : null}

        {step === 3 ? (
          <div className="ob-preview">
            <div className="ob-office-stage">
              <img className="ob-office-img" src="/assets/real-estate-office-3d.jpg" alt={(industryName || "Industry") + " 3D office preview"} />
              <div className="ob-office-shade" aria-hidden="true" />
              <div className="ob-office-top"><span>3D office preview</span><b>{industryName}</b></div>
              <div className="ob-office-team" aria-label="Office team hotspots">
                {teams.slice(0, 6).map((team) => (
                  <div className="ob-office-hot" key={team.key}>
                    <b>{team.name}</b><span>{team.agents ? team.agents + " agents" : "team"}</span>
                  </div>
                ))}
              </div>
            </div>

            <section className="ob-sec" aria-labelledby="wnTeamHead">
              <div className="ob-sec-head"><h2 id="wnTeamHead">Team preview</h2><span>{activation ? activation.agents_total + " live agents seeded" : "backend preview"}</span></div>
              {previewState === "loading" ? <SkeletonCards count={4} label="Loading team preview" /> : null}
              {previewState === "error" ? (
                <ErrorPanel title="Preview API did not answer." message={previewError} onRetry={() => { if (industry) void loadPreview(industry.slug); }} />
              ) : null}
              {previewState === "ok" && teams.length === 0 ? <EmptyPanel>Is industry ke liye backend preview me koi department nahi aaya.</EmptyPanel> : null}
              {teams.length > 0 && previewState !== "loading" ? (
                <div className="ob-team-grid">
                  {teams.map((team) => (
                    <div className="ob-team-card" key={team.key}>
                      <div className="ob-team-head"><b>{team.name}</b><span>{team.agents ? team.agents + " agents" : "—"}</span></div>
                      {team.names.length ? <p>{team.names.join(" · ")}</p> : <p className="ob-team-empty">Agent names backend se abhi nahi aaye.</p>}
                    </div>
                  ))}
                </div>
              ) : null}
            </section>

            {startNote ? <div className="ob-alert ok" role="status"><span className="ob-alert-ic" aria-hidden="true">✓</span><div><b>Start Day queued.</b><div>{startNote}</div></div></div> : null}
            {startError ? <div className="ob-alert" role="alert"><span className="ob-alert-ic" aria-hidden="true">!</span><div>{startError}</div></div> : null}
            {startNote && !starting ? <p className="ob-foot"><Link href="/">Open live office →</Link></p> : null}
          </div>
        ) : null}
      </div>

      <div className="ob-nav" aria-label="Step actions">
        {step === 0 ? (
          <button type="button" className="ob-btn primary" disabled={!industry} onClick={nextFromIndustry}>Aage badho →</button>
        ) : null}
        {step === 1 ? (
          <>
            <button type="button" className="ob-btn ghost" onClick={() => setStep(0)}>← Peeche</button>
            <button type="button" className="ob-btn primary" disabled={company.trim().length < 2} onClick={nextFromCompany}>Aage badho →</button>
          </>
        ) : null}
        {step === 2 ? (
          <>
            <button type="button" className="ob-btn ghost" disabled={creating || authBusy} onClick={() => setStep(1)}>← Peeche</button>
            {activation ? <button type="button" className="ob-btn primary" onClick={() => setStep(3)}>3D office dekho →</button> : null}
          </>
        ) : null}
        {step === 3 ? (
          <>
            <button type="button" className="ob-btn ghost" disabled={starting} onClick={() => setStep(2)}>← Peeche</button>
            <button type="button" className="ob-btn primary" disabled={starting || previewState === "loading"} onClick={() => void startDay()}>{starting ? "Start Day chal raha hai…" : "Start Day"}</button>
          </>
        ) : null}
      </div>
      <p className="ob-foot">Industry list live <b>/api/industries</b> se, preview <b>/api/onboarding/preview</b> se, company create <b>/api/tenants/me/onboarding/activate</b> se, aur Start Day <b>/api/company/workforce/dispatch</b> se chalta hai.</p>
    </div>
  );
}
