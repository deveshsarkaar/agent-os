/* Lead Finder - prospecting screen (legacy web). Live data only from /api/lead-finder/*; missing contracts show honest Backend pending states. */
(function () {
  "use strict";

  var API = "/api/lead-finder";
  var POLL_MS = 3000;
  var MAX_POLLS = 100;
  var STAGES = [
    { key: "discover", label: "Google Maps discover" },
    { key: "visit", label: "Website/social visit" },
    { key: "extract", label: "Contact extract" },
    { key: "verify", label: "Email verify" },
    { key: "research", label: "AI research" },
    { key: "delivered", label: "Delivered" }
  ];

  var state = {
    jobsState: "loading",
    jobs: [],
    jobsErr: null,
    activeId: null,
    jobState: "idle",
    job: null,
    jobErr: null,
    selected: {},
    addedIds: {},
    adding: false,
    addNote: null,
    submitting: false,
    pollTimer: null,
    pollCount: 0
  };
  var openSeq = 0;

  function $(id) { return document.getElementById(id); }
  function esc(v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, function (c) {
      return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c];
    });
  }
  function isObj(v) { return v !== null && typeof v === "object" && !Array.isArray(v); }
  function canon(v) { return String(v == null ? "" : v).trim().toLowerCase().replace(/[\s-]+/g, "_"); }
  function getPath(o, path) {
    var parts = String(path).split("."), cur = o;
    for (var i = 0; i < parts.length; i++) {
      if (cur === null || cur === undefined) return undefined;
      cur = cur[parts[i]];
    }
    return cur;
  }
  function firstValue(o, paths) {
    if (!o || typeof o !== "object") return null;
    for (var i = 0; i < paths.length; i++) {
      var v = getPath(o, paths[i]);
      if (v !== undefined && v !== null && v !== "") return v;
    }
    return null;
  }
  function firstText(o, paths) {
    var v = firstValue(o, paths);
    if (v === null || typeof v === "object") return "";
    return String(v).trim();
  }
  function firstNumber(o, paths) {
    var v = firstValue(o, paths);
    if (v === null || typeof v === "object" || typeof v === "boolean") return null;
    var n = Number(v);
    return isFinite(n) ? n : null;
  }
  function prettyStatus(s) {
    var t = String(s == null ? "" : s).replace(/_/g, " ").trim();
    if (!t) return "unknown";
    return t.charAt(0).toUpperCase() + t.slice(1);
  }
  function fmtDateTime(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso);
    try {
      return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) + ", " +
        d.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });
    } catch (e) { return String(iso); }
  }

  /* ------------------------------------------------------------- api */
  function getToken() {
    try {
      if (typeof window.apiToken === "function") {
        var live = window.apiToken();
        if (live) return String(live).replace(/^Bearer\s+/i, "").trim();
      }
    } catch (e) {}
    try {
      var keys = ["api_token", "token", "access_token", "auth_token"];
      for (var i = 0; i < keys.length; i++) {
        var found = window.localStorage.getItem(keys[i]) || window.sessionStorage.getItem(keys[i]);
        if (found) return String(found).replace(/^Bearer\s+/i, "").trim();
      }
    } catch (e2) {}
    return "";
  }

  function api(path, opts) {
    opts = opts || {};
    var headers = { Accept: "application/json" };
    var token = getToken();
    if (token) headers.Authorization = "Bearer " + token;
    var init = { method: opts.method || "GET", headers: headers, cache: "no-store" };
    if (opts.body !== undefined) {
      headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(opts.body);
    }
    return fetch(path, init).then(function (res) {
      return res.text().then(function (text) {
        var data = null;
        if (text) { try { data = JSON.parse(text); } catch (e) {} }
        if (!res.ok) {
          var detail = data && (data.detail || data.message || data.error);
          if (detail && typeof detail !== "string") detail = JSON.stringify(detail);
          var err = new Error(detail || ("HTTP " + res.status));
          err.status = res.status;
          throw err;
        }
        return data;
      });
    });
  }

  function errorInfo(err) {
    var status = err && typeof err.status === "number" ? err.status : -1;
    var detail = err && err.message ? String(err.message) : "Request failed";
    var lower = detail.toLowerCase();
    if (status === 401 || status === 403) {
      return { kind: "auth", tone: "bad", title: "Sign in chahiye (HTTP " + status + ")", detail: "Workspace session se sign in karke page reload karo. " + detail };
    }
    if (status === 404 || status === 405 || status === 501) {
      return { kind: "pending", tone: "warn", title: "Backend pending", detail: "Lead Finder API abhi backend me nahi hai (HTTP " + status + "). API aane par ye screen khud live ho jayegi." };
    }
    if (/api[_ ]?key|not configured|configured nahi|missing key|no key|key missing|credential|provider key|google key|maps key/i.test(lower)) {
      return { kind: "config", tone: "warn", title: "Backend pending / key configured nahi", detail: detail };
    }
    if (status === -1 && err && err.name === "TypeError") {
      return { kind: "error", tone: "bad", title: "API tak nahi pahuncha", detail: "Network request fail hui: " + detail };
    }
    return { kind: "error", tone: "bad", title: "API error" + (status > 0 ? " (HTTP " + status + ")" : ""), detail: detail };
  }
  function isPendingKind(info) { return !!info && (info.kind === "pending" || info.kind === "config"); }

  /* ------------------------------------------------------- normalizers */
  function normJobStatus(raw) {
    var s = canon(raw);
    if (!s) return "";
    if (["pending", "queued", "created", "new", "scheduled", "waiting"].indexOf(s) !== -1) return "pending";
    if (["running", "in_progress", "processing", "active", "working", "discovering", "enriching", "started"].indexOf(s) !== -1) return "running";
    if (["done", "completed", "complete", "finished", "success", "succeeded", "delivered", "ready"].indexOf(s) !== -1) return "done";
    if (["blocked", "failed", "error", "errored", "cancelled", "canceled", "stopped", "partial"].indexOf(s) !== -1) return "blocked";
    return s;
  }
  function normStageStatus(raw) {
    var s = canon(raw);
    if (!s) return "pending";
    if (["pending", "queued", "waiting", "todo", "not_started", "scheduled"].indexOf(s) !== -1) return "pending";
    if (["running", "in_progress", "active", "processing", "working", "started", "busy"].indexOf(s) !== -1) return "running";
    if (["done", "completed", "complete", "success", "succeeded", "ok", "finished", "passed"].indexOf(s) !== -1) return "done";
    if (["blocked", "failed", "fail", "error", "errored", "denied", "unavailable", "rate_limited", "no_key", "missing_key", "stopped"].indexOf(s) !== -1) return "blocked";
    return "other";
  }
  function stageTone(status) {
    if (status === "done") return "done";
    if (status === "running") return "running";
    if (status === "blocked") return "blocked";
    if (status === "other") return "muted";
    return "pending";
  }
  function stageKeyFor(name, idx) {
    var s = canon(name);
    if (s) {
      if (s.indexOf("research") !== -1 || s === "ai" || s.indexOf("ai_") === 0) return "research";
      if (s.indexOf("discover") !== -1 || s.indexOf("google") !== -1 || s.indexOf("maps") !== -1 || s === "search" || s.indexOf("search_") === 0) return "discover";
      if (s.indexOf("visit") !== -1 || s.indexOf("website") !== -1 || s.indexOf("social") !== -1 || s.indexOf("enrich") !== -1) return "visit";
      if (s.indexOf("extract") !== -1 || s.indexOf("contact") !== -1) return "extract";
      if (s.indexOf("verif") !== -1 || s.indexOf("email") !== -1) return "verify";
      if (s.indexOf("deliver") !== -1) return "delivered";
      return "";
    }
    if (idx >= 0 && idx < STAGES.length) return STAGES[idx].key;
    return "";
  }
  function normStages(raw) {
    var container = firstValue(raw, ["stages", "progress.stages", "steps", "pipeline"]);
    var byKey = {};
    if (Array.isArray(container)) {
      container.forEach(function (item, idx) {
        if (isObj(item)) {
          var nm = firstText(item, ["key", "id", "stage", "name", "label", "title"]);
          var k = stageKeyFor(nm, nm ? -1 : idx);
          if (k && !byKey[k]) byKey[k] = item;
        }
      });
    } else if (isObj(container)) {
      Object.keys(container).forEach(function (k) {
        var kk = stageKeyFor(k, -1);
        if (!kk) return;
        var val = container[k];
        byKey[kk] = isObj(val) ? val : { status: val };
      });
    }
    return STAGES.map(function (def) {
      var it = byKey[def.key];
      if (!it) {
        return { key: def.key, label: def.label, count: null, status: "pending", rawStatus: "", reason: "Abhi shuru nahi hua." };
      }
      var rawStatus = firstText(it, ["status", "state"]);
      var status = normStageStatus(rawStatus);
      var count = firstNumber(it, ["count", "total", "found", "processed", "results_count", "items_count", "counts.found", "counts.total", "counts.count"]);
      var reason = firstText(it, ["reason", "blocked_reason", "block_reason", "error", "message", "detail", "note"]);
      if (status === "blocked" && !reason) reason = "Blocked - backend ne is stage ka reason nahi bheja.";
      else if (status === "pending" && !reason) reason = "Abhi shuru nahi hua.";
      else if (status === "running" && !reason) reason = "Chal raha hai...";
      return { key: def.key, label: def.label, count: count, status: status, rawStatus: rawStatus || "unknown", reason: reason };
    });
  }
  function safeUrl(raw) {
    if (typeof raw !== "string") return "";
    var u = raw.trim();
    if (!u) return "";
    if (u.indexOf("//") === 0) u = "https:" + u;
    if (!/^https?:\/\//i.test(u)) u = "https://" + u;
    try {
      var parsed = new URL(u);
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return "";
      if (parsed.hostname.indexOf(".") === -1) return "";
      return parsed.href;
    } catch (e) { return ""; }
  }
  function labelFromUrl(u) {
    try {
      var h = new URL(u).hostname.toLowerCase().replace(/^www\./, "");
      if (h.indexOf("linkedin.") === 0) return "LinkedIn";
      if (h.indexOf("instagram.") === 0) return "Instagram";
      if (h.indexOf("facebook.") === 0) return "Facebook";
      if (h === "x.com" || h.indexOf("twitter.") === 0) return "X";
      if (h.indexOf("youtube.") === 0 || h === "youtu.be") return "YouTube";
      if (h === "wa.me" || h.indexOf("whatsapp.") === 0) return "WhatsApp";
      if (h.indexOf("threads.") === 0) return "Threads";
      if (h.indexOf("google.") === 0) return "Google";
      var first = h.split(".")[0];
      return first ? first.charAt(0).toUpperCase() + first.slice(1) : "Link";
    } catch (e) { return "Link"; }
  }
  function collectLinks(r) {
    var out = [], seen = {};
    function add(label, urlRaw) {
      var u = safeUrl(urlRaw);
      if (!u || seen[u]) return;
      seen[u] = true;
      out.push({ label: label || labelFromUrl(u), url: u });
    }
    var websiteRaw = firstValue(r, ["website", "website_url", "site_url", "homepage"]);
    if (isObj(websiteRaw)) websiteRaw = firstText(websiteRaw, ["url", "href"]);
    add("Website", typeof websiteRaw === "string" ? websiteRaw : "");
    var sObj = firstValue(r, ["socials", "social_links", "social", "profiles", "links"]);
    if (Array.isArray(sObj)) {
      sObj.forEach(function (it) {
        if (typeof it === "string") add("", it);
        else if (isObj(it)) add(firstText(it, ["label", "type", "network", "name", "platform"]), firstText(it, ["url", "href", "link"]));
      });
    } else if (isObj(sObj)) {
      ["linkedin", "instagram", "facebook", "twitter", "x", "youtube", "whatsapp", "threads"].forEach(function (k) {
        var val = sObj[k];
        if (typeof val === "string") add("", val);
        else if (isObj(val)) add(firstText(val, ["label", "name", "network"]), firstText(val, ["url", "href", "link"]));
      });
    }
    [["linkedin_url", "linkedin_url"], ["linkedin", "linkedin"], ["instagram_url", "instagram_url"], ["facebook_url", "facebook_url"], ["twitter_url", "twitter_url"], ["youtube_url", "youtube_url"]].forEach(function (pair) {
      var v = firstValue(r, [pair[1]]);
      if (typeof v === "string") add("", v);
    });
    return out;
  }
  function normalizeEmailStatus(raw, hasEmail) {
    if (raw === true) return "valid";
    if (raw === false) return "unknown";
    var s = canon(raw);
    if (!s) return "unknown";
    if (["valid", "verified", "deliverable", "ok", "good", "safe", "passed", "pass"].indexOf(s) !== -1) return "valid";
    if (["risky", "risk", "catch_all", "catchall", "accept_all", "role", "role_based", "disposable", "uncertain", "maybe", "greylisted", "low_confidence"].indexOf(s) !== -1) return "risky";
    if (["invalid", "undeliverable", "bounced", "bad", "rejected", "fail", "failed", "not_valid", "dead"].indexOf(s) !== -1) return "invalid";
    return "unknown";
  }
  function normResult(r, index) {
    r = isObj(r) ? r : {};
    var contacts = isObj(r.contacts) ? r.contacts : {};
    var id = firstText(r, ["id", "result_id", "business_id", "place_id"]) || ("row-" + index);
    var name = firstText(r, ["business_name", "name", "title", "display_name", "company_name"]) || "Unnamed business";
    var category = firstText(r, ["category", "primary_category", "category_name", "type"]);
    if (!category && Array.isArray(r.categories) && r.categories.length) category = String(r.categories[0]);
    if (!category && Array.isArray(r.types) && r.types.length) category = String(r.types[0]);
    var area = firstText(r, ["area", "locality", "city", "formatted_address", "address", "address_text"]);
    var rating = firstNumber(r, ["rating", "google_rating", "stars"]);
    var reviews = firstNumber(r, ["reviews_count", "review_count", "user_ratings_total", "ratings_count", "reviews"]);
    var owner = firstText(r, ["owner_name", "owner", "owner.name", "contact_name", "decision_maker"]) || firstText(contacts, ["owner_name", "owner", "name"]);
    var phone = firstText(r, ["phone", "phone_number", "formatted_phone_number", "mobile", "owner_phone"]) || firstText(contacts, ["phone", "phone_number", "mobile"]);
    var email = firstText(r, ["email", "owner_email", "contact_email"]) || firstText(contacts, ["email"]);
    var evRaw = firstValue(r, ["email_status", "email_verified", "email_verdict", "verification", "verify_status", "email.status", "email.status_label"]);
    if (evRaw === null) evRaw = firstValue(contacts, ["email_status", "status", "verified"]);
    if (isObj(evRaw)) evRaw = firstText(evRaw, ["status", "verdict", "result", "label"]);
    var emailStatus = normalizeEmailStatus(evRaw, !!email);
    var brief = firstText(r, ["ai_research_brief", "research_brief", "ai_brief", "brief", "ai_summary", "summary", "research.brief", "ai_research.brief"]);
    var outreach = firstText(r, ["suggested_outreach", "outreach_line", "personal_outreach", "personalised_outreach", "personalized_outreach", "suggested_line", "outreach.suggested_line", "ai_research.suggested_outreach"]);
    var addedRaw = firstValue(r, ["added_to_leads", "added", "is_added", "in_leads"]);
    return {
      id: id, name: name, category: category, area: area, rating: rating, reviews: reviews,
      owner: owner, phone: phone, email: email, emailStatus: emailStatus,
      links: collectLinks(r), brief: brief, outreach: outreach, added: addedRaw === true
    };
  }
  function countFrom(raw, c, keys) {
    for (var i = 0; i < keys.length; i++) {
      var k = keys[i];
      var v = c[k];
      if (v === undefined || v === null) v = raw[k];
      if (typeof v === "number" && isFinite(v)) return v;
      if (typeof v === "string" && v.trim() !== "" && isFinite(Number(v))) return Number(v);
    }
    return null;
  }
  function countsFor(raw) {
    var c = isObj(raw.counts) ? raw.counts : {};
    return {
      businesses: countFrom(raw, c, ["businesses", "businesses_count", "business_count", "total_businesses", "businesses_found", "total"]),
      emails_valid: countFrom(raw, c, ["emails_valid", "valid_emails", "email_valid", "emails_valid_count", "valid"]),
      emails_risky: countFrom(raw, c, ["emails_risky", "risky_emails", "risky"]),
      emails_invalid: countFrom(raw, c, ["emails_invalid", "invalid_emails", "email_invalid", "emails_invalid_count", "invalid"]),
      emails_unknown: countFrom(raw, c, ["emails_unknown", "unknown_emails", "emails_unverified", "unknown"])
    };
  }
  function normalizeJob(raw, opts) {
    opts = opts || {};
    raw = isObj(raw) ? raw : {};
    var id = firstText(raw, ["id", "job_id", "jobId", "uuid"]) || opts.fallbackId || "";
    var statusRaw = firstText(raw, ["status", "state", "job_status"]);
    var status = normJobStatus(statusRaw) || (opts.assumeQueued ? "pending" : "");
    var stages = normStages(raw);
    var resultsRaw = firstValue(raw, ["results", "leads", "items", "businesses", "rows"]);
    var results = Array.isArray(resultsRaw) ? resultsRaw.filter(isObj).map(normResult) : [];
    var counts = countsFor(raw);
    if (results.length) {
      if (counts.businesses === null) counts.businesses = results.length;
      var hasAnyEmail = counts.emails_valid !== null || counts.emails_risky !== null || counts.emails_invalid !== null || counts.emails_unknown !== null;
      if (!hasAnyEmail) {
        var v = 0, ri = 0, inv = 0, un = 0;
        results.forEach(function (r) {
          if (r.emailStatus === "valid") v++;
          else if (r.emailStatus === "risky") ri++;
          else if (r.emailStatus === "invalid") inv++;
          else un++;
        });
        counts.emails_valid = v; counts.emails_risky = ri; counts.emails_invalid = inv; counts.emails_unknown = un;
      }
    }
    return {
      id: id, status: status, statusRaw: statusRaw,
      business_type: firstText(raw, ["business_type", "business", "query", "keyword", "category", "search_query"]),
      area: firstText(raw, ["area", "locality", "location", "city", "search_area"]),
      radius_km: firstNumber(raw, ["radius_km", "radius", "distance_km"]),
      limit: firstNumber(raw, ["limit", "requested_limit", "max_results"]),
      created_at: firstText(raw, ["created_at", "created", "started_at", "submitted_at"]),
      stages: stages, results: results, counts: counts
    };
  }
  function normalizeJobsResponse(data) {
    var list = Array.isArray(data) ? data : firstValue(data, ["jobs", "items", "results", "data", "data.jobs", "data.items"]);
    if (!Array.isArray(list)) return [];
    return list.filter(isObj).map(function (raw) { return normalizeJob(raw, {}); });
  }
  function isRunning(job) {
    if (!job) return false;
    var s = canon(job.status);
    if (["done", "completed", "complete", "finished", "success", "succeeded", "delivered", "blocked", "failed", "error", "cancelled", "canceled", "partial"].indexOf(s) !== -1) return false;
    if (["pending", "queued", "created", "new", "running", "in_progress", "processing", "active", "working"].indexOf(s) !== -1) return true;
    return job.stages.some(function (st) { return st.status === "running"; });
  }

  /* --------------------------------------------------------- fragments */
  function pendingHtml(title, detail) {
    return '<div class="lf-pending" role="status"><span class="lf-chip warn">Backend pending</span><b>' + esc(title) + '</b><p>' + esc(detail) + '</p></div>';
  }
  function errorHtml(title, detail) {
    return '<div class="lf-errorbox" role="alert"><span class="lf-chip blocked">API error</span><b>' + esc(title) + '</b><p>' + esc(detail) + '</p></div>';
  }
  function infoHtml(info) {
    if (!info) return "";
    if (info.kind === "error" || info.kind === "auth") return errorHtml(info.title, info.detail);
    return pendingHtml(info.title, info.detail);
  }
  function emptyHtml(title, detail) {
    return '<div class="lf-empty"><b>' + esc(title) + '</b><p>' + esc(detail) + '</p></div>';
  }
  function loadingHtml(text) {
    return '<div class="lf-loading" role="status"><span class="lf-spinner" aria-hidden="true"></span><span>' + esc(text) + '</span></div>';
  }
  function dash() { return '<span class="lf-muted">&mdash;</span>'; }
  function setPill(el, tone, text) {
    if (!el) return;
    el.className = "lf-pill " + (tone || "muted");
    el.textContent = text;
  }
  function stagesHtml(stages) {
    return '<ol class="lf-stages" aria-label="Lead Finder job stages">' + stages.map(function (st, i) {
      var tone = stageTone(st.status);
      var cls = st.status === "other" ? "other" : st.status;
      var chipText = st.status === "other" ? (st.rawStatus || "unknown") : st.status;
      return '<li class="lf-stage st-' + cls + '">' +
        '<div class="lf-stage-top"><span class="lf-stage-num">' + (i + 1) + '</span><span class="lf-chip ' + tone + '">' + esc(chipText) + '</span></div>' +
        '<b class="lf-stage-label">' + esc(st.label) + '</b>' +
        '<div class="lf-stage-count"><strong>' + (st.count === null ? "&mdash;" : esc(String(st.count))) + '</strong><em>count</em></div>' +
        (st.reason ? '<p class="lf-stage-reason">' + esc(st.reason) + '</p>' : '') +
        '</li>';
    }).join("") + '</ol>';
  }
  function defaultStagesHtml(reason) {
    return stagesHtml(STAGES.map(function (d) {
      return { key: d.key, label: d.label, count: null, status: "pending", rawStatus: "", reason: reason };
    }));
  }
  function jobStatusTone(status) {
    var s = canon(status);
    if (s === "done") return "good";
    if (s === "running") return "info";
    if (s === "pending") return "warn";
    if (s === "blocked") return "bad";
    return "muted";
  }
  function jobMetaText(job) {
    var parts = [];
    parts.push(job.business_type || "Business type —");
    parts.push(job.area || "Area —");
    parts.push(job.radius_km !== null ? job.radius_km + " km radius" : "Radius —");
    parts.push(job.limit !== null ? "limit " + job.limit : "Limit —");
    if (job.created_at) parts.push(fmtDateTime(job.created_at));
    return parts.join(" \u00b7 ");
  }

  /* ----------------------------------------------------------- renders */
  function renderSource() {
    var el = $("lfSource");
    if (state.jobsState === "loading") setPill(el, "muted", "Lead Finder API check ho raha hai...");
    else if (state.jobsState === "ready") setPill(el, "good", "Live \u00b7 Lead Finder API connected");
    else if (state.jobsState === "pending") setPill(el, "warn", "Backend pending \u00b7 API abhi nahi");
    else setPill(el, "bad", "Lead Finder API error");
  }

  function renderProgress() {
    var sub = $("lfProgressSub"), pill = $("lfJobPill"), box = $("lfProgress");
    if (!sub || !pill || !box) return;
    if (state.jobState === "loading") {
      setPill(pill, "info", "Loading...");
      sub.textContent = "Job details load ho rahe hain...";
      box.innerHTML = loadingHtml("Job details load ho rahe hain...");
      return;
    }
    if (state.jobState === "pending" || state.jobState === "error") {
      var info = state.jobErr || { kind: "error", title: "API error", detail: "Job details nahi mil payi." };
      var bad = info.kind === "error" || info.kind === "auth";
      setPill(pill, bad ? "bad" : "warn", bad ? "API error" : "Backend pending");
      sub.textContent = bad ? "Job detail API ne error diya." : "Job API abhi jawab nahi de rahi - stages backend se aate hain.";
      box.innerHTML = infoHtml(info) + defaultStagesHtml(bad ? "Job API error ki wajah se status nahi mila." : "Backend pending - job API ke bina stage status nahi milta.");
      return;
    }
    var job = state.job;
    if (!job) {
      setPill(pill, "muted", "No job");
      sub.textContent = "Koi active job nahi. Form se naya job chalao ya neeche purane job kholo.";
      box.innerHTML = defaultStagesHtml("Naya job chalao ya purana job kholo.");
      return;
    }
    setPill(pill, jobStatusTone(job.status), prettyStatus(job.status));
    sub.textContent = "Job" + (job.id ? " #" + job.id : "") + " \u00b7 " + jobMetaText(job);
    var strip = '<div class="lf-job-strip"><b>' + esc(job.business_type || "Lead Finder job") + '</b>' +
      '<span>' + esc(job.area || "Area —") + '</span>' +
      '<span>' + esc(job.radius_km !== null ? job.radius_km + " km radius" : "Radius —") + '</span>' +
      '<span>' + esc(job.limit !== null ? "limit " + job.limit : "Limit —") + '</span>' +
      (job.created_at ? '<span>' + esc(fmtDateTime(job.created_at)) + '</span>' : '') +
      '<span>ID ' + esc(job.id || "—") + '</span></div>';
    box.innerHTML = strip + stagesHtml(job.stages) + (isRunning(job) ? '<div class="lf-loading"><span class="lf-spinner" aria-hidden="true"></span><span>Stages chal rahe hain - har 3 second me update hota hai.</span></div>' : '');
  }

  function eligibleResults() {
    var job = state.job;
    if (!job || state.jobState !== "ready") return [];
    return job.results.filter(function (r) { return !isAdded(r); });
  }
  function isAdded(r) { return r.added === true || state.addedIds[r.id] === true; }
  function selectedIds() {
    var job = state.job;
    if (!job || state.jobState !== "ready") return [];
    return job.results.filter(function (r) { return state.selected[r.id] === true && !isAdded(r); }).map(function (r) { return r.id; });
  }
  function rowHtml(r) {
    var added = isAdded(r);
    var sel = state.selected[r.id] === true && !added;
    var ratingHtml = r.rating === null ? dash() : '<span class="lf-rating"><i>&#9733;</i>' + esc(r.rating.toFixed(1)) + (r.reviews !== null ? ' <small>(' + esc(String(r.reviews)) + ')</small>' : '') + '</span>';
    var phoneDigits = r.phone.replace(/[^+\d]/g, "");
    var phoneHtml = r.phone ? '<a class="lf-tel" href="tel:' + esc(phoneDigits) + '">' + esc(r.phone) + '</a>' : dash();
    var emailHtml = r.email ? '<a href="mailto:' + esc(r.email) + '">' + esc(r.email) + '</a><span class="lf-badge v-' + esc(r.emailStatus) + '">' + esc(r.emailStatus) + '</span>' : dash();
    var linksHtml = r.links.length ? r.links.map(function (l) {
      return '<a class="lf-link" href="' + esc(l.url) + '" target="_blank" rel="noopener noreferrer">' + esc(l.label) + '</a>';
    }).join("") : dash();
    var briefHtml = r.brief ? '<span class="lf-brief" title="' + esc(r.brief) + '">' + esc(r.brief) + '</span>' : dash();
    var outreachHtml = r.outreach ? '<p class="lf-outreach">' + esc(r.outreach) + '</p>' : dash();
    return '<tr class="lf-row' + (sel ? " is-sel" : "") + (added ? " is-added" : "") + '" data-id="' + esc(r.id) + '">' +
      '<td class="lf-c-check" data-label="Select"><div class="lf-cell"><input type="checkbox" class="lf-check lf-rowcheck" data-id="' + esc(r.id) + '" aria-label="Select ' + esc(r.name) + '"' + (sel ? " checked" : "") + (added || state.adding ? " disabled" : "") + '></div></td>' +
      '<td data-label="Business"><div class="lf-cell lf-biz"><b>' + esc(r.name) + '</b>' + (added ? '<small><span class="lf-chip done">Added to leads</span></small>' : '') + '</div></td>' +
      '<td data-label="Category"><div class="lf-cell">' + (r.category ? esc(r.category) : dash()) + '</div></td>' +
      '<td data-label="Area"><div class="lf-cell">' + (r.area ? esc(r.area) : dash()) + '</div></td>' +
      '<td data-label="Rating"><div class="lf-cell">' + ratingHtml + '</div></td>' +
      '<td data-label="Owner name"><div class="lf-cell">' + (r.owner ? esc(r.owner) : dash()) + '</div></td>' +
      '<td data-label="Phone"><div class="lf-cell">' + phoneHtml + '</div></td>' +
      '<td data-label="Email &amp; verified"><div class="lf-cell lf-email">' + emailHtml + '</div></td>' +
      '<td data-label="Website &amp; social"><div class="lf-cell lf-links">' + linksHtml + '</div></td>' +
      '<td data-label="AI research brief"><div class="lf-cell">' + briefHtml + '</div></td>' +
      '<td data-label="Outreach line"><div class="lf-cell">' + outreachHtml + '</div></td>' +
      '</tr>';
  }
  function tableHtml(results) {
    var eligible = eligibleResults();
    var selCount = selectedIds().length;
    var all = eligible.length > 0 && selCount === eligible.length;
    return '<div class="lf-table-wrap"><table class="lf-table">' +
      '<thead><tr>' +
      '<th class="lf-c-check"><input type="checkbox" class="lf-check" id="lfCheckAll" aria-label="Select all results"' + (all ? " checked" : "") + (eligible.length === 0 || state.adding ? " disabled" : "") + '></th>' +
      '<th>Business name</th><th>Category</th><th>Area</th><th>Rating</th><th>Owner name</th><th>Phone</th><th>Email &middot; verified</th><th>Website &middot; social</th><th>AI research brief</th><th>Outreach line</th>' +
      '</tr></thead><tbody>' + results.map(rowHtml).join("") + '</tbody></table></div>';
  }

  function renderResults() {
    var box = $("lfResults"), sub = $("lfResultsSub"), selEl = $("lfSelCount"), addBtn = $("lfAddBtn"), noteEl = $("lfAddNote");
    if (!box) return;
    if (noteEl) {
      if (state.addNote && state.addNote.text) {
        noteEl.hidden = false;
        noteEl.className = "lf-addnote " + (state.addNote.tone || "");
        noteEl.textContent = state.addNote.text;
      } else {
        noteEl.hidden = true;
        noteEl.textContent = "";
      }
    }
    var n = selectedIds().length;
    if (selEl) selEl.textContent = n + " selected";
    if (addBtn) {
      addBtn.disabled = !(state.job && state.jobState === "ready" && n > 0 && !state.adding);
      addBtn.textContent = state.adding ? "Adding..." : (n > 0 ? "Add to leads (" + n + ")" : "Add to leads");
    }
    var job = state.job;
    if (state.jobState === "loading") {
      if (sub) sub.textContent = "Job details load ho rahe hain...";
      box.innerHTML = loadingHtml("Results load ho rahe hain...");
      return;
    }
    if (state.jobState === "pending" || state.jobState === "error") {
      if (sub) sub.textContent = "Job API ke jawab par results depend karte hain.";
      box.innerHTML = infoHtml(state.jobErr);
      return;
    }
    if (!job) {
      if (sub) sub.textContent = "Job select karo ya naya job chalao.";
      box.innerHTML = emptyHtml("Abhi koi job select nahi hai", "Upar form se naya job chalao ya purane jobs me se koi job kholo.");
      return;
    }
    if (sub) sub.textContent = jobMetaText(job) + " \u00b7 " + job.results.length + " backend row" + (job.results.length === 1 ? "" : "s");
    if (!job.results.length) {
      box.innerHTML = isRunning(job)
        ? emptyHtml("Results abhi aa rahe hain", "Job chal raha hai - stage counts upar live update ho rahe hain.")
        : emptyHtml("Is job me koi result nahi", "Backend ne is job ke liye koi business row nahi lautaya.");
      return;
    }
    box.innerHTML = tableHtml(job.results);
  }

  function jobCardHtml(j) {
    var active = state.activeId !== null && String(state.activeId) === String(j.id);
    var title = [j.business_type || "Lead Finder job", j.area].filter(function (x) { return !!x; }).join(" \u00b7 ");
    var meta = [];
    meta.push(j.radius_km !== null ? j.radius_km + " km radius" : "Radius —");
    meta.push(j.limit !== null ? "limit " + j.limit : "Limit —");
    if (j.created_at) meta.push(fmtDateTime(j.created_at));
    if (j.id) meta.push("Job #" + j.id);
    function jc(cls, value, label) {
      return '<span class="lf-jc ' + cls + '"><b>' + (value === null ? "&mdash;" : esc(String(value))) + '</b>' + esc(label) + '</span>';
    }
    var c = j.counts;
    var chipTone = jobStatusTone(j.status);
    var chipCls = chipTone === "good" ? "done" : chipTone === "info" ? "running" : chipTone === "bad" ? "blocked" : chipTone;
    return '<article class="lf-job' + (active ? " is-active" : "") + '">' +
      '<div class="lf-job-top"><b>' + esc(title) + '</b><span class="lf-chip ' + chipCls + '">' + esc(prettyStatus(j.status)) + '</span></div>' +
      '<p class="lf-job-meta">' + esc(meta.join(" \u00b7 ")) + '</p>' +
      '<div class="lf-job-counts">' + jc("", c.businesses, "businesses") + jc("ok", c.emails_valid, "emails valid") + jc("bad", c.emails_invalid, "emails invalid") + jc("", c.emails_unknown, "emails unknown") + (c.emails_risky !== null && c.emails_risky > 0 ? jc("warn", c.emails_risky, "emails risky") : "") + '</div>' +
      '<div class="lf-job-foot"><button class="lf-btn ghost small" type="button" data-open-job="' + esc(j.id) + '"' + (j.id ? "" : " disabled") + '>' + (active ? "Active job" : "Open job") + '</button></div>' +
      '</article>';
  }

  function renderJobs() {
    var box = $("lfJobs");
    if (!box) return;
    if (state.jobsState === "loading") { box.innerHTML = loadingHtml("Purane jobs load ho rahe hain..."); return; }
    if (state.jobsState === "pending") {
      var info = state.jobsErr || { kind: "pending", title: "Backend pending", detail: "" };
      var detail = info.kind === "config" ? info.detail : "Backend pending / key configured nahi - jobs list API abhi nahi hai. API aur provider key aane par purane jobs yahan dikhenge.";
      box.innerHTML = pendingHtml(info.kind === "config" ? "Backend pending / key configured nahi" : "Purane jobs", detail);
      return;
    }
    if (state.jobsState === "error") {
      var einfo = state.jobsErr || { title: "API error", detail: "" };
      box.innerHTML = errorHtml(einfo.title, einfo.detail);
      return;
    }
    if (!state.jobs.length) {
      box.innerHTML = emptyHtml("Abhi koi job nahi", "Pehla Lead Finder job upar form se chalao - uska status aur counts yahan dikhenge.");
      return;
    }
    box.innerHTML = state.jobs.map(jobCardHtml).join("");
  }

  function renderForm() {
    var btn = $("lfSubmit");
    if (!btn) return;
    btn.disabled = state.submitting;
    btn.innerHTML = state.submitting ? "Creating job&hellip;" : 'Find leads <span aria-hidden="true">&rarr;</span>';
  }
  function renderAll() { renderSource(); renderProgress(); renderResults(); renderJobs(); renderForm(); }

  function setFormMsg(tone, text) {
    var el = $("lfFormMsg");
    if (!el) return;
    if (!text) { el.hidden = true; el.textContent = ""; return; }
    el.hidden = false;
    el.className = "lf-form-msg " + (tone || "");
    el.textContent = text;
  }

  /* ------------------------------------------------------------ actions */
  function clearTimer() { if (state.pollTimer) { clearTimeout(state.pollTimer); state.pollTimer = null; } }

  async function loadJobs(opts) {
    opts = opts || {};
    if (!opts.silent) { state.jobsState = "loading"; renderJobs(); renderSource(); }
    try {
      var data = await api(API + "/jobs");
      var list = normalizeJobsResponse(data);
      state.jobs = list; state.jobsErr = null; state.jobsState = "ready";
      renderJobs(); renderSource();
      if (state.activeId === null && list.length > 0 && opts.autoOpen !== false && list[0].id) openJob(list[0].id);
    } catch (err) {
      var info = errorInfo(err);
      state.jobs = []; state.jobsErr = info;
      state.jobsState = isPendingKind(info) ? "pending" : "error";
      renderJobs(); renderSource();
    }
  }

  async function openJob(id) {
    id = String(id);
    var seq = ++openSeq;
    clearTimer();
    state.activeId = id; state.job = null; state.jobState = "loading"; state.jobErr = null;
    state.selected = {}; state.addedIds = {}; state.addNote = null; state.pollCount = 0;
    renderProgress(); renderResults(); renderJobs();
    try {
      var data = await api(API + "/jobs/" + encodeURIComponent(id));
      if (seq !== openSeq) return;
      var rawJob = isObj(data) && isObj(data.job) ? data.job : data;
      var job = normalizeJob(rawJob, { fallbackId: id });
      if (!job.id) job.id = id;
      state.job = job; state.jobState = "ready"; state.jobErr = null;
      renderProgress(); renderResults(); renderJobs();
      maybePoll();
    } catch (err) {
      if (seq !== openSeq) return;
      var info = errorInfo(err);
      state.job = null; state.jobErr = info;
      state.jobState = isPendingKind(info) ? "pending" : "error";
      renderProgress(); renderResults(); renderJobs();
    }
  }

  function maybePoll() {
    clearTimer();
    if (!state.job || !isRunning(state.job)) return;
    if (state.pollCount >= MAX_POLLS) return;
    state.pollTimer = setTimeout(refreshJob, POLL_MS);
  }

  async function refreshJob() {
    var id = state.activeId, seq = openSeq;
    if (!id || !state.job) return;
    state.pollCount++;
    try {
      var data = await api(API + "/jobs/" + encodeURIComponent(id));
      if (seq !== openSeq) return;
      var rawJob = isObj(data) && isObj(data.job) ? data.job : data;
      var job = normalizeJob(rawJob, { fallbackId: id });
      if (!job.id) job.id = id;
      state.job = job; state.jobState = "ready"; state.jobErr = null;
      renderProgress(); renderResults();
      if (isRunning(job)) maybePoll();
      else loadJobs({ silent: true, autoOpen: false });
    } catch (err) {
      if (seq === openSeq) state.pollTimer = null;
    }
  }

  function validateForm() {
    var typeEl = $("lfType"), areaEl = $("lfArea"), radiusEl = $("lfRadius"), limitEl = $("lfLimit");
    [typeEl, areaEl, radiusEl, limitEl].forEach(function (el) { if (el) el.removeAttribute("aria-invalid"); });
    var t = typeEl.value.trim();
    if (!t) { typeEl.setAttribute("aria-invalid", "true"); typeEl.focus(); return { error: "Business type likho, jaise dental clinic." }; }
    if (t.length > 80) { typeEl.setAttribute("aria-invalid", "true"); typeEl.focus(); return { error: "Business type 80 characters se chhota rakho." }; }
    var a = areaEl.value.trim();
    if (!a) { areaEl.setAttribute("aria-invalid", "true"); areaEl.focus(); return { error: "Area ya locality likho, jaise Vijay Nagar, Indore." }; }
    var rRaw = radiusEl.value.trim();
    var r = Number(rRaw);
    if (!rRaw || !isFinite(r) || r < 1 || r > 50) { radiusEl.setAttribute("aria-invalid", "true"); radiusEl.focus(); return { error: "Radius 1 se 50 km ke beech rakho." }; }
    var lRaw = limitEl.value.trim();
    var l = Number(lRaw);
    if (!lRaw || !isFinite(l) || Math.floor(l) !== l || l < 1 || l > 100) { limitEl.setAttribute("aria-invalid", "true"); limitEl.focus(); return { error: "Limit 1 se 100 ke beech poora number rakho." }; }
    return { business_type: t, area: a, radius_km: r, limit: l };
  }

  async function onSubmit(ev) {
    ev.preventDefault();
    if (state.submitting) return;
    var input = validateForm();
    if (input.error) { setFormMsg("err", input.error); return; }
    setFormMsg("", "");
    state.submitting = true; renderForm();
    try {
      var data = await api(API + "/jobs", { method: "POST", body: input });
      var rawJob = isObj(data) && isObj(data.job) ? data.job : data;
      var job = normalizeJob(rawJob, { assumeQueued: true });
      if (!job.id) job.id = firstText(data, ["id", "job_id", "jobId"]);
      if (!job.id) throw new Error("Job create hua par response me job id nahi mili.");
      clearTimer();
      openSeq++;
      state.activeId = job.id; state.job = job; state.jobState = "ready"; state.jobErr = null;
      state.selected = {}; state.addedIds = {}; state.addNote = null; state.pollCount = 0;
      state.submitting = false;
      setFormMsg("ok", "Job create ho gaya (#" + job.id + ") - chhe stages neeche live update honge.");
      renderForm(); renderProgress(); renderResults(); renderJobs();
      maybePoll();
      loadJobs({ silent: true, autoOpen: false });
    } catch (err) {
      var info = errorInfo(err);
      state.submitting = false;
      state.activeId = null; state.job = null; state.jobErr = info;
      state.jobState = isPendingKind(info) ? "pending" : "error";
      state.selected = {}; state.addedIds = {}; state.addNote = null;
      setFormMsg(info.tone, isPendingKind(info) ? (info.title + " - naya job abhi create nahi ho sakta. " + info.detail) : info.detail);
      renderForm(); renderProgress(); renderResults();
    }
  }

  async function addToLeads() {
    var job = state.job;
    if (!job || state.jobState !== "ready" || state.adding) return;
    var ids = selectedIds();
    if (!ids.length) return;
    state.adding = true; state.addNote = null;
    renderResults();
    try {
      var data = await api(API + "/jobs/" + encodeURIComponent(job.id) + "/add-to-leads", { method: "POST", body: { result_ids: ids } });
      var addedCount = null;
      if (isObj(data)) {
        if (typeof data.added_count === "number") addedCount = data.added_count;
        else if (Array.isArray(data.added)) addedCount = data.added.length;
        else if (typeof data.added === "number") addedCount = data.added;
        else if (Array.isArray(data.lead_ids)) addedCount = data.lead_ids.length;
        else if (Array.isArray(data.leads)) addedCount = data.leads.length;
      }
      if (addedCount === null) addedCount = ids.length;
      if (addedCount > 0) ids.forEach(function (id) { state.addedIds[id] = true; delete state.selected[id]; });
      var msg = addedCount + " lead" + (addedCount === 1 ? "" : "s") + " me add ho gaye.";
      if (isObj(data) && typeof data.message === "string" && data.message.trim()) msg = data.message.trim();
      if (isObj(data) && Array.isArray(data.skipped) && data.skipped.length) msg += " " + data.skipped.length + " skip hue.";
      state.addNote = { tone: addedCount > 0 ? "ok" : "warn", text: msg };
    } catch (err) {
      var info = errorInfo(err);
      if (isPendingKind(info)) {
        state.addNote = { tone: "warn", text: "Backend pending - add-to-leads endpoint abhi nahi hai. Selection bani hui hai, dobara try kar sakte ho." };
      } else {
        state.addNote = { tone: "err", text: info.title + ": " + info.detail };
      }
    }
    state.adding = false;
    renderResults();
  }

  function setSelected(id, on) {
    if (!id) return;
    if (on) state.selected[id] = true; else delete state.selected[id];
    var rows = document.querySelectorAll("#lfResults tr.lf-row");
    for (var i = 0; i < rows.length; i++) {
      if (rows[i].getAttribute("data-id") === id) rows[i].classList.toggle("is-sel", !!on);
    }
    syncSelection();
  }
  function setAll(on) {
    var elig = eligibleResults();
    elig.forEach(function (r) { if (on) state.selected[r.id] = true; else delete state.selected[r.id]; });
    renderResults();
  }
  function syncSelection() {
    var n = selectedIds().length;
    var selEl = $("lfSelCount"), addBtn = $("lfAddBtn"), all = $("lfCheckAll");
    if (selEl) selEl.textContent = n + " selected";
    if (addBtn) {
      addBtn.disabled = !(state.job && state.jobState === "ready" && n > 0 && !state.adding);
      addBtn.textContent = state.adding ? "Adding..." : (n > 0 ? "Add to leads (" + n + ")" : "Add to leads");
    }
    if (all) {
      var total = eligibleResults().length;
      all.checked = total > 0 && n === total;
      all.indeterminate = n > 0 && n < total;
    }
  }

  function bind() {
    var form = $("lfForm");
    if (form) form.addEventListener("submit", onSubmit);
    var addBtn = $("lfAddBtn");
    if (addBtn) addBtn.addEventListener("click", addToLeads);
    var refresh = $("lfJobsRefresh");
    if (refresh) refresh.addEventListener("click", function () { loadJobs({}); });
    var results = $("lfResults");
    if (results) results.addEventListener("change", function (ev) {
      var t = ev.target;
      if (!t || !t.classList) return;
      if (t.id === "lfCheckAll") setAll(t.checked);
      else if (t.classList.contains("lf-rowcheck")) setSelected(t.getAttribute("data-id"), t.checked);
    });
    var jobs = $("lfJobs");
    if (jobs) jobs.addEventListener("click", function (ev) {
      var t = ev.target;
      while (t && t !== jobs && !(t.getAttribute && t.getAttribute("data-open-job"))) t = t.parentNode;
      if (!t || t === jobs || !t.getAttribute) return;
      var id = t.getAttribute("data-open-job");
      if (id) openJob(id);
    });
  }

  function init() {
    bind();
    renderAll();
    loadJobs({});
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
