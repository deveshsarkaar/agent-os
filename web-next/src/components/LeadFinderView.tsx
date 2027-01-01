"use client";

import { useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import {
  LEAD_FINDER_STAGES,
  addLeadFinderResults,
  classifyLeadFinderError,
  createLeadFinderJob,
  fetchLeadFinderJob,
  fetchLeadFinderJobs,
  fmtJobDate,
  isLeadFinderJobRunning,
  jobMetaText,
  prettyStatus,
} from "@/lib/leadfinder";
import type { LeadFinderError, LeadFinderJob, LeadFinderResult, LeadFinderStage, StageStatus } from "@/lib/leadfinder";

type JobState = "idle" | "loading" | "ready" | "pending" | "error";
type JobsState = "loading" | "ready" | "pending" | "error";

const DASH = <span className="lf-muted">&mdash;</span>;

function isPendingInfo(info: LeadFinderError | null): boolean {
  return !!info && (info.kind === "pending" || info.kind === "config");
}
function stageTone(status: StageStatus): string {
  if (status === "done") return "done";
  if (status === "running") return "running";
  if (status === "blocked") return "blocked";
  if (status === "other") return "muted";
  return "pending";
}
function jobStatusTone(status: string): string {
  if (status === "done") return "good";
  if (status === "running") return "info";
  if (status === "pending") return "warn";
  if (status === "blocked") return "bad";
  return "muted";
}
function jobChipTone(status: string): string {
  const t = jobStatusTone(status);
  if (t === "good") return "done";
  if (t === "info") return "running";
  if (t === "bad") return "blocked";
  return t;
}
function defaultStages(reason: string): LeadFinderStage[] {
  return LEAD_FINDER_STAGES.map((d) => ({ key: d.key, label: d.label, count: null, status: "pending", rawStatus: "", reason }));
}
function Pill({ tone, text }: { tone: string; text: string }) {
  return <span className={"lf-pill " + tone}>{text}</span>;
}
function LoadingLine({ text }: { text: string }) {
  return (
    <div className="lf-loading" role="status">
      <span className="lf-spinner" aria-hidden="true" />
      <span>{text}</span>
    </div>
  );
}
function InfoBox({ info }: { info: LeadFinderError }) {
  const bad = info.kind === "error" || info.kind === "auth";
  return (
    <div className={bad ? "lf-errorbox" : "lf-pending"} role={bad ? "alert" : "status"}>
      <span className={"lf-chip " + (bad ? "blocked" : "warn")}>{bad ? "API error" : "Backend pending"}</span>
      <b>{info.title}</b>
      <p>{info.detail}</p>
    </div>
  );
}
function EmptyBox({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="lf-empty">
      <b>{title}</b>
      <p>{children}</p>
    </div>
  );
}
function StagesView({ stages }: { stages: LeadFinderStage[] }) {
  return (
    <ol className="lf-stages" aria-label="Lead Finder job stages">
      {stages.map((st, i) => {
        const tone = stageTone(st.status);
        const cls = st.status === "other" ? "other" : st.status;
        const chipText = st.status === "other" ? (st.rawStatus || "unknown") : st.status;
        return (
          <li key={st.key} className={"lf-stage st-" + cls}>
            <div className="lf-stage-top">
              <span className="lf-stage-num">{i + 1}</span>
              <span className={"lf-chip " + tone}>{chipText}</span>
            </div>
            <b className="lf-stage-label">{st.label}</b>
            <div className="lf-stage-count">
              <strong>{st.count === null ? "—" : st.count}</strong>
              <em>count</em>
            </div>
            {st.reason ? <p className="lf-stage-reason">{st.reason}</p> : null}
          </li>
        );
      })}
    </ol>
  );
}

export default function LeadFinderView() {
  const [jobs, setJobs] = useState<LeadFinderJob[]>([]);
  const [jobsState, setJobsState] = useState<JobsState>("loading");
  const [jobsErr, setJobsErr] = useState<LeadFinderError | null>(null);

  const [activeId, setActiveId] = useState<string | null>(null);
  const [job, setJob] = useState<LeadFinderJob | null>(null);
  const [jobState, setJobState] = useState<JobState>("idle");
  const [jobErr, setJobErr] = useState<LeadFinderError | null>(null);

  const [selected, setSelected] = useState<Record<string, boolean>>({});
  const [addedIds, setAddedIds] = useState<Record<string, boolean>>({});
  const [adding, setAdding] = useState(false);
  const [addNote, setAddNote] = useState<{ tone: string; text: string } | null>(null);

  const [type, setType] = useState("");
  const [area, setArea] = useState("");
  const [radius, setRadius] = useState("5");
  const [limit, setLimit] = useState("25");
  const [invalid, setInvalid] = useState<Record<string, boolean>>({});
  const [submitting, setSubmitting] = useState(false);
  const [formMsg, setFormMsg] = useState<{ tone: string; text: string } | null>(null);

  const openSeq = useRef(0);
  const pollCount = useRef(0);

  async function openJob(rawId: string) {
    const id = String(rawId);
    const seq = ++openSeq.current;
    pollCount.current = 0;
    setActiveId(id);
    setJob(null);
    setJobState("loading");
    setJobErr(null);
    setSelected({});
    setAddedIds({});
    setAddNote(null);
    try {
      const next = await fetchLeadFinderJob(id);
      if (seq !== openSeq.current) return;
      setJob(next);
      setJobState("ready");
    } catch (e) {
      if (seq !== openSeq.current) return;
      const info = classifyLeadFinderError(e);
      setJobErr(info);
      setJobState(isPendingInfo(info) ? "pending" : "error");
    }
  }

  async function reloadJobs(silent: boolean) {
    if (!silent) setJobsState("loading");
    try {
      const list = await fetchLeadFinderJobs();
      setJobs(list);
      setJobsErr(null);
      setJobsState("ready");
    } catch (e) {
      const info = classifyLeadFinderError(e);
      setJobs([]);
      setJobsErr(info);
      setJobsState(isPendingInfo(info) ? "pending" : "error");
    }
  }

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const list = await fetchLeadFinderJobs();
        if (cancelled) return;
        setJobs(list);
        setJobsState("ready");
        if (list.length && list[0].id) openJob(list[0].id);
      } catch (e) {
        if (cancelled) return;
        const info = classifyLeadFinderError(e);
        setJobs([]);
        setJobsErr(info);
        setJobsState(isPendingInfo(info) ? "pending" : "error");
      }
    })();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /* Poll the active job every 3s while any stage/status says it is still running. */
  useEffect(() => {
    if (jobState !== "ready" || !job || !activeId) return;
    if (!isLeadFinderJobRunning(job)) return;
    if (pollCount.current >= 100) return;
    const id = activeId;
    let cancelled = false;
    const timer = setTimeout(async () => {
      pollCount.current += 1;
      try {
        const next = await fetchLeadFinderJob(id);
        if (cancelled) return;
        setJob(next);
        setJobState("ready");
        if (!isLeadFinderJobRunning(next)) {
          fetchLeadFinderJobs().then((list) => { if (!cancelled) setJobs(list); }).catch(() => { /* list refresh is best-effort */ });
        }
      } catch {
        /* keep the last good view; no reschedule because job state did not change */
      }
    }, 3000);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [job, jobState, activeId]);

  function validate(): { business_type: string; area: string; radius_km: number; limit: number } | null {
    const bad: Record<string, boolean> = {};
    const t = type.trim();
    const a = area.trim();
    const r = Number(radius.trim());
    const l = Number(limit.trim());
    let msg = "";
    if (!t) { bad.type = true; msg = "Business type likho, jaise dental clinic."; }
    else if (t.length > 80) { bad.type = true; msg = "Business type 80 characters se chhota rakho."; }
    else if (!a) { bad.area = true; msg = "Area ya locality likho, jaise Vijay Nagar, Indore."; }
    else if (!radius.trim() || !Number.isFinite(r) || r < 1 || r > 50) { bad.radius = true; msg = "Radius 1 se 50 km ke beech rakho."; }
    else if (!limit.trim() || !Number.isFinite(l) || Math.floor(l) !== l || l < 1 || l > 100) { bad.limit = true; msg = "Limit 1 se 100 ke beech poora number rakho."; }
    setInvalid(bad);
    if (msg) { setFormMsg({ tone: "err", text: msg }); return null; }
    return { business_type: t, area: a, radius_km: r, limit: l };
  }

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (submitting) return;
    const input = validate();
    if (!input) return;
    setFormMsg(null);
    setSubmitting(true);
    try {
      const created = await createLeadFinderJob(input);
      openSeq.current += 1;
      pollCount.current = 0;
      setActiveId(created.id);
      setJob(created);
      setJobState("ready");
      setJobErr(null);
      setSelected({});
      setAddedIds({});
      setAddNote(null);
      setSubmitting(false);
      setFormMsg({ tone: "ok", text: "Job create ho gaya (#" + created.id + ") - chhe stages neeche live update honge." });
      fetchLeadFinderJobs().then(setJobs).catch(() => { /* best-effort list refresh */ });
    } catch (err) {
      const info = classifyLeadFinderError(err);
      const pending = isPendingInfo(info);
      setSubmitting(false);
      setActiveId(null);
      setJob(null);
      setJobErr(info);
      setJobState(pending ? "pending" : "error");
      setSelected({});
      setAddedIds({});
      setAddNote(null);
      setFormMsg({
        tone: pending ? "warn" : "err",
        text: pending ? info.title + " - naya job abhi create nahi ho sakta. " + info.detail : info.detail,
      });
    }
  }

  function rowAdded(r: LeadFinderResult): boolean {
    return r.added === true || addedIds[r.id] === true;
  }
  const readyResults = job && jobState === "ready" ? job.results : [];
  const eligible = readyResults.filter((r) => !rowAdded(r));
  const selectedIds = readyResults.filter((r) => selected[r.id] === true && !rowAdded(r)).map((r) => r.id);
  const allSelected = eligible.length > 0 && selectedIds.length === eligible.length;

  async function onAddToLeads() {
    if (!job || jobState !== "ready" || adding || selectedIds.length === 0) return;
    const ids = selectedIds;
    setAdding(true);
    setAddNote(null);
    try {
      const res = await addLeadFinderResults(job.id, ids);
      if (res.added > 0) {
        setAddedIds((prev) => {
          const next = { ...prev };
          ids.forEach((id) => { next[id] = true; });
          return next;
        });
        setSelected((prev) => {
          const next = { ...prev };
          ids.forEach((id) => { delete next[id]; });
          return next;
        });
      }
      setAddNote({ tone: res.added > 0 ? "ok" : "warn", text: res.message });
    } catch (e) {
      const info = classifyLeadFinderError(e);
      if (isPendingInfo(info)) {
        setAddNote({ tone: "warn", text: "Backend pending - add-to-leads endpoint abhi nahi hai. Selection bani hui hai, dobara try kar sakte ho." });
      } else {
        setAddNote({ tone: "err", text: info.title + ": " + info.detail });
      }
    }
    setAdding(false);
  }

  /* ------------------------------------------------------------ derived UI */
  let sourceTone = "muted";
  let sourceText = "Lead Finder API check ho raha hai...";
  if (jobsState === "ready") { sourceTone = "good"; sourceText = "Live · Lead Finder API connected"; }
  else if (jobsState === "pending") { sourceTone = "warn"; sourceText = "Backend pending · API abhi nahi"; }
  else if (jobsState === "error") { sourceTone = "bad"; sourceText = "Lead Finder API error"; }

  let progressPillTone = "muted";
  let progressPillText = "No job";
  let progressSub = "Koi active job nahi. Form se naya job chalao ya neeche purane job kholo.";
  let progressBody: ReactNode;

  if (jobState === "loading") {
    progressPillTone = "info"; progressPillText = "Loading...";
    progressSub = "Job details load ho rahe hain...";
    progressBody = <LoadingLine text="Job details load ho rahe hain..." />;
  } else if (jobState === "pending" || jobState === "error") {
    const info: LeadFinderError = jobErr ?? { kind: "error", status: null, title: "API error", detail: "Job details nahi mil payi." };
    const bad = info.kind === "error" || info.kind === "auth";
    progressPillTone = bad ? "bad" : "warn";
    progressPillText = bad ? "API error" : "Backend pending";
    progressSub = bad ? "Job detail API ne error diya." : "Job API abhi jawab nahi de rahi - stages backend se aate hain.";
    progressBody = (
      <>
        <InfoBox info={info} />
        <StagesView stages={defaultStages(bad ? "Job API error ki wajah se status nahi mila." : "Backend pending - job API ke bina stage status nahi milta.")} />
      </>
    );
  } else if (!job) {
    progressBody = <StagesView stages={defaultStages("Naya job chalao ya purana job kholo.")} />;
  } else {
    progressPillTone = jobStatusTone(job.status);
    progressPillText = prettyStatus(job.status);
    progressSub = "Job" + (job.id ? " #" + job.id : "") + " · " + jobMetaText(job);
    const running = isLeadFinderJobRunning(job);
    progressBody = (
      <>
        <div className="lf-job-strip">
          <b>{job.business_type || "Lead Finder job"}</b>
          <span>{job.area || "Area —"}</span>
          <span>{job.radius_km !== null ? job.radius_km + " km radius" : "Radius —"}</span>
          <span>{job.limit !== null ? "limit " + job.limit : "Limit —"}</span>
          {job.created_at ? <span>{fmtJobDate(job.created_at)}</span> : null}
          <span>ID {job.id || "—"}</span>
        </div>
        <StagesView stages={job.stages} />
        {running ? <LoadingLine text="Stages chal rahe hain - har 3 second me update hota hai." /> : null}
      </>
    );
  }

  let resultsBody: ReactNode;
  let resultsSub = "Delivered job ke results select karke leads me add kar sakte ho.";
  if (jobState === "loading") {
    resultsSub = "Job details load ho rahe hain...";
    resultsBody = <LoadingLine text="Results load ho rahe hain..." />;
  } else if (jobState === "pending" || jobState === "error") {
    resultsSub = "Job API ke jawab par results depend karte hain.";
    resultsBody = <InfoBox info={jobErr ?? { kind: "error", status: null, title: "API error", detail: "Job details nahi mil payi." }} />;
  } else if (!job) {
    resultsSub = "Job select karo ya naya job chalao.";
    resultsBody = <EmptyBox title="Abhi koi job select nahi hai">Upar form se naya job chalao ya purane jobs me se koi job kholo.</EmptyBox>;
  } else {
    resultsSub = jobMetaText(job) + " · " + job.results.length + " backend row" + (job.results.length === 1 ? "" : "s");
    if (!job.results.length) {
      resultsBody = isLeadFinderJobRunning(job)
        ? <EmptyBox title="Results abhi aa rahe hain">Job chal raha hai - stage counts upar live update ho rahe hain.</EmptyBox>
        : <EmptyBox title="Is job me koi result nahi">Backend ne is job ke liye koi business row nahi lautaya.</EmptyBox>;
    } else {
      resultsBody = (
        <div className="lf-table-wrap">
          <table className="lf-table">
            <thead>
              <tr>
                <th className="lf-c-check">
                  <input
                    type="checkbox"
                    className="lf-check"
                    aria-label="Select all results"
                    checked={allSelected}
                    disabled={eligible.length === 0 || adding}
                    onChange={(e) => {
                      const on = e.target.checked;
                      setSelected((prev) => {
                        const next = { ...prev };
                        eligible.forEach((r) => { if (on) next[r.id] = true; else delete next[r.id]; });
                        return next;
                      });
                    }}
                  />
                </th>
                <th>Business name</th><th>Category</th><th>Area</th><th>Rating</th><th>Owner name</th><th>Phone</th><th>Email &middot; verified</th><th>Website &middot; social</th><th>AI research brief</th><th>Outreach line</th>
              </tr>
            </thead>
            <tbody>
              {job.results.map((r) => {
                const added = rowAdded(r);
                const sel = selected[r.id] === true && !added;
                const phoneDigits = r.phone.replace(/[^+\d]/g, "");
                return (
                  <tr key={r.id} className={"lf-row" + (sel ? " is-sel" : "") + (added ? " is-added" : "")}>
                    <td className="lf-c-check" data-label="Select">
                      <div className="lf-cell">
                        <input
                          type="checkbox"
                          className="lf-check lf-rowcheck"
                          aria-label={"Select " + r.name}
                          checked={sel}
                          disabled={added || adding}
                          onChange={(e) => setSelected((prev) => ({ ...prev, [r.id]: e.target.checked }))}
                        />
                      </div>
                    </td>
                    <td data-label="Business"><div className="lf-cell lf-biz"><b>{r.name}</b>{added ? <small><span className="lf-chip done">Added to leads</span></small> : null}</div></td>
                    <td data-label="Category"><div className="lf-cell">{r.category ? r.category : DASH}</div></td>
                    <td data-label="Area"><div className="lf-cell">{r.area ? r.area : DASH}</div></td>
                    <td data-label="Rating">
                      <div className="lf-cell">
                        {r.rating === null ? DASH : (
                          <span className="lf-rating"><i>&#9733;</i>{r.rating.toFixed(1)}{r.reviews !== null ? <small>({r.reviews})</small> : null}</span>
                        )}
                      </div>
                    </td>
                    <td data-label="Owner name"><div className="lf-cell">{r.owner ? r.owner : DASH}</div></td>
                    <td data-label="Phone"><div className="lf-cell">{r.phone ? <a className="lf-tel" href={"tel:" + phoneDigits}>{r.phone}</a> : DASH}</div></td>
                    <td data-label="Email & verified">
                      <div className="lf-cell lf-email">
                        {r.email ? (<><a href={"mailto:" + r.email}>{r.email}</a><span className={"lf-badge v-" + r.emailStatus}>{r.emailStatus}</span></>) : DASH}
                      </div>
                    </td>
                    <td data-label="Website & social">
                      <div className="lf-cell lf-links">
                        {r.links.length ? r.links.map((l) => (
                          <a key={l.url} className="lf-link" href={l.url} target="_blank" rel="noopener noreferrer">{l.label}</a>
                        )) : DASH}
                      </div>
                    </td>
                    <td data-label="AI research brief"><div className="lf-cell">{r.brief ? <span className="lf-brief" title={r.brief}>{r.brief}</span> : DASH}</div></td>
                    <td data-label="Outreach line"><div className="lf-cell">{r.outreach ? <p className="lf-outreach">{r.outreach}</p> : DASH}</div></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      );
    }
  }

  let jobsBody: ReactNode;
  if (jobsState === "loading") {
    jobsBody = <LoadingLine text="Purane jobs load ho rahe hain..." />;
  } else if (jobsState === "pending") {
    const raw: LeadFinderError = jobsErr ?? { kind: "pending", status: null, title: "Backend pending", detail: "" };
    const info: LeadFinderError = raw.kind === "config"
      ? { ...raw, title: "Backend pending / key configured nahi" }
      : { ...raw, title: "Purane jobs", detail: "Backend pending / key configured nahi - jobs list API abhi nahi hai. API aur provider key aane par purane jobs yahan dikhenge." };
    jobsBody = <InfoBox info={info} />;
  } else if (jobsState === "error") {
    jobsBody = <InfoBox info={jobsErr ?? { kind: "error", status: null, title: "API error", detail: "Jobs list nahi mil payi." }} />;
  } else if (!jobs.length) {
    jobsBody = <EmptyBox title="Abhi koi job nahi">Pehla Lead Finder job upar form se chalao - uska status aur counts yahan dikhenge.</EmptyBox>;
  } else {
    jobsBody = (
      <div className="lf-jobs">
        {jobs.map((j) => {
          const active = activeId !== null && String(activeId) === String(j.id);
          const title = [j.business_type || "Lead Finder job", j.area].filter((x) => !!x).join(" · ");
          const meta: string[] = [];
          meta.push(j.radius_km !== null ? j.radius_km + " km radius" : "Radius —");
          meta.push(j.limit !== null ? "limit " + j.limit : "Limit —");
          if (j.created_at) meta.push(fmtJobDate(j.created_at));
          if (j.id) meta.push("Job #" + j.id);
          const c = j.counts;
          return (
            <article key={j.id || title} className={"lf-job" + (active ? " is-active" : "")}>
              <div className="lf-job-top"><b>{title}</b><span className={"lf-chip " + jobChipTone(j.status)}>{prettyStatus(j.status)}</span></div>
              <p className="lf-job-meta">{meta.join(" · ")}</p>
              <div className="lf-job-counts">
                <span className="lf-jc"><b>{c.businesses === null ? "—" : c.businesses}</b>businesses</span>
                <span className="lf-jc ok"><b>{c.emails_valid === null ? "—" : c.emails_valid}</b>emails valid</span>
                <span className="lf-jc bad"><b>{c.emails_invalid === null ? "—" : c.emails_invalid}</b>emails invalid</span>
                <span className="lf-jc"><b>{c.emails_unknown === null ? "—" : c.emails_unknown}</b>emails unknown</span>
                {c.emails_risky !== null && c.emails_risky > 0 ? <span className="lf-jc warn"><b>{c.emails_risky}</b>emails risky</span> : null}
              </div>
              <div className="lf-job-foot">
                <button className="lf-btn ghost small" type="button" disabled={!j.id} onClick={() => { if (j.id) openJob(j.id); }}>{active ? "Active job" : "Open job"}</button>
              </div>
            </article>
          );
        })}
      </div>
    );
  }

  /* --------------------------------------------------------------- render */
  return (
    <div className="lf-page">
      <section className="lf-hero">
        <div className="lf-hero-copy">
          <span className="lf-kicker">Prospecting &middot; Lead Finder</span>
          <h1>Apne area ke businesses dhoondo, AI se qualified karo.</h1>
          <p>Business type, area aur radius do. Lead Finder Google Maps par businesses dhundta hai, website aur social profiles kholta hai, contact details nikalta hai, email verify karta hai, phir AI research brief aur ek personal outreach line banata hai.</p>
        </div>
        <div className="lf-hero-side">
          <Pill tone={sourceTone} text={sourceText} />
          <span className="lf-hero-note">Live data sirf API se aata hai. Jo contract abhi nahi hai woh saaf <strong>Backend pending</strong> dikhta hai.</span>
        </div>
      </section>

      <section className="lf-card lf-form-card" aria-labelledby="lfFormTitle">
        <div className="lf-card-head">
          <div>
            <h2 id="lfFormTitle">Naya Lead Finder job</h2>
            <p className="lf-note">Google Maps discover se delivered tak chhe stages. Limit default 25 hai.</p>
          </div>
          <span className="lf-chip muted">Job create</span>
        </div>
        <form id="lfForm" className="lf-form" noValidate onSubmit={onSubmit}>
          <label className="lf-field lf-f-type" htmlFor="lfType">
            <span>Business type</span>
            <input id="lfType" name="business_type" type="text" autoComplete="off" placeholder="dental clinic" maxLength={80} required value={type} aria-invalid={invalid.type ? "true" : undefined} onChange={(e) => setType(e.target.value)} />
          </label>
          <label className="lf-field lf-f-area" htmlFor="lfArea">
            <span>Area / locality</span>
            <input id="lfArea" name="area" type="text" autoComplete="off" placeholder="Vijay Nagar, Indore" maxLength={120} required value={area} aria-invalid={invalid.area ? "true" : undefined} onChange={(e) => setArea(e.target.value)} />
          </label>
          <label className="lf-field lf-f-radius" htmlFor="lfRadius">
            <span>Radius (km)</span>
            <input id="lfRadius" name="radius_km" type="number" inputMode="decimal" min={1} max={50} step={1} required value={radius} aria-invalid={invalid.radius ? "true" : undefined} onChange={(e) => setRadius(e.target.value)} />
          </label>
          <label className="lf-field lf-f-limit" htmlFor="lfLimit">
            <span>Limit</span>
            <input id="lfLimit" name="limit" type="number" inputMode="numeric" min={1} max={100} step={1} required value={limit} aria-invalid={invalid.limit ? "true" : undefined} onChange={(e) => setLimit(e.target.value)} />
          </label>
          <div className="lf-form-foot">
            <button className="lf-btn primary" id="lfSubmit" type="submit" disabled={submitting}>{submitting ? "Creating job…" : <>Find leads <span aria-hidden="true">&rarr;</span></>}</button>
            {formMsg ? <p className={"lf-form-msg " + formMsg.tone} id="lfFormMsg" role="status" aria-live="polite">{formMsg.text}</p> : null}
          </div>
        </form>
      </section>

      <section className="lf-card" aria-labelledby="lfProgressTitle">
        <div className="lf-card-head">
          <div>
            <h2 id="lfProgressTitle">Job progress</h2>
            <p className="lf-note" id="lfProgressSub">{progressSub}</p>
          </div>
          <Pill tone={progressPillTone} text={progressPillText} />
        </div>
        <div id="lfProgress" className="lf-progress">{progressBody}</div>
      </section>

      <section className="lf-card" aria-labelledby="lfResultsTitle">
        <div className="lf-card-head lf-res-head">
          <div>
            <h2 id="lfResultsTitle">Results</h2>
            <p className="lf-note" id="lfResultsSub">{resultsSub}</p>
          </div>
          <div className="lf-res-actions">
            <span className="lf-selcount" id="lfSelCount">{selectedIds.length} selected</span>
            <button className="lf-btn ghost" id="lfAddBtn" type="button" disabled={!(job && jobState === "ready" && selectedIds.length > 0 && !adding)} onClick={onAddToLeads}>
              {adding ? "Adding..." : selectedIds.length > 0 ? "Add to leads (" + selectedIds.length + ")" : "Add to leads"}
            </button>
          </div>
        </div>
        {addNote ? <p className={"lf-addnote " + addNote.tone} id="lfAddNote" role="status" aria-live="polite">{addNote.text}</p> : null}
        <div id="lfResults" className="lf-results">{resultsBody}</div>
      </section>

      <section className="lf-card" aria-labelledby="lfJobsTitle">
        <div className="lf-card-head">
          <div>
            <h2 id="lfJobsTitle">Purane jobs</h2>
            <p className="lf-note">Har job ka status aur counts: businesses, emails valid / invalid / unknown.</p>
          </div>
          <button className="lf-btn ghost small" id="lfJobsRefresh" type="button" onClick={() => { void reloadJobs(false); }}>Refresh</button>
        </div>
        <div id="lfJobs" className="lf-jobs">{jobsBody}</div>
      </section>

      <p className="lf-foot-note">Lead Finder ek UI screen hai. Business, email aur research data sirf backend API se aata hai; is page par koi mock ya dummy result nahi dikhaya jata.</p>
    </div>
  );
}
