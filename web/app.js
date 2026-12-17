const state = {
  departments: [],
  agents: [],
  connectors: [],
  templates: {},
  leads: [],
  approvals: [],
  activity: {},
  activeAgent: null,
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
    chip.appendChild(document.createTextNode(dept.name + " · " + agents.length));
    station.appendChild(chip);
    floor.appendChild(station);
  });
}

function openDrawer(agentId) {
  const agent = state.agents.find((a) => a.id === agentId);
  if (!agent) return;
  state.activeAgent = agentId;
  const connector = state.connectors.find((c) => c.id === agent.connector);
  const events = (state.activity[agent.department] ? [state.activity[agent.department]] : []).join("");
  $("drawerBody").innerHTML = `
    <h2>${agent.name}</h2>
    <p class="muted">${agent.role}</p>
    <div class="item"><b>Status</b>${agent.status}</div>
    <div class="item"><b>Current task</b>${agent.current_task || "Waiting for work"}</div>
    <div class="item"><b>Connected account</b>${connector ? connector.name : agent.connector}</div>
    <div class="item"><b>Skills</b>${agent.skills.join(", ")}</div>
    <div class="item"><b>Tools in use</b>${(agent.tools && agent.tools.length) ? agent.tools.map((t) => `<span style="display:inline-block;background:#efe9ff;border:1px solid #d9ccff;border-radius:999px;padding:2px 8px;margin:2px 4px 2px 0;font-size:12px">${t}</span>`).join("") : "No tools connected yet"}</div>
    <div class="item"><b>Today</b>${agent.stats.done_today} done, ${agent.stats.failed_today} failed</div>
    ${events ? `<div class="item"><b>Last activity</b>${events}</div>` : ""}
  `;
  $("drawer").classList.remove("hidden");
}

function renderApprovals() {
  const box = $("approvals");
  if (!state.approvals.length) {
    box.innerHTML = '<p class="muted">Nothing waiting.</p>';
    return;
  }
  box.innerHTML = "";
  state.approvals.forEach((item) => {
    const el = document.createElement("div");
    el.className = "item";
    el.innerHTML = `<b>${item.lead ? item.lead.name : "Lead"}</b>${item.draft || ""}`;
    const row = document.createElement("div");
    row.className = "row";
    const approve = document.createElement("button");
    approve.className = "btn primary";
    approve.textContent = "Approve";
    approve.onclick = () => decide(item.thread_id, "approve", el);
    const reject = document.createElement("button");
    reject.className = "btn";
    reject.textContent = "Reject";
    reject.onclick = () => decide(item.thread_id, "reject", el);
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
    el.innerHTML = `<b>${lead.name}</b>${lead.company} - ${lead.channel || "whatsapp"}`;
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

function connectStream() {
  const source = new EventSource("/api/events");
  source.onopen = () => {
    $("live").textContent = "live";
    $("live").classList.add("on");
  };
  source.onerror = () => {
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
    set("kpi-reply", k.first_reply_seconds === null || k.first_reply_seconds === undefined ? null : k.first_reply_seconds + "s", "—");
    set("kpi-visits", k.visits_booked, "0");
    set("kpi-cpl", k.cost_per_lead === null || k.cost_per_lead === undefined ? null : "₹" + k.cost_per_lead, "—");
  } catch (err) {
    console.warn("kpis unavailable", err);
  }
}
function showBootError(err) {
  const badge = $("live");
  if (badge) { badge.textContent = "error: " + (err && err.message ? err.message : err); badge.classList.remove("on"); }
  const box = $("bubbles");
  if (box) box.innerHTML = '<div style="position:absolute;left:12px;top:12px;background:#fff3f3;border:1px solid #ffc9c9;border-radius:10px;padding:8px 10px;font-size:12px;color:#8a1c1c;max-width:70%">' + (err && err.message ? err.message : err) + "</div>";
}
window.addEventListener("error", (e) => showBootError(e.error || e.message));
window.addEventListener("unhandledrejection", (e) => showBootError(e.reason || "promise failed"));

async function boot() {
  const data = await (await fetch("/api/bootstrap")).json();
  state.departments = data.departments;
  state.agents = data.agents;
  state.connectors = data.connectors;
  state.templates = data.templates;
  state.approvals = data.pending || [];
  renderFloor();
  renderApprovals();
  renderLeads();
  fillModal();
  renderKpis();
  setInterval(renderKpis, 15000);
  connectStream();
  startOffice3D();

  $("run").onclick = runAgents;
  $("add").onclick = () => $("modal").classList.remove("hidden");
  $("cancelModal").onclick = () => $("modal").classList.add("hidden");
  $("closeDrawer").onclick = () => $("drawer").classList.add("hidden");
  $("dept").onchange = fillRoles;
  $("agentForm").onsubmit = submitAgent;
}


// ---- meeting room
const meeting = { id: null, agent: null };

async function startMeeting() {
  const res = await fetch("/api/meetings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ topic: "Daily review" }) });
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

async function askAgent(e) {
  e.preventDefault();
  const text = $("askText").value.trim();
  if (!text || !meeting.id || !meeting.agent) return;
  $("askText").value = "";
  await fetch("/api/meetings/" + meeting.id + "/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ agent_id: meeting.agent, question: text }) });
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
  }
}

function paintBubbles() {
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
