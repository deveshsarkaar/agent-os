"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import type { ReactNode } from "react";
import { api, ApiError, clearAuthTokens, readAuthToken, saveAuthToken } from "@/lib/api";
import type { ActivationPayload, Industry, OnboardingActivation, OnboardingPreview } from "@/lib/types";

const STEPS = ["Industry", "Business", "Kaam", "Team", "Preview"];
const ACTIVATION_GENERIC_ERROR = "Activation request fail hui \u2014 aapki details save nahi hui. Dobara try karo.";

const HERO: Array<{ title: ReactNode; sub: string }> = [
  { title: <>Apni <span>industry</span> chuno</>, sub: "Isi se aapke departments, agents aur office ka look decide hota hai. List live backend se aa rahi hai." },
  { title: <>Apne business ka <span>naam</span> batao</>, sub: "Sirf organisation ya company ka naam zaroori hai. Brand aur WhatsApp number optional hain, khaali chhod sakte ho." },
  { title: <>Aapka <span>kaam</span> kaisa hai?</>, sub: "Category aur activities optional hain. Skip karoge to industry ka default category aur sabhi standard activities use honge." },
  { title: <>Aapki <span>team</span> aur tools</>, sub: "Kitne log hain aur kaunse tools use karte hain, dono optional. Skip par team size 1 aur koi tool nahi maan liya jayega." },
  { title: <>Aapka AI office <span>preview</span></>, sub: "Ye wahi hai jo aapne chuna. Neeche is industry ke standard departments bhi hain, jo backend preview se aa rahe hain." },
];

type DeptState = {
  slug: string;
  status: "loading" | "ok" | "error";
  data: OnboardingPreview | null;
  error: string;
} | null;

type AuthMode = "login" | "register";

interface AuthSession {
  email: string;
  name: string;
  tenantId: number | null;
}

interface AuthState {
  visible: boolean;
  mode: AuthMode;
  email: string;
  password: string;
  name: string;
  company: string;
  busy: boolean;
  error: string;
  session: AuthSession | null;
}

interface WizardState {
  step: number;
  maxStep: number;
  industries: Industry[];
  industriesStatus: "loading" | "ready" | "error";
  industriesError: string;
  query: string;
  industry: Industry | null;
  packPreset: string;
  otherName: string;
  company: string;
  brand: string;
  whatsapp: string;
  category: string;
  categoryEdited: boolean;
  activities: string;
  teamSize: string;
  tools: string;
  dept: DeptState;
  activating: boolean;
  notice: string;
  activation: OnboardingActivation | null;
  auth: AuthState;
}

const INITIAL: WizardState = {
  step: 0,
  maxStep: 0,
  industries: [],
  industriesStatus: "loading",
  industriesError: "",
  query: "",
  industry: null,
  packPreset: "",
  otherName: "",
  company: "",
  brand: "",
  whatsapp: "",
  category: "",
  categoryEdited: false,
  activities: "",
  teamSize: "1",
  tools: "",
  dept: null,
  activating: false,
  notice: "",
  activation: null,
  auth: {
    visible: false,
    mode: "login",
    email: "",
    password: "",
    name: "",
    company: "",
    busy: false,
    error: "",
    session: null,
  },
};

function errText(reason: unknown): string {
  return reason instanceof Error ? reason.message : String(reason || "Network error");
}

function activationErrorMessage(status: number, detail: string): string {
  const low = normalizeSpace(detail).toLowerCase();
  if (status === 401) return "Activate karne ke liye pehle login karo \u2014 aapki details save nahi hui.";
  if (status === 403) {
    if (low.includes("demo tenant")) return "Demo tenant activate nahi ho sakta \u2014 apna real account banao. Aapki details save nahi hui.";
    if (low.includes("another tenant")) return "Ye activation aapke account ke liye nahi hai \u2014 aapki details save nahi hui.";
    return "Aapko ye office activate karne ki permission nahi hai \u2014 aapki details save nahi hui.";
  }
  if (status === 404) {
    if (low.includes("unknown pack")) return "Chuni hui industry backend me nahi mili \u2014 Peeche jaake doosri industry chuno aur dobara try karo. Aapki details save nahi hui.";
    return "Activation ke liye zaroori record nahi mila \u2014 aapki details save nahi hui. Dobara try karo.";
  }
  if (status === 422) {
    if (low.includes("whatsapp")) return "WhatsApp number sahi format me daalo (jaise +91 98765 43210) \u2014 aapki details save nahi hui.";
    if (low.includes("organization_name") || low.includes("at least 1 character") || low.includes("at least 2 characters")) return "Company/organisation ka naam zaroori hai \u2014 aapki details save nahi hui.";
    if (low.includes("team_size") || low.includes("broker_count") || low.includes("greater than or equal to 1")) return "Team size 1 se kam nahi ho sakta \u2014 aapki details save nahi hui.";
    if (low.includes("pack") || low.includes("industry")) return "Chuni hui industry backend me nahi mili \u2014 Peeche jaake doosri industry chuno aur dobara try karo.";
    return "Kuch details backend validation me pass nahi hui" + (detail ? " (" + detail + ")" : "") + " \u2014 aapki details save nahi hui.";
  }
  return ACTIVATION_GENERIC_ERROR;
}

function authErrorMessage(status: number, detail: string, mode: AuthMode): string {
  const low = normalizeSpace(detail).toLowerCase();
  if (mode === "login") {
    if (status === 401) return "Email ya password galat.";
    if (status === 422) return "Email ya password sahi format me daalo.";
    return "Login nahi ho paya — internet check karke dobara try karo.";
  }
  if (status === 409) return "Ye email pehle se registered hai — login karo.";
  if (status === 400) {
    if (low.includes("unknown industry")) return "Chuni hui industry register ke liye valid nahi — Peeche jaake listed industry chuno.";
    return "Register request valid nahi hai — details check karo.";
  }
  if (status === 422) return "Register details validation me pass nahi hui — email, password aur company check karo.";
  return "Account nahi ban paya — internet check karke dobara try karo.";
}

function activationSummary(res: OnboardingActivation): string {
  const name = normalizeSpace((res.tenant && res.tenant.name) || res.name || "") || "Aapka office";
  const packName = (res.pack && (res.pack.name || res.pack.key)) || res.pack_key || "";
  const depts = typeof res.departments_seeded === "number" ? res.departments_seeded : Array.isArray(res.departments) ? res.departments.length : 0;
  const agents = typeof res.agents_seeded === "number" ? res.agents_seeded : 0;
  const total = typeof res.agents_total === "number" ? res.agents_total : agents;
  const label = name + (packName ? " \u00b7 " + packName : "");
  if (res.status === "already_active") return label + " pehle se active hai. Koi naya agent duplicate nahi hua; total " + total + " agents hain.";
  return label + " activate ho gaya \u2014 " + depts + " departments aur " + agents + " agents ready. Total " + total + " agents.";
}

function normalizeSpace(value: string): string {
  return String(value || "").replace(/\s+/g, " ").trim();
}

function initials(name: string): string {
  const parts = String(name || "").trim().split(/\s+/).filter(Boolean);
  return parts.slice(0, 2).map((part) => part[0] || "").join("").toUpperCase() || "AI";
}

function titleCase(slug: string): string {
  return String(slug || "").replace(/[-_]+/g, " ").replace(/\b[a-z]/g, (c) => c.toUpperCase());
}

function parseList(text: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  String(text || "").split(/[,;\n]+/).forEach((part) => {
    const item = normalizeSpace(part);
    if (!item) return;
    const key = item.toLowerCase();
    if (seen.has(key)) return;
    seen.add(key);
    out.push(item);
  });
  return out;
}

function isRealEstate(s: WizardState): boolean {
  return Boolean(s.industry && s.industry.slug === "real-estate");
}

function teamLabel(s: WizardState): string {
  return isRealEstate(s) ? "Broker count" : "Team size";
}

function effectiveTeamSize(s: WizardState): number {
  const n = parseInt(s.teamSize, 10);
  if (!Number.isFinite(n) || Number.isNaN(n) || n < 1) return 1;
  if (n > 999) return 999;
  return n;
}

function currentIndustryName(s: WizardState): string {
  if (!s.industry) return "";
  if (s.industry.slug === "__other__") return normalizeSpace(s.otherName) || "Other";
  return s.industry.name || titleCase(s.industry.slug);
}

function industrySummary(s: WizardState): string {
  if (!s.industry) return "";
  if (s.industry.slug === "__other__") {
    return "Custom industry: backend ke industry packs me abhi nahi hai, isliye iska department preview nahi mil sakta.";
  }
  return s.industry.summary || "Is industry ka summary backend se nahi aaya.";
}

function defaultCategory(s: WizardState): string {
  return currentIndustryName(s) || "Other";
}

function effectiveCategory(s: WizardState): string {
  const c = normalizeSpace(s.category);
  return c || defaultCategory(s);
}

function categoryIsDefault(s: WizardState): boolean {
  const c = normalizeSpace(s.category);
  return c === "" || c === defaultCategory(s);
}

function canContinue(s: WizardState, step: number): boolean {
  if (step === 0) {
    if (!s.industry) return false;
    if (s.industry.slug === "__other__") return normalizeSpace(s.otherName).length >= 2;
    return true;
  }
  if (step === 1) {
    const n = normalizeSpace(s.company);
    return n.length >= 2 && n.length <= 120;
  }
  return true;
}

function readRequestedPack(): string {
  try {
    const match = /[?&]pack=([^&#]*)/.exec(String(window.location.search || ""));
    const slug = match ? decodeURIComponent(match[1].replace(/\+/g, " ")).trim().toLowerCase() : "";
    return /^[a-z0-9][a-z0-9_-]{0,63}$/.test(slug) ? slug : "";
  } catch {
    return "";
  }
}

export default function OnboardingView() {
  const [state, setState] = useState<WizardState>(INITIAL);
  const [deptRetry, setDeptRetry] = useState(0);
  const requestedPackRef = useRef<string>("");
  const startedRef = useRef(false);
  const noticeRef = useRef<HTMLDivElement | null>(null);
  const authErrorRef = useRef<HTMLDivElement | null>(null);
  const mainRef = useRef<HTMLDivElement | null>(null);

  const loadIndustries = useCallback(async () => {
    setState((prev) => ({ ...prev, industriesStatus: "loading", industriesError: "" }));
    try {
      const raw = await api.industries();
      const arr = raw
        .filter((row) => row && row.slug && row.slug !== "__other__")
        .slice()
        .sort((a, b) => String(a.name || a.slug).localeCompare(String(b.name || b.slug)));
      setState((prev) => {
        const next: WizardState = { ...prev, industries: arr, industriesStatus: "ready", industriesError: "" };
        const wantPack = requestedPackRef.current;
        if (wantPack && !prev.industry && prev.step === 0) {
          const found = arr.find((row) => {
            const slug = String(row.slug).toLowerCase();
            const packKey = row.pack_key ? String(row.pack_key).toLowerCase() : "";
            return slug === wantPack || (packKey !== "" && packKey === wantPack);
          });
          if (found) {
            next.industry = found;
            next.packPreset = found.slug;
            next.categoryEdited = false;
            next.category = found.name || found.slug;
            next.maxStep = Math.max(prev.maxStep, 1);
            next.step = 1;
            requestedPackRef.current = "";
          }
        }
        if (next.industry && next.industry.slug !== "__other__") {
          const same = arr.find((row) => row.slug === next.industry?.slug);
          if (same) next.industry = same;
          else {
            next.industry = null;
            next.dept = null;
          }
        }
        return next;
      });
    } catch (e) {
      setState((prev) => ({ ...prev, industriesStatus: "error", industriesError: errText(e) }));
    }
  }, []);

  useEffect(() => {
    if (startedRef.current) return;
    startedRef.current = true;
    requestedPackRef.current = readRequestedPack();
    void loadIndustries();
  }, [loadIndustries]);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      const token = await readAuthToken();
      if (!token) return;
      try {
        const me = await api.me();
        if (cancelled) return;
        setState((prev) => prev.auth.session ? prev : ({
          ...prev,
          auth: { ...prev.auth, session: { email: me.email, name: normalizeSpace(me.name || ""), tenantId: me.tenant_id } },
        }));
      } catch (e) {
        if (!cancelled && e instanceof ApiError && e.status === 401) clearAuthTokens();
      }
    })();
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (!state.auth.error || !authErrorRef.current) return;
    try { authErrorRef.current.focus({ preventScroll: true }); } catch { authErrorRef.current.focus(); }
    authErrorRef.current.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [state.auth.error]);

  useEffect(() => {
    const ind = state.industry;
    if (state.step !== 4 || !ind || ind.slug === "__other__") return;
    let cancelled = false;
    setState((prev) => ({ ...prev, dept: { slug: ind.slug, status: "loading", data: null, error: "" } }));
    api.onboardingPreview(ind.slug, [])
      .then((data) => {
        if (cancelled) return;
        if (!data || data.industry == null) throw new Error("Preview response khaali aaya");
        setState((prev) => prev.step === 4 && prev.industry?.slug === ind.slug
          ? { ...prev, dept: { slug: ind.slug, status: "ok", data, error: "" } }
          : prev);
      })
      .catch((e) => {
        if (cancelled) return;
        setState((prev) => prev.step === 4 && prev.industry?.slug === ind.slug
          ? { ...prev, dept: { slug: ind.slug, status: "error", data: null, error: errText(e) } }
          : prev);
      });
    return () => { cancelled = true; };
  }, [state.step, state.industry?.slug, deptRetry]);

  useEffect(() => {
    if (typeof window !== "undefined") window.scrollTo(0, 0);
    if (mainRef.current) {
      try { mainRef.current.focus({ preventScroll: true }); } catch { mainRef.current.focus(); }
    }
  }, [state.step]);

  useEffect(() => {
    if ((!state.notice && !state.activation) || !noticeRef.current) return;
    try { noticeRef.current.focus({ preventScroll: true }); } catch { noticeRef.current.focus(); }
    noticeRef.current.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [state.notice, state.activation]);

  function goTo(n: number) {
    setState((prev) => {
      if (n < 0 || n >= STEPS.length || n === prev.step || prev.activating || prev.auth.busy) return prev;
      if (n > prev.step && !canContinue(prev, prev.step)) return prev;
      return { ...prev, notice: "", activation: null, step: n, maxStep: Math.max(prev.maxStep, n), auth: { ...prev.auth, visible: false, error: "" } };
    });
  }

  function nextStep() {
    setState((prev) => {
      const s = prev.step;
      if (!canContinue(prev, s)) return prev;
      const next: WizardState = { ...prev };
      if (s === 1) {
        next.company = normalizeSpace(prev.company);
        next.brand = normalizeSpace(prev.brand);
        next.whatsapp = normalizeSpace(prev.whatsapp);
      }
      if (s === 2) {
        const c = normalizeSpace(prev.category);
        next.categoryEdited = c !== "" && c !== defaultCategory(prev);
        next.category = c || defaultCategory(prev);
        next.activities = String(prev.activities || "").trim();
      }
      if (s === 3) {
        next.teamSize = String(effectiveTeamSize(prev));
        next.tools = normalizeSpace(prev.tools);
      }
      next.notice = "";
      next.activation = null;
      next.step = s + 1;
      next.maxStep = Math.max(prev.maxStep, s + 1);
      return next;
    });
  }

  function skipStep(s: number) {
    setState((prev) => {
      const next: WizardState = { ...prev };
      if (s === 2) {
        next.categoryEdited = false;
        next.category = defaultCategory(prev);
        next.activities = "";
      }
      if (s === 3) {
        next.teamSize = "1";
        next.tools = "";
      }
      next.notice = "";
      next.activation = null;
      next.step = s + 1;
      next.maxStep = Math.max(prev.maxStep, s + 1);
      return next;
    });
  }

  function selectIndustry(slug: string) {
    setState((prev) => {
      let found: Industry | null = null;
      if (slug === "__other__") found = { slug: "__other__", name: "Other", summary: "" };
      else found = prev.industries.find((row) => row.slug === slug) || null;
      if (!found) return prev;
      const prevSlug = prev.industry?.slug;
      const next: WizardState = { ...prev, industry: found, packPreset: "" };
      if (slug === "__other__" && prevSlug !== "__other__") next.otherName = "";
      if (prevSlug !== slug) {
        next.categoryEdited = false;
        next.category = defaultCategory(next);
        if (prev.dept && prev.dept.slug !== slug) next.dept = null;
      } else if (!prev.categoryEdited) {
        next.category = defaultCategory(next);
      }
      return next;
    });
  }

  function buildActivationPayload(src: WizardState = state): ActivationPayload {
    const other = Boolean(src.industry && src.industry.slug === "__other__");
    const acts = parseList(src.activities);
    const tools = parseList(src.tools);
    const org = normalizeSpace(src.company);
    return {
      industry: other ? "other" : src.industry ? src.industry.slug : "",
      custom_industry_name: other ? normalizeSpace(src.otherName) : undefined,
      organization_name: org,
      brand_name: normalizeSpace(src.brand) || org,
      whatsapp_number: normalizeSpace(src.whatsapp) || null,
      category: effectiveCategory(src),
      activities: acts,
      tools,
      broker_count: isRealEstate(src) ? effectiveTeamSize(src) : undefined,
      team_size: isRealEstate(src) ? undefined : effectiveTeamSize(src),
      defaults_used: {
        brand: !normalizeSpace(src.brand),
        category: categoryIsDefault(src),
        activities: acts.length === 0,
        tools: tools.length === 0,
        team_size: effectiveTeamSize(src) === 1,
      },
    };
  }

  async function handleActivate(overridePayload?: ActivationPayload) {
    if (state.activating || state.activation) return;
    setState((prev) => ({ ...prev, activating: true, notice: "", activation: null }));
    const payload = overridePayload || buildActivationPayload();
    try {
      const data = await api.activateOnboarding(payload);
      if (data && (data.status === "activated" || data.status === "already_active")) {
        setState((prev) => ({ ...prev, activating: false, notice: "", activation: data, auth: { ...prev.auth, visible: false, busy: false, error: "" } }));
        return;
      }
      setState((prev) => ({ ...prev, activating: false, activation: null, notice: "Activation response samajh nahi aaya \u2014 details save hui ya nahi confirm nahi. Dobara try karo." }));
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0;
      if (status === 401) {
        clearAuthTokens();
        setState((prev) => ({
          ...prev,
          activating: false,
          activation: null,
          notice: activationErrorMessage(status, errText(e)),
          auth: {
            ...prev.auth,
            visible: true,
            mode: "login",
            busy: false,
            error: "",
            session: null,
            company: prev.auth.company || normalizeSpace(prev.company),
          },
        }));
        return;
      }
      setState((prev) => ({ ...prev, activating: false, activation: null, notice: activationErrorMessage(status, errText(e)) }));
    }
  }

  function updateAuth(patch: Partial<AuthState>) {
    setState((prev) => ({ ...prev, auth: { ...prev.auth, ...patch } }));
  }

  function handleAuthMode(mode: AuthMode) {
    if (state.auth.busy || state.activating) return;
    updateAuth({ mode, error: "", company: state.auth.company || normalizeSpace(state.company) });
  }

  async function handleAuthSubmit() {
    if (state.auth.busy || state.activating) return;
    const a = state.auth;
    const mode = a.mode;
    const email = normalizeSpace(a.email);
    const password = a.password || "";
    const company = normalizeSpace(a.company || state.company);
    const name = normalizeSpace(a.name);
    const industry = state.industry && state.industry.slug !== "__other__" ? state.industry.slug : "";
    let problem = "";
    if (!email) problem = "Email daalo.";
    else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) problem = "Email sahi format me daalo.";
    else if (!password) problem = "Password daalo.";
    else if (mode === "register" && (company.length < 2 || company.length > 120)) problem = "Company ka naam 2 se 120 letters ke beech chahiye.";
    else if (mode === "register" && !industry) problem = "Naya account banane ke liye Peeche jaake list me se koi industry chuno \u2014 custom Other se register nahi hota.";
    if (problem) {
      updateAuth({ error: problem });
      return;
    }
    setState((prev) => ({ ...prev, notice: "", activation: null, auth: { ...prev.auth, busy: true, error: "" } }));
    try {
      let token = "";
      let tenantId: number | null = null;
      if (mode === "login") {
        const data = await api.login({ email, password });
        token = typeof data.token === "string" ? data.token.trim() : "";
      } else {
        const data = await api.register({ email, password, name, company, industry });
        token = typeof data.token === "string" ? data.token.trim() : "";
        tenantId = typeof data.tenant_id === "number" ? data.tenant_id : null;
      }
      if (!token) {
        updateAuth({ busy: false, error: "Auth response samajh nahi aaya \u2014 dobara try karo." });
        return;
      }
      if (!saveAuthToken(token)) {
        updateAuth({ busy: false, error: "Browser me session save nahi ho paya \u2014 storage allow karke dobara try karo." });
        return;
      }
      const nextCompany = mode === "register" ? company : state.company;
      setState((prev) => ({
        ...prev,
        company: nextCompany,
        notice: "",
        activation: null,
        auth: {
          ...prev.auth,
          busy: false,
          error: "",
          visible: false,
          password: "",
          session: { email, name, tenantId },
        },
      }));
      const activationState: WizardState = { ...state, company: nextCompany };
      void handleActivate(mode === "register" ? buildActivationPayload(activationState) : undefined);
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0;
      updateAuth({ busy: false, error: authErrorMessage(status, errText(e), mode) });
    }
  }

  async function handleLogout() {
    if (state.auth.busy || state.activating) return;
    updateAuth({ busy: true, error: "" });
    let serverOk = false;
    try {
      await api.logout();
      serverOk = true;
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) serverOk = true;
    }
    clearAuthTokens();
    setState((prev) => ({
      ...prev,
      activation: null,
      notice: serverOk ? "Logout ho gaya \u2014 office activate karne ke liye dobara login karo." : "Local logout ho gaya, lekin server logout confirm nahi hua \u2014 dobara login karke try karo.",
      auth: { ...prev.auth, busy: false, error: "", visible: false, password: "", session: null },
    }));
  }

  const q = state.query.trim().toLowerCase();
  const filteredIndustries = state.industries.filter((it) => {
    if (!q) return true;
    return (it.name + " " + it.slug + " " + (it.summary || "")).toLowerCase().includes(q);
  });
  const selectedSlug = state.industry?.slug;
  const otherSelected = selectedSlug === "__other__";
  const progress = Math.round(((state.step + 1) / STEPS.length) * 100);
  const hero = HERO[state.step] || HERO[0];

  function renderAuthPanel() {
    const isRegister = state.auth.mode === "register";
    const industry = state.industry && state.industry.slug !== "__other__" ? state.industry.slug : "";
    return (
      <section className="ob-auth-panel" aria-labelledby="obAuthH">
        <h2 id="obAuthH">{isRegister ? "Naya account banao" : "Activate karne ke liye login karo"}</h2>
        <p className="ob-auth-sub">{isRegister ? "Register karte hi activation apne aap chalega." : "Login karte hi activation apne aap chalega."}</p>
        <form onSubmit={(event) => { event.preventDefault(); void handleAuthSubmit(); }} noValidate>
          <div className="ob-field">
            <label className="ob-label" htmlFor="obAuthEmail"><span>Email</span><span className="ob-req">Zaroori</span></label>
            <input className="ob-input" id="obAuthEmail" name="email" type="email" inputMode="email" autoComplete="username" maxLength={254} placeholder="aap@company.com" value={state.auth.email} onChange={(event) => updateAuth({ email: event.target.value })} />
          </div>
          <div className="ob-field">
            <label className="ob-label" htmlFor="obAuthPassword"><span>Password</span><span className="ob-req">Zaroori</span></label>
            <input className="ob-input" id="obAuthPassword" name="password" type="password" autoComplete={isRegister ? "new-password" : "current-password"} placeholder={isRegister ? "Naya password" : "Aapka password"} value={state.auth.password} onChange={(event) => updateAuth({ password: event.target.value })} />
          </div>
          {isRegister ? (
            <>
              <div className="ob-field">
                <label className="ob-label" htmlFor="obAuthName"><span>Aapka naam</span><span className="ob-opt">Optional</span></label>
                <input className="ob-input" id="obAuthName" name="name" type="text" autoComplete="name" maxLength={120} placeholder="Aapka naam" value={state.auth.name} onChange={(event) => updateAuth({ name: event.target.value })} />
              </div>
              <div className="ob-field">
                <label className="ob-label" htmlFor="obAuthCompany"><span>Company / organisation name</span><span className="ob-req">Zaroori</span></label>
                <input className="ob-input" id="obAuthCompany" name="company" type="text" autoComplete="organization" maxLength={120} placeholder="Company ka naam" value={state.auth.company} onChange={(event) => updateAuth({ company: event.target.value })} />
              </div>
              <div className="ob-field">
                <label className="ob-label" htmlFor="obAuthIndustry"><span>Industry</span><span className="ob-req">Zaroori</span></label>
                <input className="ob-input" id="obAuthIndustry" name="industry" type="text" readOnly value={industry || "Other (listed nahi)"} />
                <div className="ob-hint">{industry ? <>Account isi industry ke saath banega: <b>{industry}</b>.</> : <>Custom Other industry se naya account nahi ban sakta — <b>Peeche</b> jaake list me se koi industry chuno.</>}</div>
              </div>
            </>
          ) : null}
          {state.auth.error ? <div className="ob-auth-error" id="obAuthError" role="alert" tabIndex={-1} ref={authErrorRef}>{state.auth.error}</div> : null}
          <button type="submit" className="ob-btn primary ob-auth-submit" disabled={state.auth.busy || state.activating}>{state.auth.busy ? (isRegister ? "Account ban raha hai..." : "Logging in...") : (isRegister ? "Account banao aur Activate karo" : "Login aur Activate karo")}</button>
        </form>
        <div className="ob-auth-switch">{isRegister ? "Pehle se account hai?" : "Naya account chahiye?"}{" "}<button type="button" disabled={state.auth.busy || state.activating} onClick={() => handleAuthMode(isRegister ? "login" : "register")}>{isRegister ? "Login karo" : "Naya account banao"}</button></div>
        <p className="ob-auth-note">Token sirf isi site (same-origin) ke liye browser me save hota hai; password save nahi hota. Bina login koi “saved” claim nahi.</p>
      </section>
    );
  }

  function renderIndustryStep() {
    const countText = q
      ? filteredIndustries.length + (filteredIndustries.length === 1 ? " match" : " matches")
      : state.industries.length + " industries";
    return (
      <section aria-label="Industry chuno">
        <label className="ob-search" htmlFor="wnIndSearch">
          <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="M20 20l-3.5-3.5" /></svg>
          <input
            id="wnIndSearch"
            type="search"
            placeholder="Industry dhundo — jaise clinic, retail, legal"
            autoComplete="off"
            aria-label="Search industry"
            value={state.query}
            onChange={(event) => setState((prev) => ({ ...prev, query: event.target.value }))}
          />
        </label>
        {state.industriesStatus === "loading" ? (
          <div className="ob-state"><span className="spinner" aria-hidden="true" /><span>Industry list load ho rahi hai...</span></div>
        ) : state.industriesStatus === "error" ? (
          <div className="ob-state err">
            <b>Industry list load nahi hui.</b> {state.industriesError || "Network error"}
            <br /><button type="button" onClick={() => void loadIndustries()}>Dobara try karo</button>
          </div>
        ) : (
          <>
            <div className="ind-meta"><span aria-live="polite">{countText}</span><span>Tap karke select karo</span></div>
            {state.industries.length === 0 ? (
              <div className="ob-state" style={{ marginBottom: 10 }}>Abhi backend se koi industry list nahi aayi.</div>
            ) : filteredIndustries.length === 0 ? (
              <div className="ob-state" style={{ marginBottom: 10 }}><b>Koi industry match nahi.</b> Doosra naam try karo ya neeche Other chuno.</div>
            ) : null}
            <div className="ind-grid">
              {filteredIndustries.map((it) => {
                const name = it.name || titleCase(it.slug);
                const selected = selectedSlug === it.slug;
                return (
                  <button
                    type="button"
                    key={it.slug}
                    className={"ind-card" + (selected ? " on" : "")}
                    aria-pressed={selected}
                    onClick={() => selectIndustry(it.slug)}
                  >
                    <span className="ind-ini" aria-hidden="true">{initials(name)}</span>
                    <h3>{name}</h3>
                    <p>{it.summary || "Apna AI office aur live team."}</p>
                    <span className="ind-tick" aria-hidden="true">✓</span>
                  </button>
                );
              })}
              <button
                type="button"
                className={"ind-card other" + (otherSelected ? " on" : "")}
                aria-pressed={otherSelected}
                onClick={() => selectIndustry("__other__")}
              >
                <span className="ind-ini" aria-hidden="true">+</span>
                <h3>Other</h3>
                <p>Apni industry list me nahi mili? Yahan naam likho aur aage badho.</p>
                <span className="ind-tick" aria-hidden="true">✓</span>
              </button>
            </div>
            {otherSelected ? (
              <div className="ob-other-box">
                <div className="ob-field">
                  <label className="ob-label" htmlFor="fOther"><span>Apni industry ka naam</span><span className="ob-req">Zaroori</span></label>
                  <input
                    className="ob-input"
                    id="fOther"
                    type="text"
                    maxLength={80}
                    autoComplete="off"
                    placeholder="Jaise: Pet care, Astrology, Sports academy"
                    value={state.otherName}
                    onChange={(event) => setState((prev) => {
                      const otherName = event.target.value;
                      const next = { ...prev, otherName };
                      if (!prev.categoryEdited) next.category = defaultCategory({ ...prev, otherName });
                      return next;
                    })}
                    aria-describedby="otherHint"
                  />
                  <div className="ob-hint" id="otherHint">Kam se kam 2 letters. Backend me is industry ka pack abhi nahi hai, isliye departments preview nahi milega.</div>
                </div>
              </div>
            ) : null}
          </>
        )}
      </section>
    );
  }

  function renderBusinessStep() {
    return (
      <section className="ob-panel" aria-label="Business details">
        {state.packPreset ? (
          <div className="ob-opt-banner"><span aria-hidden="true">✓</span><span>Industry pehle se chuni hai: <b>{currentIndustryName(state)}</b>. Badalna ho to <b>Peeche</b> jaake doosri card chuno.</span></div>
        ) : null}
        <div className="ob-field">
          <label className="ob-label" htmlFor="fCompany"><span>Organisation / company name</span><span className="ob-req">Zaroori</span></label>
          <input
            className="ob-input"
            id="fCompany"
            name="organization"
            type="text"
            maxLength={120}
            autoComplete="organization"
            placeholder="Jaise: Sharma Estate Agency"
            value={state.company}
            onChange={(event) => setState((prev) => ({ ...prev, company: event.target.value }))}
            aria-required="true"
            aria-describedby="companyHint"
          />
          <div className="ob-hint" id="companyHint">Kam se kam 2 letters. Baaki sab fields optional hain — aap khaali chhod sakte ho.</div>
        </div>
        <div className="ob-field">
          <label className="ob-label" htmlFor="fBrand"><span>Brand name</span><span className="ob-opt">Optional</span></label>
          <input className="ob-input" id="fBrand" name="brand" type="text" maxLength={120} autoComplete="off" placeholder="Khaali chhodo to company ka naam hi brand banega" value={state.brand} onChange={(event) => setState((prev) => ({ ...prev, brand: event.target.value }))} />
          <div className="ob-hint">Default: <b>aapka company name</b>.</div>
        </div>
        <div className="ob-field">
          <label className="ob-label" htmlFor="fWhats"><span>WhatsApp number</span><span className="ob-opt">Optional</span></label>
          <input className="ob-input" id="fWhats" name="whatsapp" type="tel" inputMode="tel" maxLength={20} autoComplete="tel" placeholder="Jaise: +91 98xxxxxx" value={state.whatsapp} onChange={(event) => setState((prev) => ({ ...prev, whatsapp: event.target.value }))} />
          <div className="ob-hint">Khaali chhodo to baad me settings se add kar sakte ho.</div>
        </div>
      </section>
    );
  }

  function renderWorkStep() {
    return (
      <section className="ob-panel" aria-label="Kaam ki details">
        <div className="ob-opt-banner"><span aria-hidden="true">✎</span><span>Ye step optional hai. Kuch bharo ya <b>Skip</b> karo — default use ho jayega.</span></div>
        <div className="ob-field">
          <label className="ob-label" htmlFor="fCategory"><span>Business category</span><span className="ob-opt">Optional</span></label>
          <input className="ob-input" id="fCategory" type="text" maxLength={80} autoComplete="off" placeholder={defaultCategory(state)} value={effectiveCategory(state)} onChange={(event) => setState((prev) => {
            const category = event.target.value;
            return { ...prev, category, categoryEdited: normalizeSpace(category) !== "" && normalizeSpace(category) !== defaultCategory(prev) };
          })} />
          <div className="ob-hint">Default: <b>{defaultCategory(state)}</b>. Skip karoge to yahi rahega.</div>
        </div>
        <div className="ob-field">
          <label className="ob-label" htmlFor="fActivities"><span>Activities / kaam</span><span className="ob-opt">Optional</span></label>
          <textarea className="ob-textarea" id="fActivities" maxLength={500} placeholder="Jaise: lead follow-up, site visit booking, WhatsApp replies" value={state.activities} onChange={(event) => setState((prev) => ({ ...prev, activities: event.target.value }))} />
          <div className="ob-hint">Comma ya nayi line se alag karo. Khaali chhodo to default: <b>sabhi standard activities</b>.</div>
        </div>
      </section>
    );
  }

  function renderTeamStep() {
    const real = isRealEstate(state);
    const hint = real ? "Aapke paas kitne brokers hain? Default 1." : "Aapki team me kitne log hain? Default 1.";
    return (
      <section className="ob-panel" aria-label="Team aur tools">
        <div className="ob-opt-banner"><span aria-hidden="true">✎</span><span>Ye step optional hai. Kuch bharo ya <b>Skip</b> karo — default use ho jayega.</span></div>
        <div className="ob-field">
          <label className="ob-label" htmlFor="fTeam"><span>{teamLabel(state)}</span><span className="ob-opt">Optional</span></label>
          <input className="ob-input ob-num" id="fTeam" type="number" inputMode="numeric" min={1} max={999} step={1} value={state.teamSize === "" ? "1" : state.teamSize} onChange={(event) => setState((prev) => ({ ...prev, teamSize: event.target.value }))} />
          <div className="ob-hint">{hint} Skip karoge to <b>1</b> maan liya jayega.</div>
        </div>
        <div className="ob-field">
          <label className="ob-label" htmlFor="fTools"><span>Tools jo aap use karte ho</span><span className="ob-opt">Optional</span></label>
          <input className="ob-input" id="fTools" type="text" maxLength={200} autoComplete="off" placeholder="Jaise: WhatsApp, Excel, HubSpot, Tally" value={state.tools} onChange={(event) => setState((prev) => ({ ...prev, tools: event.target.value }))} />
          <div className="ob-hint">Comma se alag karo. Khaali chhodo to default: <b>koi tool nahi</b> (baad me connect kar sakte ho).</div>
        </div>
      </section>
    );
  }

  function renderPreviewStep() {
    const org = normalizeSpace(state.company);
    const brand = normalizeSpace(state.brand);
    const wa = normalizeSpace(state.whatsapp);
    const acts = parseList(state.activities);
    const tools = parseList(state.tools);
    const team = effectiveTeamSize(state);
    const dept = state.dept;
    const deps = dept?.status === "ok" && dept.data?.departments ? dept.data.departments : [];
    const rolesCount = deps.reduce((sum, d) => sum + (d.roles ? d.roles.length : 0), 0);

    let deptHead = <div className="ob-sec-head"><h2 id="deptH">Is industry ke departments</h2><span>backend preview</span></div>;
    let deptBody: ReactNode;
    if (!state.industry) {
      deptBody = <div className="ob-state">Pehle industry chuno.</div>;
    } else if (state.industry.slug === "__other__") {
      deptBody = <div className="ob-state">Other industry ke liye backend me koi pack nahi hai, isliye departments preview abhi nahi milta. Upar aapka industry naam aur summary dikh raha hai.</div>;
    } else if (!dept || dept.slug !== state.industry.slug || dept.status === "loading") {
      deptBody = <div className="ob-state"><span className="spinner" aria-hidden="true" /><span>Departments backend se aa rahe hain...</span></div>;
    } else if (dept.status === "error") {
      deptBody = (
        <div className="ob-state err">
          <b>Departments load nahi hue.</b> {dept.error || "Network error"}
          <br /><button type="button" onClick={() => setDeptRetry((n) => n + 1)}>Dobara try karo</button>
        </div>
      );
    } else if (deps.length === 0) {
      deptBody = <div className="ob-state">Backend ne is industry ke liye koi department nahi bataya.</div>;
    } else {
      deptHead = <div className="ob-sec-head"><h2 id="deptH">Is industry ke departments</h2><span>{deps.length + (deps.length === 1 ? " department" : " departments") + " · " + rolesCount + (rolesCount === 1 ? " role" : " roles")}</span></div>;
      deptBody = (
        <div className="dept-grid">
          {deps.map((d, idx) => (
            <article className="ob-dept" key={d.slug || d.name || idx}>
              <div className="ob-dept-head">
                <h3>{d.name || d.slug || "Department"}</h3>
                {d.headcount_hint !== null && d.headcount_hint !== undefined ? <span className="ob-hc">~{d.headcount_hint} log</span> : null}
              </div>
              {Array.isArray(d.roles) && d.roles.length ? (
                <ul className="ob-roles">
                  {d.roles.map((r, ri) => (
                    <li key={(r.slug || r.title || "role") + ri}>
                      <b>{r.title || r.slug || "Role"}</b>
                      {r.purpose ? <span>{r.purpose}</span> : null}
                    </li>
                  ))}
                </ul>
              ) : <div className="ob-hint">Is department ke liye koi role nahi bataya gaya.</div>}
            </article>
          ))}
        </div>
      );
    }

    return (
      <div>
        {state.auth.session ? (
          <div className="ob-auth-session" role="status">
            <span><span aria-hidden="true">✓</span> Logged in as <b>{state.auth.session.email}</b></span>
            <button type="button" disabled={state.auth.busy || state.activating} onClick={() => void handleLogout()}>{state.auth.busy ? "Logout..." : "Logout"}</button>
          </div>
        ) : null}
        {state.activation ? (
          <div className="ob-alert ok" id="obNotice" role="status" tabIndex={-1} ref={noticeRef}>
            <span className="ob-alert-ic" aria-hidden="true">\u2713</span>
            <div>
              <b>{state.activation.status === "already_active" ? "Office pehle se active hai" : "Office activate ho gaya!"}</b>
              <div>{activationSummary(state.activation)}</div>
            </div>
          </div>
        ) : state.notice ? (
          <div className="ob-alert" id="obNotice" role="alert" tabIndex={-1} ref={noticeRef}>
            <span className="ob-alert-ic" aria-hidden="true">!</span><div>{state.notice}</div>
          </div>
        ) : null}
        {state.auth.visible && !state.activation ? renderAuthPanel() : null}
        <div className="ob-pv-ind">
          <span className="ind-ini" aria-hidden="true">{initials(currentIndustryName(state) || "Industry")}</span>
          <div><h2>{currentIndustryName(state) || "Industry"}</h2><p>{industrySummary(state)}</p></div>
        </div>
        <section className="ob-sec" aria-labelledby="detH">
          <div className="ob-sec-head"><h2 id="detH">Aapki details</h2><span>aapke jawab aur defaults</span></div>
          <div className="ob-panel ob-panel-tight">
            <dl className="ob-summary">
              <div className="ob-sum-row"><dt>Company</dt><dd>{org || "—"}</dd></div>
              <div className="ob-sum-row"><dt>Brand</dt><dd>{brand || org || "Company name"}{!brand ? <span className="ob-tag">default</span> : null}</dd></div>
              {wa ? <div className="ob-sum-row"><dt>WhatsApp</dt><dd>{wa}</dd></div> : null}
              <div className="ob-sum-row"><dt>Category</dt><dd>{effectiveCategory(state)}{categoryIsDefault(state) ? <span className="ob-tag">default</span> : null}</dd></div>
              <div className="ob-sum-row">
                <dt>Activities</dt>
                <dd>{acts.length ? <div className="ob-chips">{acts.map((a) => <span className="ob-chip" key={a}>{a}</span>)}</div> : <span>Sabhi standard activities<span className="ob-tag">default</span></span>}</dd>
              </div>
              <div className="ob-sum-row"><dt>{teamLabel(state)}</dt><dd>{team}{team === 1 ? <span className="ob-tag">default</span> : null}</dd></div>
              <div className="ob-sum-row">
                <dt>Tools</dt>
                <dd>{tools.length ? <div className="ob-chips">{tools.map((t) => <span className="ob-chip" key={t}>{t}</span>)}</div> : <span>Koi tool nahi<span className="ob-tag">default</span></span>}</dd>
              </div>
            </dl>
          </div>
        </section>
        <section className="ob-sec" aria-labelledby="deptH">
          {deptHead}
          {deptBody}
        </section>
      </div>
    );
  }

  return (
    <div className="page ob-app">
      <Link className="ob-backlink" href="/industries">← Industries</Link>
      <div className="ob-top">
        <div className="ob-kick">Onboarding <span className="ob-sep" aria-hidden="true" /> Step {state.step + 1} of {STEPS.length}</div>
        <div className="ob-hero"><h1>{hero.title}</h1><p>{hero.sub}</p></div>
        <div className="ob-bar" role="progressbar" aria-valuemin={1} aria-valuemax={STEPS.length} aria-valuenow={state.step + 1} aria-label="Onboarding progress"><i style={{ width: progress + "%" }} /></div>
        <ol className="ob-steps" aria-label="Onboarding steps">
          {STEPS.map((label, i) => {
            const on = i === state.step;
            const seen = !on && i <= state.maxStep;
            const clickable = seen && (i < state.step || canContinue(state, state.step));
            return (
              <li key={label} className={on ? "on" : seen ? "seen" : undefined}>
                <button
                  type="button"
                  aria-label={"Step " + (i + 1) + ": " + label + (on ? " (abhi yahan ho)" : seen ? " (dekh liya)" : "")}
                  aria-current={on ? "step" : undefined}
                  disabled={!clickable}
                  onClick={() => goTo(i)}
                >
                  <i>{seen ? "✓" : i + 1}</i><span>{label}</span>
                </button>
              </li>
            );
          })}
        </ol>
      </div>

      <div className="ob-main" ref={mainRef} tabIndex={-1}>
        {state.step === 0 ? renderIndustryStep() : null}
        {state.step === 1 ? renderBusinessStep() : null}
        {state.step === 2 ? renderWorkStep() : null}
        {state.step === 3 ? renderTeamStep() : null}
        {state.step === 4 ? renderPreviewStep() : null}
      </div>

      <div className="ob-nav" aria-label="Step actions">
        {state.step === 0 ? (
          <button type="button" className="ob-btn primary" disabled={!canContinue(state, 0)} onClick={nextStep}>Aage badho →</button>
        ) : null}
        {state.step === 1 ? (
          <>
            <button type="button" className="ob-btn ghost" onClick={() => goTo(0)}>← Peeche</button>
            <button type="button" className="ob-btn primary" disabled={!canContinue(state, 1)} onClick={nextStep}>Aage badho →</button>
          </>
        ) : null}
        {state.step === 2 || state.step === 3 ? (
          <>
            <button type="button" className="ob-btn ghost" onClick={() => goTo(state.step - 1)}>← Peeche</button>
            <button type="button" className="ob-btn skip" onClick={() => skipStep(state.step)}>Skip</button>
            <button type="button" className="ob-btn primary" onClick={nextStep}>Aage badho →</button>
          </>
        ) : null}
        {state.step === 4 ? (
          <>
            <button type="button" className="ob-btn ghost" disabled={state.activating || state.auth.busy} onClick={() => goTo(3)}>← Peeche</button>
            <button type="button" className="ob-btn primary" disabled={state.activating || state.auth.busy || Boolean(state.activation)} onClick={() => void handleActivate()}>{state.activating ? "Activate ho raha hai..." : state.activation ? (state.activation.status === "already_active" ? "Already active" : "Activated \u2713") : "Activate karo"}</button>
          </>
        ) : null}
      </div>
      <p className="ob-foot">Industry list live <b>/api/industries</b> se aati hai. Departments preview <b>/api/onboarding/preview</b> se aate hain. Activation live hai \u2014 details aapke account me save hote hain; Step 5 par login ya naya account bana sakte ho.</p>
    </div>
  );
}
