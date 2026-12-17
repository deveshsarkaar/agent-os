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

function renderFloor() {
  const floor = $("floor");
  floor.innerHTML = "";
  state.departments.forEach((dept) => {
    const room = document.createElement("div");
    room.className = "room";
    room.dataset.dept = dept.id;
    room.style.setProperty("--tint", dept.color || "#cdbcff");

    const label = document.createElement("div");
    label.className = "label";
    label.textContent = dept.name;
    room.appendChild(label);

    const desks = document.createElement("div");
    desks.className = "desks";
    state.agents
      .filter((a) => a.department === dept.id)
      .forEach((agent) => {
        const button = document.createElement("button");
        button.className = "agent" + (agent.status === "working" ? " working" : "");
        button.style.background = agentColor(agent);
        button.textContent = initials(agent.name);
        button.title = agent.name + " - " + agent.role;
        button.addEventListener("click", () => openDrawer(agent.id));
        desks.appendChild(button);
      });
    room.appendChild(desks);

    const last = state.activity[dept.id];
    if (last) {
      const bubble = document.createElement("div");
      bubble.className = "bubble";
      bubble.textContent = last;
      room.appendChild(bubble);
    }
    floor.appendChild(room);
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
    }
    renderFloor();
    if (state.activeAgent) openDrawer(state.activeAgent);
    return;
  }
  if (kind === "task.step") {
    const agent = state.agents.find((a) => a.id === payload.agent_id);
    if (agent) state.activity[agent.department] = payload.text;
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

  $("run").onclick = runAgents;
  $("add").onclick = () => $("modal").classList.remove("hidden");
  $("cancelModal").onclick = () => $("modal").classList.add("hidden");
  $("closeDrawer").onclick = () => $("drawer").classList.add("hidden");
  $("dept").onchange = fillRoles;
  $("agentForm").onsubmit = submitAgent;
}

boot();
