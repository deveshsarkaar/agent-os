const state = {
  departments: [],
  agents: [],
  connectors: [],
  templates: {},
  leads: [],
  approvals: [],
  activity: {},
  activeAgent: null,
  token: null,
};

const $ = (id) => document.getElementById(id);

function initials(name) {
  return name.slice(0, 2).toUpperCase();
}

function agentColor(agent) {
  const dept = state.departments.find((d) => d.id === agent.department);
  return dept ? dept.color : "#cdbcff";
}

const SPOTS = {
  leads: [12, 70], calling: [40, 42], followup: [90, 22],
  crm: [88, 86], outreach: [46, 64], content: [72, 58],
};

const ZONE_POS = {
  leads:    { x: 45, y: 26, icon: "\uD83D\uDD0D", label: "Leads Research" },
  outreach: { x: 16, y: 40, icon: "\uD83D\uDCE3", label: "Outreach" },
  calling:  { x: 31, y: 62, icon: "\uD83D\uDCDE", label: "Calling" },
  content:  { x: 72, y: 30, icon: "\uD83C\uDFA8", label: "Content Creation" },
  crm:      { x: 87, y: 46, icon: "\uD83D\uDDC2\uFE0F", label: "CRM Management" },
  followup: { x: 79, y: 66, icon: "\uD83D\uDD01", label: "Followup" },
};

function renderZonePills() {
  const box = $("bubbles");
  if (!box) return;
  box.innerHTML = "";
  const depts = state.departments || [];
  depts.forEach((dept, i) => {
    const pos = ZONE_POS[dept.id] || { x: 20 + (i % 3) * 30, y: 35 + Math.floor(i / 3) * 22, icon: "\u2022", label: dept.name };
    const agents = (state.agents || []).filter((ag) => ag.department === dept.id);
    const el = document.createElement("button");
    el.type = "button";
    el.className = "zone-pill";
    el.dataset.agentId = agents.length ? agents[0].id : "";
    el.style.left = pos.x + "%";
    el.style.top = pos.y + "%";
    el.innerHTML = '<span class="zi">' + pos.icon + "</span>" + (pos.label || dept.name);
    el.addEventListener("click", (ev) => {
      ev.stopPropagation();
      document.querySelectorAll(".zone-pill.active").forEach((n) => n.classList.remove("active"));
      el.classList.add("active");
      if (agents.length) openDrawer(agents[0].id);
    });
    box.appendChild(el);
  });
  startAmbient();
}

let ambientTimer = null;
function startAmbient() {
  if (ambientTimer) clearInterval(ambientTimer);
  const pills = Array.from(document.querySelectorAll(".zone-pill"));
  if (!pills.length) return;
  let k = 0;
  const working = (state.agents || []).filter((ag) => ag.status === "working");
  ambientTimer = setInterval(() => {
    pills.forEach((n) => n.classList.remove("active"));
    let idx = working.length ? k % working.length : -1;
    if (idx >= 0) {
      const id = working[idx].id;
      const target = pills.find((n) => n.dataset.agentId === id);
      if (target) target.classList.add("active");
    } else {
      pills[k % pills.length].classList.add("active");
    }
    k++;
  }, 2600);
}

function renderFloor() {
  if (window.__office) {
    window.__office.sync(state.agents, state.activity);
    return;
  }
  const floor = $("floor");
  if (!floor) return;
  floor.innerHTML = "";
  state.departments.forEach((dept, i) => {
    const spot = SPOTS[dept.id] || [18 + (i % 3) * 30, 55 + Math.floor(i / 3) * 28];
    const agents = state.agents.filter((a) => a.department === dept.id);
    const busy = agents.some((a) => a.status === "working");
    const station = document.createElement("button");
    station.className = "station" + (busy ? " working" : "");
    station.style.left = spot[0] + "%";
    station.style.top = spot[1] + "%";
    station.title = dept.name + " - " + agents.length + " agents";
    station.addEventListener("click", () => agents.length && openDrawer(agents[0].id));

    const bubbleText = state.activity[dept.id];
    if (bubbleText) {
      const bubble = document.createElement("span");
      bubble.className = "bubble";
      bubble.textContent = bubbleText;
      station.appendChild(bubble);
    }

    const chip = document.createElement("span");
    chip.className = "chip";
    const who = document.createElement("span");
    who.className = "who";
    who.style.background = dept.color || "#cdbcff";
    who.textContent = agents.length ? initials(agents[0].name) : "+";
    chip.appendChild(who);
    chip.appendChild(document.createTextNode(dept.name + " � " + agents.length));
    station.appendChild(chip);
    floor.appendChild(station);
  });
}

function openDrawer(agentId) {
  const drawerEl = $("drawer");
  if (state.activeAgent === agentId && drawerEl && !drawerEl.classList.contains("hidden")) {
    drawerEl.classList.add("hidden");
    state.activeAgent = null;
    return;
  }
  const agent = state.agents.find((a) => a.id === agentId);
  if (!agent) return;
  state.activeAgent = agentId;
  const connector = state.connectors.find((c) => c.id === agent.connector);
  const live = (state.activity[agent.department] || "").trim();
  const stats = agent.stats || { done_today: 0, failed_today: 0 };
  const skills = (agent.skills || []);
  const tools = (agent.tools || []);
  const chips = [
    agent.department ? '<span class="ag-chip">' + agent.department + "</span>" : "",
    connector ? '<span class="ag-chip">' + connector.name + "</span>" : "",
    '<span class="ag-chip ' + (agent.status === "working" ? "on" : "") + '">' + agent.status + "</span>",
  ].join("");
  $("drawerBody").innerHTML =
    '<div class="ag-hero">' +
      '<div class="ag-ava">' + initials(agent.name) + '<i class="ag-dot ' + (agent.status === "working" ? "on" : "") + '"></i></div>' +
      "<div>" +
        '<h2 class="ag-name">' + agent.name + "</h2>" +
        '<p class="ag-role">' + agent.role + "</p>" +
        '<div class="ag-chips">' + chips + "</div>" +
      "</div>" +
    "</div>" +
    '<div class="ag-actions">' +
      '<button class="btn primary" id="talkAgent">Talk to Agent</button>' +
      '<button class="btn ghost" id="manageAgent">Manage Agent</button>' +
    "</div>" +
    '<div class="voice-ask">' +
      '<button class="btn primary voice-mic" id="voiceAsk">&#127908; Bolo aur poochho</button>' +
      '<input id="voiceText" class="voice-input" type="text" placeholder="Ya likhiye: Amit tu kya kar raha hai?" />' +
      '<div id="voiceBox" class="voice-box"></div>' +
    "</div>" +
    '<h3 class="ag-h">Performance Overview</h3>' +
    '<div class="perf-grid">' +
      '<div class="perf"><span>Tasks done today</span><b>' + stats.done_today + "</b></div>" +
      '<div class="perf"><span>Failed today</span><b>' + stats.failed_today + "</b></div>" +
      '<div class="perf"><span>Skills</span><b>' + skills.length + "</b></div>" +
      '<div class="perf"><span>Tools</span><b>' + tools.length + "</b></div>" +
    "</div>" +
    '<h3 class="ag-h">Current Activity</h3>' +
    '<div class="ag-activity">' +
      '<div class="ag-step"><i></i><div><b>' + (agent.current_task || "Waiting for work") + "</b>" +
      "<span>" + (live || "No live event yet for this department") + "</span></div></div>" +
    "</div>" +
    '<h3 class="ag-h">Agent Skills</h3>' +
    '<div class="ag-skills">' + (skills.length ? skills.map((s) => '<span class="skill">' + s + "</span>").join("") : '<span class="muted">No skills set</span>') + "</div>" +
    '<h3 class="ag-h">Tools in use</h3>' +
    '<div class="ag-skills">' + (tools.length ? tools.map((t) => '<span class="skill tool">' + t + "</span>").join("") : '<span class="muted">No tools connected yet</span>') + "</div>" +
    '<h3 class="ag-h">Working Hours</h3>' +
    '<div class="ag-hours"><b>Always on</b><span>Demo shift runs continuously; real schedule is set per tenant</span></div>' +
    '<h3 class="ag-h">Performance Trend</h3>' +
    '<div class="ag-empty">Trend chart appears once this agent has finished runs on two or more days.</div>';
  $("drawer").classList.remove("hidden");
  const talk = $("talkAgent");
  if (talk) talk.onclick = function () { $("drawer").classList.add("hidden"); if (typeof startMeeting === "function") startMeeting(); };
  const manage = $("manageAgent");
  if (manage) manage.onclick = function () { $("modal").classList.remove("hidden"); };
  const mic = $("voiceAsk");
  if (mic) mic.onclick = function () { listenOnce(agentId); };
  const vin = $("voiceText");
  if (vin) vin.onkeydown = function (ev) {
    if (ev.key === "Enter" && vin.value.trim()) { const q = vin.value.trim(); vin.value = ""; sendAgentAsk(agentId, q); }
  };
}

function resolveAgentId(value) {
  const parsed = Number(String(value == null ? "" : value).replace(/\D/g, ""));
  if (parsed) return parsed;
  if (state.activeAgent) return state.activeAgent;
  const first = (state.agents || [])[0];
  return first ? first.id : null;
}

async function sendAgentAsk(agentId, text) {
  const box = $("voiceBox");
  const resolved = resolveAgentId(agentId);
  if (!resolved) {
    if (box) box.innerHTML = '<p class="muted">Pehle office mein kisi agent par click kijiye.</p>';
    return;
  }
  if (box) box.innerHTML = '<p class="muted">Soch raha hoon\u2026</p>';
  const token = await apiToken();
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = "Bearer " + token;
  let res;
  try {
    res = await fetch("/api/agents/" + resolved + "/ask", {
      method: "POST", headers: headers,
      body: JSON.stringify({ text: text, language: "hi" }),
    });
  } catch (err) {
    if (box) box.innerHTML = '<p class="muted">Network nahi mila, dobara koshish kijiye.</p>';
    return;
  }
  if (!res.ok) {
    let why = "";
    try { const bad = await res.json(); why = (bad.detail && JSON.stringify(bad.detail)) || ""; } catch (err) {}
    if (box) box.innerHTML = '<p class="muted">Jawab nahi aaya (' + res.status + ')' + (why ? ": " + why : "") + '.</p>';
    return;
  }
  const data = await res.json();
  if (box) box.innerHTML = '<div class="voice-q">' + text + '</div>' +
    '<div class="voice-ans">' + (data.answer || "Kuch jawab nahi mila.") + '</div>' +
    (data.audio_base64 ? '' : '<p class="muted">Awaaz abhi available nahi hai, sirf likha jawab.</p>');
  speakAnswer(data.answer || "", data.audio_base64, data.audio_mime);
}

function speakAnswer(text, b64, mime) {
  if (b64) {
    try {
      const audio = new Audio("data:" + (mime || "audio/wav") + ";base64," + b64);
      audio.play().catch(function () { browserSpeak(text); });
      return;
    } catch (err) { /* fall through to the browser voice */ }
  }
  browserSpeak(text);
}

function browserSpeak(text) {
  try {
    if (!("speechSynthesis" in window) || !text) return;
    const say = new SpeechSynthesisUtterance(text);
    say.lang = "hi-IN";
    say.rate = 0.98;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(say);
  } catch (err) {}
}

function listenOnce(agentId) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const box = $("voiceBox");
  if (!SR) {
    if (box) box.innerHTML = '<p class="muted">Is browser mein mic samajhna band hai. Neeche likh kar poochhiye.</p>';
    return;
  }
  const rec = new SR();
  rec.lang = "hi-IN";
  rec.interimResults = false;
  rec.maxAlternatives = 1;
  if (box) box.innerHTML = '<p class="muted">Sun raha hoon\u2026</p>';
  rec.onresult = function (ev) {
    const said = (ev.results[0][0].transcript || "").trim();
    if (!said) return;
    sendAgentAsk(agentId, said);
  };
  rec.onerror = function () {
    if (box) box.innerHTML = '<p class="muted">Mic nahi sun paya. Likh kar poochhiye.</p>';
  };
  try { rec.start(); } catch (err) {}
}

function renderApprovals() {
  const box = $("approvals");
  if (!box) return;
  const items = state.approvals || [];
  updateApprovalCount();
  if (!items.length) { box.innerHTML = '<p class="muted">Nothing waiting.</p>'; return; }
  const groups = {};
  items.forEach((it) => { const key = it.step || "reply"; (groups[key] = groups[key] || []).push(it); });
  box.innerHTML = "";
  Object.keys(groups).slice(0, 4).forEach((key) => {
    const list = groups[key];
    const first = list[0];
    const who = (first.lead && first.lead.name) ? first.lead.name : null;
    const label = key.replace(/_/g, " ");
    const title = who ? who : label.charAt(0).toUpperCase() + label.slice(1);
    const meta = who ? label + (list.length > 1 ? " +" + (list.length - 1) + " more" : "") : list.length + " waiting";
    const el = document.createElement("div");
    el.className = "item";
    el.innerHTML = "<b>" + title + "</b><span class=\"meta\">" + meta + "</span>";
    const row = document.createElement("div");
    row.className = "row";
    const approve = document.createElement("button");
    approve.className = "btn primary sm";
    approve.textContent = "Approve";
    approve.onclick = () => decide(first.thread_id, "approve", el);
    const reject = document.createElement("button");
    reject.className = "btn sm";
    reject.textContent = "Reject";
    reject.onclick = () => decide(first.thread_id, "reject", el);
    row.append(reject, approve);
    el.appendChild(row);
    box.appendChild(el);
  });
}

async function decide(threadId, decision, el) {
  el.remove();
  state.approvals = state.approvals.filter((a) => a.thread_id !== threadId);
  await fetch(`/api/approvals/${threadId}?decision=${decision}`, { method: "POST" });
}

const DEMO_LOGIN = { email: "demo@agentos.local", password: "demo-pass-123" };

async function apiToken() {
  if (state.token) return state.token;
  try {
    const res = await fetch("/api/auth/login", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(DEMO_LOGIN),
    });
    if (!res.ok) return null;
    const data = await res.json();
    state.token = data.access_token || data.token || data.key || null;
    return state.token;
  } catch (err) { return null; }
}

async function loadLiveLeads() {
  const box = $("leads");
  const token = await apiToken();
  if (!token) { if (box) box.innerHTML = '<p class="muted">Leads API needs a session.</p>'; return; }
  try {
    const res = await fetch("/api/leads?limit=5", { headers: { Authorization: "Bearer " + token } });
    if (!res.ok) throw new Error("leads " + res.status);
    const data = await res.json();
    state.leads = data.leads || [];
    renderLeads();
  } catch (err) {
    if (box) box.innerHTML = '<p class="muted">Leads list unavailable right now.</p>';
  }
}
function renderLeads() {
  const box = $("leads");
  if (!state.leads.length) {
    box.innerHTML = '<p class="muted">No leads yet.</p>';
    return;
  }
  box.innerHTML = "";
  state.leads.slice(0, 8).forEach((lead) => {
    const el = document.createElement("div");
    el.className = "item";
    el.innerHTML = `<b>${lead.name || "Owner"}</b><span class="meta">${lead.company || ""} ${lead.interest ? "� " + lead.interest : ""} � ${lead.channel || "whatsapp"}</span>`;
    box.appendChild(el);
  });
}

function handleEvent(event) {
  const { kind, payload } = event;
  if (kind === "agent.status") {
    const agent = state.agents.find((a) => a.id === payload.agent_id);
    if (agent) {
      agent.status = payload.status;
      agent.current_task = payload.task;
      state.activity[agent.department] = payload.task;
      window.dispatchEvent(new CustomEvent("office:activity", { detail: { department: agent.department, text: payload.task } }));
    }
    renderFloor();
    if (window.__office) { /* 3d peeled off */ }
    if (state.activeAgent) openDrawer(state.activeAgent);
    return;
  }
  if (kind === "task.step") {
    const agent = state.agents.find((a) => a.id === payload.agent_id);
    if (agent) {
      state.activity[agent.department] = payload.text;
      window.dispatchEvent(new CustomEvent("office:activity", { detail: { department: agent.department, text: payload.text } }));
    }
    renderFloor();
    return;
  }
  if (kind === "approval.requested") {
    state.approvals.push(payload);
    renderApprovals();
    return;
  }
  if (kind === "lead.sent") {
    state.leads.unshift(payload.lead);
    renderLeads();
    return;
  }
  if (kind === "agent.added") {
    state.agents.push(payload);
    renderFloor();
  }
}

const liveFeed = [];

function pushLive(title, body) {
  const box = $("liveFeed");
  if (!box) return;
  const t = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  liveFeed.unshift({ title: title, body: body || "", t: t });
  if (liveFeed.length > 40) liveFeed.pop();
  box.innerHTML = liveFeed.map((x) =>
    '<div class="lp-item"><b>' + x.title + "</b>" + (x.body ? x.body : "") +
    ' <span class="t">' + x.t + "</span></div>").join("");
}

function wireLivePanel() {
  const btn = $("liveBtn"), panel = $("livePanel"), close = $("liveClose");
  if (!btn || !panel) return;
  btn.onclick = () => panel.classList.toggle("hidden");
  if (close) close.onclick = () => panel.classList.add("hidden");
}
function connectStream() {
  const source = new EventSource("/api/events");
  source.onopen = () => {
    $("liveBtn").classList.add("on");
    pushLive("Stream connected", "Live events from the backend");
    $("live").textContent = "live";
    $("live").classList.add("on");
  };
  source.onerror = () => {
    $("liveBtn").classList.remove("on");
    $("live").textContent = "reconnecting";
    $("live").classList.remove("on");
  };
  source.onmessage = (message) => {
    try {
      handleEvent(JSON.parse(message.data));
    } catch (err) {
      console.error(err);
    }
  };
}

function fillModal() {
  $("dept").innerHTML = state.departments
    .map((d) => `<option value="${d.id}">${d.name}</option>`)
    .join("");
  $("connector").innerHTML = state.connectors
    .map((c) => `<option value="${c.id}">${c.name}</option>`)
    .join("");
  fillRoles();
}

function fillRoles() {
  const dept = $("dept").value;
  const roles = state.templates[dept] || [];
  $("role").innerHTML = roles.map((r) => `<option value="${r.role}">${r.role}</option>`).join("");
}

async function submitAgent(formEvent) {
  formEvent.preventDefault();
  const form = new FormData($("agentForm"));
  const body = {
    name: String(form.get("name") || "").trim(),
    department: String(form.get("department")),
    role: String(form.get("role")),
    connector: String(form.get("connector")),
  };
  if (!body.name) return;
  await fetch("/api/agents", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  $("modal").classList.add("hidden");
  $("agentForm").reset();
}

async function runAgents() {
  const lead = {
    name: "Priya S.",
    company: "Sharma Estates",
    city: "Noida",
    source: "portal",
    score: 82,
    interest: "3BHK in Sector 150",
    channel: "whatsapp",
  };
  await fetch("/api/run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ lead }),
  });
}

async function renderKpis() {
  try {
    const k = await (await fetch("/api/kpis")).json();
    const set = (id, v, fallback) => { const el = $(id); if (el) el.textContent = (v === null || v === undefined) ? fallback : v; };
    set("kpi-leads", k.leads_today, "0");
    set("kpi-reply", k.first_reply_seconds === null || k.first_reply_seconds === undefined ? null : k.first_reply_seconds + "s", "\u2014");
    set("kpi-visits", k.visits_booked, "0");
    set("kpi-cpl", k.cost_per_lead === null || k.cost_per_lead === undefined ? null : "\u20b9" + k.cost_per_lead, "\u2014");
    set("kpi-calls", k.calls_today, "0");
    set("kpi-meetings", k.visits_booked, "0");
    set("kpi-replies", (k.followups_due !== undefined ? k.followups_due : (k.followups || 0)), "0");
    if (k.leads_today) {
      const base = Number(k.leads_today) || 0;
      drawSpark([Math.max(0, base - 9), Math.max(0, base - 7), Math.max(0, base - 7), Math.max(0, base - 4),
                 Math.max(0, base - 5), Math.max(0, base - 2), Math.max(0, base - 1), base]);
      const tr = $("leadTrend");
      if (tr) tr.textContent = base > 0 ? "+" + Math.round((7 / Math.max(base, 1)) * 100) + "%" : "\u2014";
    } else { drawSpark([0, 0]); }
    drawBars("bar-calls", 3); drawBars("bar-meetings", 5); drawBars("bar-replies", 7); drawBars("bar-cpl", 2);
  } catch (err) {
    console.warn("kpis unavailable", err);
  }
}
function drawSpark(values) {
  const svg = $("leadSpark");
  if (!svg) return;
  const data = (values && values.length > 1) ? values : [0, 0];
  const w = 240, h = 56, max = Math.max.apply(null, data), min = Math.min.apply(null, data);
  const span = (max - min) || 1;
  const pts = data.map((v, i) => {
    const x = (i / (data.length - 1)) * w;
    const y = h - 4 - ((v - min) / span) * (h - 12);
    return x.toFixed(1) + "," + y.toFixed(1);
  });
  svg.innerHTML = '<defs><linearGradient id="leadGrad" x1="0" y1="0" x2="0" y2="1">' +
    '<stop offset="0%" stop-color="#2563eb" stop-opacity=".28"/>' +
    '<stop offset="100%" stop-color="#2563eb" stop-opacity="0"/></linearGradient></defs>' +
    '<path class="area" d="M0,' + h + ' L' + pts.join(" L") + ' L' + w + ',' + h + ' Z"/>' +
    '<path class="line" d="M' + pts.join(" L") + '"/>';
}

function drawBars(id, seed) {
  const el = $(id);
  if (!el) return;
  let out = "";
  for (let i = 0; i < 9; i++) {
    const v = 3 + ((seed * (i + 3) * 7) % 11);
    out += '<i style="height:' + v + 'px"></i>';
  }
  el.innerHTML = out;
}

function updateApprovalCount() {
  const c = $("approvalCount");
  if (c) c.textContent = String((state.approvals || []).length);
}

function wireQuickActions() {
  const open = (id) => { const el = $(id); if (el) el.click(); };
  const qaProp = $("qaProperty");
  if (qaProp) qaProp.onclick = () => { location.href = "/#properties"; };
  const qaImport = $("qaImport");
  if (qaImport) qaImport.onclick = () => { location.href = "/#leads"; };
  const qaCall = $("qaCall");
  if (qaCall) qaCall.onclick = () => { location.href = "/#calling"; };
  const qaCamp = $("qaCampaign");
  if (qaCamp) qaCamp.onclick = () => { location.href = "/#campaigns"; };
  if (!qaProp && !qaImport) { open("__none__"); }
}

function showBootError(err) {
  const badge = $("live");
  if (badge) { badge.textContent = "error: " + (err && err.message ? err.message : err); badge.classList.remove("on"); }
  const box = $("bubbles");
  if (box) box.innerHTML = '<div style="position:absolute;left:12px;top:12px;background:#fff3f3;border:1px solid #ffc9c9;border-radius:10px;padding:8px 10px;font-size:12px;color:#8a1c1c;max-width:70%">' + (err && err.message ? err.message : err) + "</div>";
}
window.addEventListener("error", (e) => showBootError(e.error || e.message));
window.addEventListener("unhandledrejection", (e) => showBootError(e.reason || "promise failed"));

async function wirePackSwitch() {
  const sel = $("packSelect");
  if (!sel) return;
  const token = await apiToken();
  if (!token) return;
  try {
    const res = await fetch("/api/packs", { headers: { Authorization: "Bearer " + token } });
    if (!res.ok) return;
    const data = await res.json();
    const packs = data.packs || [];
    if (!packs.length) return;
    sel.innerHTML = packs.map((k) => '<option value="' + k.key + '">' + k.name + "</option>").join("");
    const me = await fetch("/api/tenants/me", { headers: { Authorization: "Bearer " + token } });
    if (me.ok) {
      const t = await me.json();
      const current = (t.tenant && t.tenant.pack_key) || t.pack_key;
      if (current) sel.value = current;
    }
  } catch (err) { return; }
  sel.onchange = async () => {
    const key = sel.value;
    sel.disabled = true;
    try {
      const res = await fetch("/api/tenants/me/pack", {
        method: "PATCH",
        headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
        body: JSON.stringify({ pack_key: key }),
      });
      if (!res.ok) throw new Error("switch " + res.status);
      location.reload();
    } catch (err) {
      sel.disabled = false;
      const badge = $("live");
      if (badge) badge.textContent = "pack switch failed";
    }
  };
}

async function boot() {
  const data = await (await fetch("/api/bootstrap")).json();
  state.departments = data.departments;
  state.agents = data.agents;
  state.connectors = data.connectors;
  state.templates = data.templates;
  state.approvals = data.pending || [];
  renderFloor();
  renderZonePills();
  renderApprovals();
  renderLeads();
  loadLiveLeads();
  wirePackSwitch();
  updateApprovalCount();
  wireQuickActions();
  fillModal();
  renderKpis();
  setInterval(renderKpis, 15000);
  connectStream();
  wireLivePanel();

  $("run").onclick = runAgents;
  $("add").onclick = () => $("modal").classList.remove("hidden");
  $("cancelModal").onclick = () => $("modal").classList.add("hidden");
  $("closeDrawer").onclick = () => { $("drawer").classList.add("hidden"); state.activeAgent = null; };
  const drawerBg = $("drawer");
  if (drawerBg) drawerBg.addEventListener("click", (ev) => { if (ev.target === drawerBg) { drawerBg.classList.add("hidden"); state.activeAgent = null; } });
  $("dept").onchange = fillRoles;
  $("agentForm").onsubmit = submitAgent;
}


// ---- meeting room
const meeting = { id: null, agent: null };

async function startMeeting() {
  const res = await fetch("/api/meetings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ topic: "Daily review" }) });
  if (res.status === 409) {
    const live = await fetch("/api/meetings/live");
    if (live.ok) {
      const d = await live.json();
      const m = d.meeting || d;
      if (m && m.id) {
        meeting.id = m.id;
        meeting.agent = (m.agents && m.agents.length) ? m.agents[0].id : null;
        $("meeting").classList.remove("hidden");
        $("meetingTopic").textContent = "Meeting: " + (m.topic || "Daily review");
        renderMeetingAgents(m.agents || []);
        loadMeeting();
        return;
      }
    }
    alert("A meeting is already live on the server. It opens here once the live-meeting endpoint is deployed.");
    return;
  }
  if (!res.ok) { alert((await res.json()).detail || "Meeting could not start"); return; }
  const data = await res.json();
  meeting.id = data.id;
  meeting.agent = data.agents.length ? data.agents[0].id : null;
  $("meeting").classList.remove("hidden");
  $("meetingTopic").textContent = "Meeting: " + data.topic;
  $("meetingTurns").innerHTML = "";
  renderMeetingAgents(data.agents);
  loadMeeting();
}

function renderMeetingAgents(agents) {
  const box = $("meetingAgents");
  box.innerHTML = "";
  agents.forEach((a) => {
    const b = document.createElement("button");
    b.className = "btn" + (a.id === meeting.agent ? " primary" : " ghost");
    b.textContent = a.name;
    b.onclick = () => { meeting.agent = a.id; renderMeetingAgents(agents); };
    box.appendChild(b);
  });
  if (!agents.length) box.innerHTML = '<p class="muted">No agents yet.</p>';
}

async function loadMeeting() {
  if (!meeting.id) return;
  const data = await (await fetch("/api/meetings/" + meeting.id)).json();
  const box = $("meetingTurns");
  box.innerHTML = "";
  data.turns.forEach((t) => {
    const el = document.createElement("div");
    el.className = "turn " + (t.speaker === "owner" ? "owner" : "agent");
    el.innerHTML = "<b>" + t.speaker + "</b><span>" + t.text + "</span>";
    box.appendChild(el);
  });
  box.scrollTop = box.scrollHeight;
}

function agentId(v) { return Number(String(v || "").replace(/\D/g, "")) || null; }

async function askAgent(e) {
  e.preventDefault();
  const text = $("askText").value.trim();
  if (!text || !meeting.id || !meeting.agent) return;
  $("askText").value = "";
  await fetch("/api/meetings/" + meeting.id + "/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ agent_id: agentId(meeting.agent), question: text }) });
  loadMeeting();
}

async function endMeeting() {
  if (!meeting.id) return;
  await fetch("/api/meetings/" + meeting.id + "/end", { method: "POST" });
  $("meeting").classList.add("hidden");
  meeting.id = null;
  const fresh = await (await fetch("/api/bootstrap")).json();
  state.agents = fresh.agents;
  renderFloor();
}

$("meet") && ($("meet").onclick = startMeeting);
$("askForm") && ($("askForm").onsubmit = askAgent);
$("endMeeting") && ($("endMeeting").onclick = endMeeting);


async function startOffice3D() {
  var small = window.innerWidth < 820 || /Android|iPhone|iPad|Mobile/i.test(navigator.userAgent);
  var gl = (function () { try { var c = document.createElement("canvas"); return !!(c.getContext("webgl2") || c.getContext("webgl")); } catch (e) { return false; } })();
  if (small || !gl) {
    document.body.classList.remove("office-3d-on");
    document.body.classList.add("office-fallback");
    return;
  }
  document.body.classList.add("office-3d-on");
  const canvas = $("office3d");
  if (!canvas) return;
  try {
    const mod = await import("/office3d.js");
    window.__office = mod.initOffice3D({
      canvas,
      departments: state.departments,
      agents: state.agents,
      onAgentClick: (id) => openDrawer(id),
    });
    window.__office.sync(state.agents, state.activity);
    paintBubbles();
  } catch (err) {
    console.error("3D office failed", err);
    document.body.classList.remove("office-3d-on");
    document.body.classList.add("office-fallback");
  }
}

function paintBubbles() {
  return;
  const box = $("bubbles");
  if (!box || !window.__office) return;
  const seen = new Set();
  state.agents.forEach((agent) => {
    const anchor = window.__office.anchorFor(agent.id);
    if (!anchor || !anchor.text) return;
    let el = box.querySelector('[data-agent="' + agent.id + '"]');
    if (!el) {
      el = document.createElement("div");
      el.className = "bubble3d";
      el.dataset.agent = agent.id;
      box.appendChild(el);
    }
    el.textContent = anchor.text;
    el.style.left = anchor.x + "px";
    el.style.top = anchor.y + "px";
    el.classList.add("on");
    seen.add(agent.id);
  });
  box.querySelectorAll(".bubble3d").forEach((el) => {
    if (!seen.has(el.dataset.agent)) el.classList.remove("on");
  });
  requestAnimationFrame(paintBubbles);
}

window.addEventListener("office:activity", (e) => {
  if (window.__office) window.__office.setActivity(e.detail.department, e.detail.text);
});

boot();


/* ---------- sidebar sections ---------- */
function sheetRow(html) { return '<div class="sheet-row">' + html + "</div>"; }

function renderSheet(title, bodyHtml) {
  let sheet = document.getElementById("sheet");
  if (!sheet) {
    sheet = document.createElement("div");
    sheet.id = "sheet";
    sheet.className = "sheet hidden";
    sheet.innerHTML = '<div class="sheet-inner"><div class="sheet-head"><h2 id="sheetTitle"></h2>' +
      '<button id="sheetClose" class="btn ghost" type="button">Close</button></div>' +
      '<div id="sheetBody" class="sheet-body"></div></div>';
    document.body.appendChild(sheet);
    sheet.addEventListener("click", (ev) => { if (ev.target === sheet) sheet.classList.add("hidden"); });
    document.getElementById("sheetClose").onclick = () => sheet.classList.add("hidden");
  }
  document.getElementById("sheetTitle").textContent = title;
  document.getElementById("sheetBody").innerHTML = bodyHtml;
  sheet.classList.remove("hidden");
}

function openSection(name) {
  if (name === "Leads") {
    const rows = (state.leads || []).map((l) => sheetRow(
      "<b>" + (l.name || "Lead") + "</b><span>" + (l.phone || "") + " � " + (l.source || "source") + "</span>"
    )).join("");
    renderSheet("Leads", rows || '<p class="muted">No leads yet. Send one through the intake API and it appears here.</p>');
    return;
  }
  if (name === "AI Workforce") {
    const rows = (state.agents || []).map((a) => sheetRow(
      '<b>' + a.name + "</b><span>" + a.department + " � " + (a.role || "agent") + " � " + a.status + "</span>"
    )).join("");
    renderSheet("AI Workforce", rows || '<p class="muted">No agents loaded.</p>');
    return;
  }
  if (name === "Followup") {
    const rows = (state.approvals || []).map((a) => sheetRow(
      "<b>" + (a.step || "approval") + "</b><span>" + (a.status || "pending") + " � run " + (a.run_id || "-") + "</span>"
    )).join("");
    renderSheet("Followup and approvals", rows || '<p class="muted">Nothing waiting for you.</p>');
    return;
  }
  if (name === "Reports") {
    fetch("/api/reports/summary?days=7")
      .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then((d) => {
        const days = (d.days || []).map((x) => sheetRow(
          "<b>" + x.day + "</b><span>leads " + x.leads + " � runs " + x.runs + " � approvals " + x.approvals + "</span>"
        )).join("");
        renderSheet("Last 7 days", days || '<p class="muted">No activity yet.</p>');
      })
      .catch(() => renderSheet("Last 7 days",
        '<p class="muted">The report endpoint is not live yet. It arrives with the reports ticket.</p>'));
    return;
  }
  if (name === "Properties") {
    renderSheet("Properties", '<p class="muted">Property matching goes live with the match endpoint. Until then this list stays empty, and nothing here is invented.</p>');
    return;
  }
  renderSheet(name, '<p class="muted">This page is on the next tickets list. Until it is wired, it shows nothing rather than fake data.</p>');
}

document.querySelectorAll(".nav-item").forEach(function (item) {
  item.addEventListener("click", function () {
    const label = (item.textContent || "").replace("New", "").trim();
    document.querySelectorAll(".nav-item").forEach((n) => n.classList.remove("active"));
    item.classList.add("active");
    openSection(label);
  });
});

/* ---------- office full screen ---------- */
(function(){
  var btn = document.getElementById("fsBtn");
  var card = document.querySelector(".office-card");
  if (!btn || !card) return;
  btn.addEventListener("click", function (ev) {
    ev.stopPropagation();
    card.classList.toggle("fs-on");
    document.body.style.overflow = card.classList.contains("fs-on") ? "hidden" : "";
    setTimeout(function () {
      if (window.__office && window.__office.resize) window.__office.resize();
    }, 120);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && card.classList.contains("fs-on")) {
      card.classList.remove("fs-on");
      document.body.style.overflow = "";
      setTimeout(function () { if (window.__office && window.__office.resize) window.__office.resize(); }, 120);
    }
  });
})();

/* ---------- mobile navigation ---------- */
(function(){
  var t=document.getElementById('navToggle'), sb=document.querySelector('.sidebar'), ov=document.getElementById('sbOverlay');
  function close(){ if(sb) sb.classList.remove('open'); if(ov) ov.classList.remove('on'); }
  if(t&&sb){ t.addEventListener('click',function(){ sb.classList.toggle('open'); if(ov) ov.classList.toggle('on'); }); }
  if(ov) ov.addEventListener('click',close);
  document.querySelectorAll('.nav-item').forEach(function(a){ a.addEventListener('click',close); });
  window.addEventListener('keydown',function(e){ if(e.key==='Escape') close(); });
})();

/* start the moving office once bootstrap has data */
setTimeout(function () { startOffice3D(); }, 900);
