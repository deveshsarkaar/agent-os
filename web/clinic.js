(function () {
  "use strict";

  var RES = window.RES || {};
  var esc = function (value) {
    if (RES && typeof RES.esc === "function") return RES.esc(value == null ? "" : value);
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (ch) {
      return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch];
    });
  };

  function apiGet(path) {
    if (RES && typeof RES.api === "function") return RES.api(path);
    return fetch(path, { headers: { Accept: "application/json" } }).then(function (res) {
      if (!res.ok) {
        return res.json().catch(function () { return {}; }).then(function (body) {
          throw new Error((body && body.detail) || ("HTTP " + res.status));
        });
      }
      return res.json();
    });
  }

  var ZONES = [
    {
      id: "reception", num: "01", name: "Reception Atrium", short: "Reception",
      x: -350, z: 125, w: 230, d: 180, h: 82, depts: ["frontdesk"],
      desc: "Patient intake, appointment routing and the front-desk handoff.",
      colors: { top: "#38bdf8", front: "#0e7490", side: "#0c4a6e", back: "#083344", edge: "#7dd3fc" }
    },
    {
      id: "triage", num: "02", name: "Triage & ECG Bay", short: "Triage",
      x: -80, z: 125, w: 220, d: 180, h: 74, depts: [],
      desc: "Triage and ECG bay. No clinic pack agent or device feed is mapped yet.",
      colors: { top: "#fb923c", front: "#9a3412", side: "#7c2d12", back: "#431407", edge: "#fdba74" }
    },
    {
      id: "outpatient", num: "03", name: "Outpatient Suites", short: "Outpatient",
      x: 205, z: 130, w: 240, d: 180, h: 70, depts: ["appointments"],
      desc: "Outpatient consultation suites and appointment coordination.",
      colors: { top: "#a78bfa", front: "#5b21b6", side: "#4c1d95", back: "#2e1065", edge: "#c4b5fd" }
    },
    {
      id: "consult", num: "04", name: "Consult & AI Scribe", short: "Consult",
      x: -245, z: -120, w: 250, d: 190, h: 86, depts: [],
      desc: "Consult room and AI Clinical Scribe. Clinical note contracts are pending.",
      colors: { top: "#34d399", front: "#047857", side: "#065f46", back: "#022c22", edge: "#6ee7b7" }
    },
    {
      id: "lab", num: "05", name: "Lab & Post-Visit", short: "Lab",
      x: 120, z: -120, w: 300, d: 190, h: 80, depts: ["followup", "reviews"],
      desc: "Lab reports, post-visit follow-up and patient feedback.",
      colors: { top: "#f472b6", front: "#9d174d", side: "#831843", back: "#4c0519", edge: "#f9a8d4" }
    }
  ];

  var ROUTE = ["reception", "triage", "consult", "lab"];
  var VIEWS = {
    campus: { yaw: -0.62, pitch: 0.96 },
    drone: { yaw: -0.35, pitch: 1.02 },
    floorplan: { yaw: 0, pitch: Math.PI / 2 }
  };

  var state = {
    tab: "architecture",
    view: "campus",
    yaw: VIEWS.campus.yaw,
    pitch: VIEWS.campus.pitch,
    zoom: 1,
    selected: "reception",
    follow: false,
    liveStep: 0,
    demo: null,
    workforce: null,
    overview: null,
    errors: [],
    loading: true,
    dragging: false,
    dragMoved: false,
    startX: 0,
    startY: 0,
    startYaw: 0,
    startPitch: 0
  };

  var dom = {};
  var followTimer = null;
  var droneTimer = null;

  function $(id) { return document.getElementById(id); }

  function clamp(value, min, max) { return Math.max(min, Math.min(max, value)); }

  function zoneById(id) {
    return ZONES.filter(function (zone) { return zone.id === id; })[0] || ZONES[0];
  }

  function titleCase(value) {
    return String(value || "").replace(/[_-]+/g, " ").replace(/\b\w/g, function (ch) { return ch.toUpperCase(); });
  }

  function initials(name) {
    var parts = String(name || "?").trim().split(/\s+/).filter(Boolean);
    if (!parts.length) return "?";
    return (parts[0].charAt(0) + (parts[1] ? parts[1].charAt(0) : "")).toUpperCase();
  }

  function agentList() {
    var demoAgents = (state.demo && Array.isArray(state.demo.agents)) ? state.demo.agents : [];
    var workforceAgents = (state.workforce && Array.isArray(state.workforce.employees)) ? state.workforce.employees : [];
    var raw = workforceAgents.length ? workforceAgents : demoAgents;
    return raw.map(function (agent) {
      var extra = demoAgents.filter(function (item) { return item && item.name === agent.name; })[0] || {};
      return Object.assign({}, extra, agent, {
        skills: agent.skills || extra.skills || [],
        tools: agent.tools || extra.tools || []
      });
    });
  }

  function departments() {
    if (state.workforce && Array.isArray(state.workforce.departments)) return state.workforce.departments;
    if (state.demo && Array.isArray(state.demo.departments)) return state.demo.departments;
    if (state.overview && Array.isArray(state.overview.departments)) return state.overview.departments;
    return [];
  }

  function activities() {
    if (state.overview && Array.isArray(state.overview.recent_activity) && state.overview.recent_activity.length) return state.overview.recent_activity;
    if (state.demo && Array.isArray(state.demo.recent_activity) && state.demo.recent_activity.length) return state.demo.recent_activity;
    if (state.workforce && Array.isArray(state.workforce.recent_activity) && state.workforce.recent_activity.length) return state.workforce.recent_activity;
    return [];
  }

  function deptName(key) {
    var list = departments();
    var found = list.filter(function (dept) { return dept && (dept.key === key || dept.id === key || dept.name === key); })[0];
    return found ? (found.name || found.key || key) : titleCase(key);
  }

  function patientName() {
    var acts = activities();
    for (var i = 0; i < acts.length; i += 1) {
      var title = String((acts[i] && acts[i].title) || "");
      var match = title.match(/^New lead:\s*(.+)$/i);
      if (match && match[1]) return match[1].trim();
    }
    var pending = state.demo && Array.isArray(state.demo.pending) ? state.demo.pending : [];
    for (var p = 0; p < pending.length; p += 1) {
      var leads = pending[p] && pending[p].leads;
      if (leads && leads.name) return String(leads.name);
    }
    return "";
  }

  function statusChip(status) {
    var text = String(status || "unknown");
    var low = text.toLowerCase();
    var cls = /work|active|online|running/.test(low) ? "live" : (/idle|pause|wait|pending/.test(low) ? "gold" : (/fail|error/.test(low) ? "red" : "muted"));
    return '<span class="cl-chip ' + cls + '">' + esc(text) + "</span>";
  }

  function pendingCard(title, detail) {
    return '<div class="cl-pending"><span class="cl-pending-badge">Backend pending</span><h4>' + esc(title) + "</h4><p>" + esc(detail) + "</p></div>";
  }

  function agentRow(agent) {
    var dept = deptName(agent.department);
    var tags = [];
    (agent.skills || []).slice(0, 3).forEach(function (skill) { tags.push('<span class="cl-tag">' + esc(skill) + "</span>"); });
    (agent.tools || []).slice(0, 3).forEach(function (tool) { tags.push('<span class="cl-tag">' + esc(tool) + "</span>"); });
    var task = agent.current_task ? String(agent.current_task) : "Waiting for work — no active task reported.";
    return '<div class="cl-agent-row">' +
      '<div class="cl-agent-avatar">' + esc(initials(agent.name)) + "</div>" +
      '<div class="cl-agent-main">' +
        '<div class="cl-agent-name"><span>' + esc(agent.name || "Clinic agent") + "</span>" + statusChip(agent.status) + "</div>" +
        '<div class="cl-agent-role">' + esc(agent.role || "Clinic agent") + " · " + esc(dept) + "</div>" +
        '<div class="cl-agent-task">' + esc(task) + "</div>" +
        (tags.length ? '<div class="cl-tag-row">' + tags.join("") + "</div>" : "") +
      "</div></div>";
  }

  function activityHtml(items, limit) {
    if (!items.length) {
      return '<div class="cl-empty">No clinic pack activity returned yet. The backend returns an empty feed for an unseeded pack; nothing is fabricated here.</div>';
    }
    return '<div class="cl-activity-list">' + items.slice(0, limit || 6).map(function (item) {
      var meta = [];
      if (item.department) meta.push(deptName(item.department));
      if (item.ago_minutes != null) meta.push(item.ago_minutes + "m ago");
      return '<div class="cl-activity-item"><span class="cl-activity-dot"></span><div>' +
        '<div class="cl-activity-title">' + esc(item.title || "Clinic activity") + "</div>" +
        '<div class="cl-activity-meta">' + esc(meta.join(" · ")) + "</div></div></div>";
    }).join("") + "</div>";
  }

  function project(point, yaw, pitch, zoom) {
    var cosY = Math.cos(yaw), sinY = Math.sin(yaw);
    var x1 = point.x * cosY - point.z * sinY;
    var z1 = point.x * sinY + point.z * cosY;
    var cosP = Math.cos(pitch), sinP = Math.sin(pitch);
    var y2 = point.y * cosP - z1 * sinP;
    var z2 = point.y * sinP + z1 * cosP;
    var perspective = 1500 / (1900 - z2);
    var scale = perspective * zoom * 0.9;
    return { x: 500 + x1 * scale, y: 335 - y2 * scale, depth: z2 };
  }

  function pointsAttr(points) {
    return points.map(function (p) { return p.x.toFixed(1) + "," + p.y.toFixed(1); }).join(" ");
  }

  function faceList(zone, yaw, pitch, zoom, flat) {
    var x1 = zone.x - zone.w / 2, x2 = zone.x + zone.w / 2;
    var z1 = zone.z - zone.d / 2, z2 = zone.z + zone.d / 2;
    var v = [
      { x: x1, y: 0, z: z1 }, { x: x2, y: 0, z: z1 }, { x: x2, y: 0, z: z2 }, { x: x1, y: 0, z: z2 },
      { x: x1, y: zone.h, z: z1 }, { x: x2, y: zone.h, z: z1 }, { x: x2, y: zone.h, z: z2 }, { x: x1, y: zone.h, z: z2 }
    ];
    var defs = [
      { idx: [4, 5, 6, 7], fill: zone.colors.top, opacity: 0.90, kind: "top" },
      { idx: [3, 2, 6, 7], fill: zone.colors.front, opacity: 0.72, kind: "front" },
      { idx: [0, 1, 5, 4], fill: zone.colors.back, opacity: 0.48, kind: "back" },
      { idx: [0, 3, 7, 4], fill: zone.colors.side, opacity: 0.66, kind: "left" },
      { idx: [1, 2, 6, 5], fill: zone.colors.side, opacity: 0.56, kind: "right" }
    ];
    if (flat) defs = defs.filter(function (def) { return def.kind === "top"; });
    return defs.map(function (def) {
      var pts = def.idx.map(function (index) { return project(v[index], yaw, pitch, zoom); });
      var depth = pts.reduce(function (sum, p) { return sum + p.depth; }, 0) / pts.length;
      return { zone: zone, pts: pts, depth: depth, fill: def.fill, opacity: def.opacity, kind: def.kind };
    });
  }

  function renderScene() {
    if (!dom.svg) return;
    var yaw = state.yaw, pitch = state.pitch, zoom = state.zoom;
    var flat = Math.abs(Math.cos(pitch)) < 0.08;
    var parts = [];

    var slab = [
      { x: -545, y: -8, z: -270 }, { x: 430, y: -8, z: -270 },
      { x: 430, y: -8, z: 270 }, { x: -545, y: -8, z: 270 }
    ].map(function (p) { return project(p, yaw, pitch, zoom); });
    parts.push('<polygon points="' + pointsAttr(slab) + '" fill="#061a2a" stroke="#18425f" stroke-width="1.2" />');

    if (!flat) {
      var routePts = ROUTE.map(function (id) {
        var zone = zoneById(id);
        return project({ x: zone.x, y: 2, z: zone.z }, yaw, pitch, zoom);
      });
      parts.push('<polyline points="' + pointsAttr(routePts) + '" fill="none" stroke="rgba(125,211,252,0.26)" stroke-width="2" stroke-dasharray="7 9" />');
    }

    var selectedZone = zoneById(state.selected);
    var selBase = [
      { x: selectedZone.x - selectedZone.w / 2 - 10, y: 1, z: selectedZone.z - selectedZone.d / 2 - 10 },
      { x: selectedZone.x + selectedZone.w / 2 + 10, y: 1, z: selectedZone.z - selectedZone.d / 2 - 10 },
      { x: selectedZone.x + selectedZone.w / 2 + 10, y: 1, z: selectedZone.z + selectedZone.d / 2 + 10 },
      { x: selectedZone.x - selectedZone.w / 2 - 10, y: 1, z: selectedZone.z + selectedZone.d / 2 + 10 }
    ].map(function (p) { return project(p, yaw, pitch, zoom); });
    parts.push('<polygon points="' + pointsAttr(selBase) + '" fill="' + selectedZone.colors.top + '" fill-opacity="0.08" stroke="' + selectedZone.colors.edge + '" stroke-width="2" stroke-dasharray="8 6" />');

    var faces = [];
    ZONES.forEach(function (zone) {
      faceList(zone, yaw, pitch, zoom, flat).forEach(function (face) { faces.push(face); });
    });
    faces.sort(function (a, b) { return a.depth - b.depth; });

    faces.forEach(function (face) {
      var selected = face.zone.id === state.selected;
      var style = "fill:" + face.fill + ";fill-opacity:" + (selected ? Math.min(1, face.opacity + 0.08) : face.opacity) +
        ";stroke:" + (selected ? "#ffffff" : face.zone.colors.edge) +
        ";stroke-width:" + (selected ? "2.4" : "1.15") +
        ";stroke-opacity:" + (selected ? "1" : "0.42") + ";";
      if (selected) style += "filter:drop-shadow(0 0 10px " + face.zone.colors.edge + ") drop-shadow(0 0 22px " + face.zone.colors.edge + "80);";
      parts.push('<polygon class="cl-face' + (selected ? " is-selected" : "") + '" data-zone="' + face.zone.id + '" points="' + pointsAttr(face.pts) + '" style="' + style + '" />');
    });

    dom.svg.innerHTML = parts.join("");

    var labelHtml = ZONES.map(function (zone) {
      var pos = project({ x: zone.x, y: zone.h + 28, z: zone.z }, yaw, pitch, zoom);
      var selected = zone.id === state.selected;
      return '<button type="button" class="cl-label' + (selected ? " is-selected" : "") + '" data-zone="' + zone.id + '" aria-pressed="' + selected + '" title="' + esc(zone.name) + '" style="left:' + (pos.x / 1000 * 100).toFixed(2) + '%;top:' + (pos.y / 680 * 100).toFixed(2) + '%;--zone-glow:' + zone.colors.edge + '">' +
        '<span class="cl-label-num">' + esc(zone.num) + '</span>' +
        '<span class="cl-label-long">' + esc(zone.name) + '</span>' +
        '<span class="cl-label-short">' + esc(zone.short) + '</span>' +
        '</button>';
    }).join("");
    dom.labels.innerHTML = labelHtml;

    if (state.follow) {
      var activeZone = zoneById(ROUTE[state.liveStep]);
      var ppos = project({ x: activeZone.x, y: activeZone.h + 65, z: activeZone.z }, yaw, pitch, zoom);
      dom.patient.hidden = false;
      dom.patient.style.left = (ppos.x / 1000 * 100).toFixed(2) + "%";
      dom.patient.style.top = (ppos.y / 680 * 100).toFixed(2) + "%";
      dom.patient.textContent = initials(patientName() || "P");
    } else {
      dom.patient.hidden = true;
    }
  }

  function renderRouteStatus() {
    if (!dom.routeStatus) return;
    var zone = zoneById(ROUTE[state.liveStep]);
    if (state.follow) {
      var name = patientName() || "clinic enquiry";
      var progress = ((state.liveStep + 1) / ROUTE.length * 100).toFixed(0);
      dom.routeStatus.innerHTML = "<strong>Following " + esc(name) + "</strong> · " +
        '<span class="cl-route-step">Step ' + (state.liveStep + 1) + " of " + ROUTE.length + " · " + esc(zone.name) + "</span>" +
        '<div class="cl-route-progress"><span style="width:' + progress + '%"></span></div>' +
        '<div style="margin-top:4px;">Guided route preview — no live patient-location API.</div>';
    } else {
      dom.routeStatus.innerHTML = "<strong>Route preview ready</strong> · Reception → Triage → Consult → Lab" +
        '<div class="cl-route-progress"><span style="width:0%"></span></div>';
    }
  }

  function renderZoneStrip() {
    if (!dom.zoneStrip) return;
    dom.zoneStrip.innerHTML = ZONES.map(function (zone) {
      var active = zone.id === state.selected;
      return '<button type="button" class="cl-zone-chip' + (active ? " is-active" : "") + '" data-zone="' + zone.id + '" title="' + esc(zone.name) + '" aria-pressed="' + active + '">' +
        '<span class="cl-zone-chip-top"><span class="cl-zone-chip-dot" style="background:' + zone.colors.top + ';box-shadow:0 0 8px ' + zone.colors.top + '"></span><span class="cl-zone-chip-num">' + esc(zone.num) + '</span></span>' +
        '<strong>' + esc(zone.short) + '</strong></button>';
    }).join("");
  }

  function renderPanel() {
    if (!dom.panel) return;
    var zone = zoneById(state.selected);
    var agents = agentList();
    var zoneAgents = agents.filter(function (agent) { return zone.depts.indexOf(agent.department) !== -1; });
    var followAgents = agents.filter(function (agent) { return agent.department === "followup" || agent.department === "reviews"; });
    var acts = activities();
    var zoneActs = acts.filter(function (item) { return zone.depts.indexOf(item.department) !== -1; });
    var routeZone = zoneById(ROUTE[state.liveStep]);
    var patientHere = state.follow && routeZone.id === zone.id;
    var html = "";

    html += '<div class="cl-panel-head">' +
      '<div class="cl-panel-title"><span class="cl-chip" style="border-color:' + zone.colors.edge + '66;color:' + zone.colors.edge + '">Zone ' + esc(zone.num) + '</span><h2>' + esc(zone.name) + '</h2></div>' +
      '<p class="cl-panel-sub">' + esc(zone.desc) + '</p></div>';

    html += '<div class="cl-pcard"><div class="cl-pcard-head"><h3>Patient in this zone</h3><span class="cl-chip ' + (patientHere ? "live" : "muted") + '">' + (patientHere ? "Route preview" : "Idle") + '</span></div>';
    if (patientHere) {
      html += '<div class="cl-agent-row"><div class="cl-agent-avatar">' + esc(initials(patientName() || "P")) + '</div><div class="cl-agent-main">' +
        '<div class="cl-agent-name"><span>' + esc(patientName() || "Clinic enquiry") + '</span><span class="cl-chip live">Following</span></div>' +
        '<div class="cl-agent-role">Guided route · step ' + (state.liveStep + 1) + ' of ' + ROUTE.length + '</div>' +
        '<div class="cl-agent-task">' + esc(routeZone.name) + ' → next stop in the preview.</div></div></div>' +
        '<p class="cl-desc" style="margin-top:9px;margin-bottom:0;">The name comes from the latest clinic pack enquiry when present. Movement is a UI route preview because no live patient-location API exists.</p>';
    } else {
      html += '<p class="cl-desc" style="margin-bottom:0;">' + (state.follow ? 'The followed patient is currently in ' + esc(routeZone.name) + '.' : 'Follow live patient is off. Turn it on to trace Reception → Triage → Consult → Lab.') + '</p>';
    }
    html += '</div>';

    html += '<div class="cl-pcard"><div class="cl-pcard-head"><h3>Agents in this zone</h3><span class="cl-chip muted">' + zoneAgents.length + ' live</span></div>';
    if (zoneAgents.length) {
      html += '<div class="cl-agent-list">' + zoneAgents.map(agentRow).join("") + '</div>';
    } else {
      html += pendingCard("No clinic pack agent mapped here", "The clinic pack roster covers Reception, Appointment diary, Appointment follow-up, Clinic billing and Patient feedback. No clinical triage, consult-scribe or lab role exists in the pack yet.");
    }
    html += '</div>';

    html += pendingCard("AI Clinical Scribe · consult notes", "No clinic API returns consult transcripts, scribe summaries or clinical notes. This panel stays visibly pending; nothing is generated or guessed.");
    html += pendingCard("Lab reports", "No lab order, result or report endpoint exists for the clinic pack. Lab report data stays Backend pending.");
    html += '<div class="cl-pcard"><div class="cl-pcard-head"><h3>Follow-up & post-visit</h3><span class="cl-chip ' + (followAgents.length ? "live" : "muted") + '">' + followAgents.length + ' agent' + (followAgents.length === 1 ? "" : "s") + '</span></div>';
    if (followAgents.length) {
      html += '<div class="cl-agent-list">' + followAgents.map(agentRow).join("") + '</div>';
    } else {
      html += pendingCard("Follow-up agent unavailable", "No follow-up or patient-feedback agent is present in the clinic pack workforce response.");
    }
    html += '<p class="cl-desc" style="margin-top:9px;margin-bottom:0;">Agent status and current task are live from workforce. Reminder delivery receipts and appointment follow-up history have no clinic read contract.</p></div>';

    html += '<div class="cl-pcard"><div class="cl-pcard-head"><h3>' + (zoneActs.length ? "Activity in this zone" : "Latest clinic activity") + '</h3><span class="cl-chip muted">' + (zoneActs.length ? zoneActs.length : acts.length) + '</span></div>' +
      activityHtml(zoneActs.length ? zoneActs : acts, 6) + '</div>';

    if (state.errors.length) {
      html += '<div class="cl-pending"><span class="cl-pending-badge">Read issue</span><h4>Some live reads failed</h4><p>' + esc(state.errors.join(" · ")) + '</p></div>';
    }

    dom.panel.innerHTML = html;
  }

  function renderOverview() {
    if (!dom.overviewStats) return;
    var kpis = (state.demo && state.demo.kpis) || {};
    var defs = [
      { key: "appointments_booked", label: "Appointments booked", suffix: "" },
      { key: "no_show_rate", label: "No-show rate", suffix: "" },
      { key: "first_reply_seconds", label: "First reply time", suffix: "s" }
    ];
    dom.overviewStats.innerHTML = defs.map(function (def) {
      var value = kpis[def.key];
      var missing = value === null || value === undefined;
      var shown = missing ? "—" : (typeof value === "number" ? String(Math.round(value * 100) / 100) : String(value));
      if (!missing && typeof value === "number" && def.suffix) shown += def.suffix;
      return '<div class="cl-stat"><div class="cl-stat-label">' + esc(def.label) + '</div><div class="cl-stat-value">' + esc(shown) + '</div><div class="cl-stat-note">' + (missing ? "Not tracked by backend yet" : "Live from clinic pack KPIs") + '</div></div>';
    }).join("");

    var company = (state.demo && state.demo.company) || (state.workforce && state.workforce.company) || {};
    dom.overviewMeta.textContent = [company.name || "Clinics Demo", company.industry_label || "Clinics", "pack=clinic"].join(" · ");

    var depts = departments();
    dom.overviewDepts.innerHTML = depts.length ? depts.map(function (dept) {
      var parts = [];
      if (dept.count != null) parts.push(dept.count + " agents");
      if (dept.working != null) parts.push(dept.working + " working");
      if (dept.online != null) parts.push(dept.online + " online");
      return '<div class="cl-dept"><div class="cl-dept-name">' + esc(dept.name || dept.key || "Department") + '</div><div class="cl-dept-meta">' + esc(parts.length ? parts.join(" · ") : "Counts not returned") + '</div></div>';
    }).join("") : '<div class="cl-empty">No clinic departments returned.</div>';

    dom.overviewActivity.innerHTML = activityHtml(activities(), 8);
    dom.overviewPending.innerHTML =
      pendingCard("Clinical operations depth", "No clinic API returns appointment slots, triage queue, consult notes, lab orders/reports or post-visit delivery status. The overview only shows pack roster, activity and tracked KPIs.") +
      pendingCard("Review-request KPI", "review_requests_sent has only a formula contract in the clinic pack and is not displayed until the backend implements a recorded value.") +
      pendingCard("Reminder delivery receipts", "Clinic pack appointment reminders and patient feedback requests have no read-only delivery history contract in this build.");
  }

  function renderStudio() {
    if (!dom.studioAgents) return;
    var agents = agentList();
    dom.studioCount.textContent = agents.length + " agent" + (agents.length === 1 ? "" : "s");
    dom.studioMeta.textContent = "Live roster from the clinic pack workforce. No mock agents are added.";
    dom.studioAgents.innerHTML = agents.length ? agents.map(function (agent) {
      return '<div class="cl-agent-card">' + agentRow(agent) + '</div>';
    }).join("") : '<div class="cl-empty">No clinic pack agents returned yet.</div>';
    dom.studioPending.innerHTML = pendingCard("Agent Studio editing & workflow dispatch", "The clinic pack roster is live read-only. No clinic-scoped write contract exists here for editing prompts/voices, adding agents or dispatching a clinic workflow.");
  }

  function renderSource() {
    if (!dom.source) return;
    dom.source.classList.remove("is-live", "is-degraded");
    if (state.loading) {
      dom.source.textContent = "Loading clinic pack…";
      return;
    }
    var ok = Boolean(state.demo || state.workforce || state.overview);
    if (ok && !state.errors.length) {
      dom.source.classList.add("is-live");
      dom.source.textContent = "Clinic pack live";
    } else if (ok) {
      dom.source.classList.add("is-degraded");
      dom.source.textContent = "Clinic pack · partial data";
    } else {
      dom.source.classList.add("is-degraded");
      dom.source.textContent = "Clinic pack unavailable";
    }
    dom.source.title = state.errors.join(" · ");
  }

  function renderAll() {
    renderSource();
    renderOverview();
    renderStudio();
    renderZoneStrip();
    renderRouteStatus();
    renderPanel();
    renderScene();
  }

  function selectZone(id, keepFollow) {
    if (!zoneById(id)) return;
    if (!keepFollow && state.follow) {
      state.follow = false;
      if (dom.followToggle) dom.followToggle.checked = false;
      stopFollow();
    }
    state.selected = id;
    renderScene();
    renderZoneStrip();
    renderPanel();
    renderRouteStatus();
  }

  function stopFollow() {
    if (followTimer) { clearInterval(followTimer); followTimer = null; }
  }

  function startFollow() {
    stopFollow();
    state.liveStep = 0;
    state.selected = ROUTE[0];
    followTimer = setInterval(function () {
      if (!state.follow) return;
      state.liveStep = (state.liveStep + 1) % ROUTE.length;
      state.selected = ROUTE[state.liveStep];
      renderScene();
      renderZoneStrip();
      renderPanel();
      renderRouteStatus();
    }, 2800);
  }

  function stopDrone() {
    if (droneTimer) { clearInterval(droneTimer); droneTimer = null; }
  }

  function startDrone() {
    stopDrone();
    droneTimer = setInterval(function () {
      if (state.view !== "drone" || state.dragging) return;
      state.yaw = (state.yaw + 0.006) % (Math.PI * 2);
      renderScene();
    }, 60);
  }

  function updateViewButtons() {
    if (!dom.viewSwitch) return;
    Array.prototype.forEach.call(dom.viewSwitch.querySelectorAll("[data-clinic-view]"), function (btn) {
      btn.classList.toggle("is-active", btn.getAttribute("data-clinic-view") === state.view);
    });
  }

  function updateZoomLabel() {
    if (dom.zoomLabel) dom.zoomLabel.textContent = Math.round(state.zoom * 100) + "%";
  }

  function setView(view) {
    if (!VIEWS[view]) return;
    state.view = view;
    state.yaw = VIEWS[view].yaw;
    state.pitch = VIEWS[view].pitch;
    state.zoom = 1;
    updateViewButtons();
    updateZoomLabel();
    renderScene();
    if (view === "drone") startDrone(); else stopDrone();
  }

  function setTab(tab) {
    state.tab = tab;
    Array.prototype.forEach.call(document.querySelectorAll("[data-clinic-tab]"), function (btn) {
      var active = btn.getAttribute("data-clinic-tab") === tab;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    var panes = { overview: dom.paneOverview, architecture: dom.paneArchitecture, studio: dom.paneStudio };
    Object.keys(panes).forEach(function (key) {
      if (panes[key]) panes[key].hidden = key !== tab;
    });
    if (tab === "architecture") {
      renderScene();
      renderZoneStrip();
      renderPanel();
    }
  }

  function bindEvents() {
    Array.prototype.forEach.call(document.querySelectorAll("[data-clinic-tab]"), function (btn) {
      btn.addEventListener("click", function () { setTab(btn.getAttribute("data-clinic-tab")); });
    });

    if (dom.viewSwitch) {
      dom.viewSwitch.addEventListener("click", function (event) {
        var btn = event.target.closest ? event.target.closest("[data-clinic-view]") : null;
        if (btn) setView(btn.getAttribute("data-clinic-view"));
      });
    }

    if (dom.svg) {
      dom.svg.addEventListener("click", function (event) {
        if (state.dragMoved) { state.dragMoved = false; return; }
        var el = event.target.closest ? event.target.closest("[data-zone]") : null;
        if (el) selectZone(el.getAttribute("data-zone"), false);
      });
    }

    if (dom.labels) {
      dom.labels.addEventListener("click", function (event) {
        var el = event.target.closest ? event.target.closest("[data-zone]") : null;
        if (el) selectZone(el.getAttribute("data-zone"), false);
      });
    }

    if (dom.zoneStrip) {
      dom.zoneStrip.addEventListener("click", function (event) {
        var el = event.target.closest ? event.target.closest("[data-zone]") : null;
        if (el) selectZone(el.getAttribute("data-zone"), false);
      });
    }

    if (dom.followToggle) {
      dom.followToggle.addEventListener("change", function () {
        state.follow = dom.followToggle.checked;
        if (state.follow) startFollow(); else stopFollow();
        renderScene();
        renderZoneStrip();
        renderPanel();
        renderRouteStatus();
      });
    }

    if (dom.zoomIn) dom.zoomIn.addEventListener("click", function () {
      state.zoom = clamp(state.zoom + 0.12, 0.65, 1.45);
      updateZoomLabel();
      renderScene();
    });
    if (dom.zoomOut) dom.zoomOut.addEventListener("click", function () {
      state.zoom = clamp(state.zoom - 0.12, 0.65, 1.45);
      updateZoomLabel();
      renderScene();
    });

    if (dom.canvasWrap) {
      dom.canvasWrap.addEventListener("pointerdown", function (event) {
        if (event.button != null && event.button > 0) return;
        state.dragging = true;
        state.dragMoved = false;
        state.startX = event.clientX;
        state.startY = event.clientY;
        state.startYaw = state.yaw;
        state.startPitch = state.pitch;
        dom.canvasWrap.classList.add("is-dragging");
        try { dom.canvasWrap.setPointerCapture(event.pointerId); } catch (err) { /* ignore */ }
      });
      dom.canvasWrap.addEventListener("pointermove", function (event) {
        if (!state.dragging) return;
        var dx = event.clientX - state.startX;
        var dy = event.clientY - state.startY;
        if (Math.abs(dx) + Math.abs(dy) > 5) state.dragMoved = true;
        state.yaw = state.startYaw + dx * 0.008;
        state.pitch = clamp(state.startPitch + dy * 0.005, 0.2, Math.PI / 2 - 0.02);
        renderScene();
      });
      var endDrag = function (event) {
        if (!state.dragging) return;
        state.dragging = false;
        dom.canvasWrap.classList.remove("is-dragging");
        try { dom.canvasWrap.releasePointerCapture(event.pointerId); } catch (err) { /* ignore */ }
      };
      dom.canvasWrap.addEventListener("pointerup", endDrag);
      dom.canvasWrap.addEventListener("pointercancel", endDrag);
      dom.canvasWrap.addEventListener("wheel", function (event) {
        event.preventDefault();
        state.zoom = clamp(state.zoom - event.deltaY * 0.0012, 0.65, 1.45);
        updateZoomLabel();
        renderScene();
      }, { passive: false });
    }
  }

  function loadClinicData() {
    Promise.allSettled([
      apiGet("/api/industry-demo?pack=clinic"),
      apiGet("/api/company/workforce?limit=200&pack=clinic"),
      apiGet("/api/company/overview?days=30&pack=clinic")
    ]).then(function (results) {
      var names = ["industry-demo", "workforce", "overview"];
      state.errors = [];
      results.forEach(function (result, index) {
        if (result.status === "fulfilled") {
          if (index === 0) state.demo = result.value;
          if (index === 1) state.workforce = result.value;
          if (index === 2) state.overview = result.value;
        } else {
          var reason = result.reason && result.reason.message ? result.reason.message : String(result.reason || "failed");
          state.errors.push(names[index] + ": " + reason);
        }
      });
      state.loading = false;
      renderAll();
    });
  }

  function init() {
    dom = {
      source: $("clinicSource"),
      paneOverview: $("clinicPaneOverview"),
      paneArchitecture: $("clinicPaneArchitecture"),
      paneStudio: $("clinicPaneStudio"),
      overviewStats: $("clinicOverviewStats"),
      overviewMeta: $("clinicOverviewMeta"),
      overviewDepts: $("clinicOverviewDepts"),
      overviewActivity: $("clinicOverviewActivity"),
      overviewPending: $("clinicOverviewPending"),
      viewSwitch: $("clinicViewSwitch"),
      zoomIn: $("clinicZoomIn"),
      zoomOut: $("clinicZoomOut"),
      zoomLabel: $("clinicZoomLabel"),
      canvasWrap: $("clinicCanvasWrap"),
      svg: $("clinicSvg"),
      labels: $("clinicLabels"),
      patient: $("clinicPatient"),
      followToggle: $("clinicFollowToggle"),
      routeStatus: $("clinicRouteStatus"),
      zoneStrip: $("clinicZoneStrip"),
      panel: $("clinicActivityPanel"),
      studioCount: $("clinicStudioCount"),
      studioMeta: $("clinicStudioMeta"),
      studioAgents: $("clinicStudioAgents"),
      studioPending: $("clinicStudioPending")
    };
    bindEvents();
    updateViewButtons();
    updateZoomLabel();
    setTab("architecture");
    renderAll();
    loadClinicData();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
