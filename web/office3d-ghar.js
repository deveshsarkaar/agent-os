/* =====================================================================
   FE-PROD-12 — Photoreal layered office hero (Ghar Leads)
   ---------------------------------------------------------------------
   Approach: static photoreal office photo (web/assets/office-hero.jpg)
   fills the hero; real employees from /api/company/workforce are mapped
   to desk/seat hotspots measured on that photo. Hotspots are real DOM
   buttons (click -> existing onAgentClick -> profile drawer), so the
   existing "Talk to your team" bar, meeting screen and voice hooks keep
   working through the same api: sync / resize / say / meeting / talk /
   speak / dispose.

   Desktop: photo + perspective-seated hotspots, drag to pan when zoomed,
   Ctrl/Cmd + wheel or double-click to zoom. Mobile (<=760px): the CSS
   already turns the hero canvas slot into a 300px card; we render the
   same photo as backdrop with 2D agent tiles there (no WebGL, no THREE).
   The legacy procedural scene stays below as initHero3D_legacy and is
   no longer called. ===================================================================== */
function initPhotoHero(opts) {
  opts = opts || {};
  var canvas = opts.canvas;
  var heroEl = canvas && canvas.closest ? canvas.closest(".pv-hero") : null;
  if (!canvas || !heroEl) throw new Error("Photo hero: canvas or hero missing");

  var PHOTO_SRC = "/assets/office-hero.jpg";
  var IMG_W = 2560, IMG_H = 1440;
  var ACCENTS = ["#2f6bff", "#f26a2e", "#7a4df5", "#12a594", "#c9971f", "#d6336c"];

  /* Hotspot anchors are normalised (u,v) coordinates on the 2560x1440 photo.
     They sit on the people/desks already present in the photograph:
       front-desk receptionist, leads specialist with tablet, seated site-visit
       specialist, follow-up lead at the desk, outreach lead (dark suit),
       reports analyst (yellow shirt). */
  var SLOTS = [
    { key: "front-desk", u: 0.152, v: 0.405, label: "Front Desk", want: /call|reception|front/i, accent: ACCENTS[1] },
    { key: "leads", u: 0.397, v: 0.368, label: "Leads Team", want: /lead|sales|research/i, accent: ACCENTS[0] },
    { key: "visits", u: 0.474, v: 0.430, label: "Site Visits", want: /visit|site|field/i, accent: ACCENTS[3] },
    { key: "followup", u: 0.530, v: 0.410, label: "Follow-ups", want: /follow|crm/i, accent: ACCENTS[2] },
    { key: "outreach", u: 0.612, v: 0.468, label: "Outreach", want: /outreach|marketing|content/i, accent: ACCENTS[4] },
    { key: "reports", u: 0.668, v: 0.492, label: "Reports", want: /report|analytic|data/i, accent: ACCENTS[5] }
  ];

  var employees = [];
  var liveSummary = {};
  var mtgOn = false;
  var raf = 0;
  var greetIdx = 0;
  var chatIdx = 0;
  var chatTimer = null;
  var ro = null;
  var destroyed = false;
  var cw = 0, ch = 0;
  var cover = { ox: 0, oy: 0, dw: 0, dh: 0 };
  var view = { zoom: 1, panX: 0, panY: 0 };
  var drag = null;

  function nowMs() { return (typeof performance !== "undefined" && performance.now) ? performance.now() : Date.now(); }
  function isMobile() {
    if (window.matchMedia) { try { return window.matchMedia("(max-width: 760px)").matches; } catch (e) {} }
    return (window.innerWidth || 1200) <= 760;
  }
  /* FE-PROD-15: pack pages get their own agents only — no real-estate seat labels or chatter. */
  function packSlugNow() { try { return window.PV_PACK_SLUG || "real_estate"; } catch (e) { return "real_estate"; } }
  function isRealPackNow() { return packSlugNow() === "real_estate"; }
  function packDisplayName() { try { var i = window.PV_PACK_INFO; if (i && i.name) return String(i.name); } catch (e) {} return "your team"; }
  function clamp(v, a, b) { return v < a ? a : (v > b ? b : v); }

  /* ------------------------------------------------------------ styles */
  var CSS = [
    ".pv-photo-hero .pv-hero-canvas{display:none!important}",
    ".pv-photo-hero .pv-seat-tag{display:none!important}",
    ".pv-photo-stage{position:absolute;inset:0;z-index:0;overflow:hidden;background:#071120;transition:transform .18s ease;will-change:transform}",
    ".pv-photo-img{position:absolute;inset:0;width:100%;height:100%;display:block;object-fit:cover;object-position:center 48%;pointer-events:none;user-select:none;-webkit-user-select:none}",
    ".pv-photo-stage.pv-photo-zoomable{cursor:grab}",
    ".pv-photo-stage.pv-photo-dragging{cursor:grabbing;transition:none!important}",
    ".pv-photo-hotspots{position:absolute;inset:0;z-index:4;pointer-events:none;overflow:hidden}",
    ".pv-photo-agent{position:absolute;left:0;top:0;width:clamp(40px,3.3vw,58px);height:clamp(40px,3.3vw,58px);margin:0;padding:0;border-radius:50%;border:2px solid var(--ac);background:rgba(4,14,32,.10);box-shadow:0 0 0 1px rgba(255,255,255,.24),0 0 20px var(--ac);transform:translate(-50%,-50%);pointer-events:auto;cursor:pointer;outline:none;transition:transform .18s ease,background .18s ease,box-shadow .18s ease}",
    ".pv-photo-agent:hover,.pv-photo-agent:focus-visible{transform:translate(-50%,-50%) scale(1.08);background:rgba(4,14,32,.24);box-shadow:0 0 0 2px #fff,0 0 28px var(--ac)}",
    ".pv-photo-agent:disabled{cursor:default;opacity:.75}",
    ".pv-photo-agent.pv-photo-covered{display:none!important}",
    ".pv-photo-ring{position:absolute;inset:-4px;border-radius:50%;pointer-events:none}",
    ".pv-photo-ring:after{content:\"\";position:absolute;inset:0;border-radius:50%;border:1px solid var(--ac);animation:pvPhotoPulse 2.8s ease-out infinite}",
    "@keyframes pvPhotoPulse{0%{transform:scale(1);opacity:.78}70%{transform:scale(1.34);opacity:0}100%{transform:scale(1.34);opacity:0}}",
    ".pv-photo-tag{position:absolute;left:50%;top:calc(100% + 5px);transform:translateX(-50%);display:flex;align-items:center;gap:5px;padding:4px 9px;border-radius:999px;background:rgba(4,14,30,.86);border:1px solid rgba(160,200,255,.28);backdrop-filter:blur(7px);-webkit-backdrop-filter:blur(7px);white-space:nowrap;box-shadow:0 6px 18px rgba(0,0,0,.35);pointer-events:auto}",
    /* FE-PROD-17 follow-up: the glowing circle is the only hit target today; its label was pointer-events:none, so clicks on the visible name tag fell through and missed the teammate. Label is now clickable (child of button), and ::after adds an invisible 8px halo around each pin so a near miss on the glow still hits. */
    ".pv-photo-hotspots .pv-photo-agent::after{content:\"\";position:absolute;inset:-8px;border-radius:50%}",
    ".pv-photo-name{font:700 clamp(9px,.72vw,12px)/1.15 Inter,system-ui,sans-serif;color:#fff;letter-spacing:.1px}",
    ".pv-photo-role{font:500 clamp(8px,.63vw,10.5px)/1.15 Inter,system-ui,sans-serif;color:#a9bfe0;max-width:clamp(64px,7vw,118px);overflow:hidden;text-overflow:ellipsis}",
    ".pv-photo-eq{display:none;align-items:flex-end;gap:1.5px;width:10px;height:10px}",
    ".pv-photo-eq i{display:block;width:2px;height:100%;background:var(--ac);border-radius:1px;transform-origin:bottom;animation:pvPhotoEq .8s ease-in-out infinite}",
    ".pv-photo-eq i:nth-child(2){animation-delay:.15s}",
    ".pv-photo-eq i:nth-child(3){animation-delay:.3s}",
    "@keyframes pvPhotoEq{0%,100%{transform:scaleY(.35)}50%{transform:scaleY(1)}}",
    ".pv-photo-agent.talking,.pv-photo-tile.talking{background:rgba(4,14,32,.28)!important;box-shadow:0 0 0 3px var(--ac),0 0 30px var(--ac)!important}",
    ".pv-photo-agent.talking .pv-photo-eq,.pv-photo-tile.talking .pv-photo-eq{display:inline-flex}",
    ".pv-photo-agent.talking .pv-photo-ring:after{animation:none;opacity:0}",
    ".pv-photo-agent.talking .pv-photo-name{color:var(--ac)}",
    ".pv-photo-hero.pv-photo-meeting .pv-photo-stage{filter:brightness(.68) saturate(.85)}",
    ".pv-photo-hero.pv-photo-meeting .pv-photo-agent{opacity:.35;pointer-events:none}",
    ".pv-photo-tiles{display:none}",
    "@media (max-width:760px){",
    ".pv-photo-stage{position:absolute!important;inset:auto!important;left:12px!important;right:12px!important;top:auto!important;bottom:112px!important;width:auto!important;height:300px!important;border-radius:20px!important;border:1px solid rgba(92,150,255,.32)!important;z-index:2!important;box-shadow:0 18px 44px rgba(0,0,0,.45)!important;background:#071120!important;transition:none!important}",
    ".pv-photo-img{object-position:68% 45%!important;filter:saturate(1.04) brightness(.72)!important}",
    ".pv-photo-stage:after{content:\"\";position:absolute;inset:0;background:linear-gradient(180deg,rgba(4,13,30,.30),rgba(4,13,30,.60));pointer-events:none}",
    ".pv-photo-hotspots{display:none!important}",
    ".pv-photo-tiles{display:grid;position:absolute;inset:10px;z-index:2;grid-template-columns:repeat(2,minmax(0,1fr));grid-auto-rows:1fr;gap:8px}",
    ".pv-photo-tile{position:relative;display:flex;align-items:center;gap:7px;min-width:0;padding:6px 8px;border-radius:12px;border:1px solid rgba(140,175,255,.30);background:rgba(6,18,42,.78);backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px);color:#fff;text-align:left;cursor:pointer;font-family:Inter,system-ui,sans-serif;outline:none}",
    ".pv-photo-tile:focus-visible{border-color:#fff}",
    ".pv-photo-tile:disabled{opacity:.8;cursor:default}",
    ".pv-photo-tile-ava{flex:0 0 auto;width:30px;height:30px;border-radius:50%;display:grid;place-items:center;background:var(--ac);color:#fff;font:800 11px/1 Inter,sans-serif;letter-spacing:.2px;box-shadow:0 0 0 1px rgba(255,255,255,.25)}",
    ".pv-photo-tile-txt{min-width:0;flex:1;display:flex;flex-direction:column;gap:1px}",
    ".pv-photo-tile-txt b{font:700 12px/1.2 Inter,sans-serif;color:#fff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}",
    ".pv-photo-tile-txt small{font:500 9.5px/1.2 Inter,sans-serif;color:#a9bfe0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}",
    ".pv-photo-tile-dot{flex:0 0 auto;width:7px;height:7px;border-radius:50%;background:#5b6f90}",
    ".pv-photo-tile.pv-photo-working .pv-photo-tile-dot{background:#3ddc84;box-shadow:0 0 0 3px rgba(61,220,132,.18)}",
    ".pv-photo-tile.talking .pv-photo-eq{position:absolute;right:7px;top:7px}",
    "}"
  ].join("\n");

  var styleEl = document.createElement("style");
  styleEl.id = "pvPhotoHeroCss";
  styleEl.textContent = CSS;
  document.head.appendChild(styleEl);

  heroEl.classList.add("pv-photo-hero");
  try { canvas.style.setProperty("display", "none", "important"); } catch (e) { canvas.style.display = "none"; }
  /* boot() sets aria-hidden=false on the (now hidden) canvas after we return */
  setTimeout(function () { try { canvas.setAttribute("aria-hidden", "true"); canvas.removeAttribute("role"); canvas.removeAttribute("aria-label"); } catch (e) {} }, 0);

  /* ------------------------------------------------------------ DOM */
  var stage = document.createElement("div");
  stage.className = "pv-photo-stage";
  var img = document.createElement("img");
  img.className = "pv-photo-img";
  img.alt = "";
  img.decoding = "async";
  img.draggable = false;
  img.src = PHOTO_SRC;
  stage.appendChild(img);
  var tilesEl = document.createElement("div");
  tilesEl.className = "pv-photo-tiles";
  tilesEl.setAttribute("aria-label", "Your AI team at work");
  stage.appendChild(tilesEl);
  heroEl.appendChild(stage);

  var layer = document.createElement("div");
  layer.className = "pv-photo-hotspots";
  layer.setAttribute("aria-label", "Team at work — click a teammate");
  heroEl.appendChild(layer);

  var chat = document.createElement("div");
  chat.className = "pv3d-chat-layer";
  heroEl.appendChild(chat);

  function initialsOf(name) {
    var parts = String(name || "").trim().split(/\s+/).filter(Boolean);
    var out = "";
    for (var i = 0; i < parts.length && out.length < 2; i++) out += parts[i].charAt(0).toUpperCase();
    return out || "AI";
  }

  SLOTS.forEach(function (slot) {
    slot.agent = null; slot.agentId = null; slot.working = false;
    slot.talkUntil = 0; slot.sayUntil = 0; slot.sayText = ""; slot.talking = false; slot.covered = false;

    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "pv-photo-agent";
    btn.style.setProperty("--ac", slot.accent);
    btn.disabled = true;
    btn.innerHTML = '<span class="pv-photo-ring" aria-hidden="true"></span>'
      + '<span class="pv-photo-tag"><span class="pv-photo-eq" aria-hidden="true"><i></i><i></i><i></i></span>'
      + '<b class="pv-photo-name"></b><small class="pv-photo-role"></small></span>';
    btn.addEventListener("click", function (ev) {
      ev.preventDefault();
      if (slot.agent && opts.onAgentClick) opts.onAgentClick(slot.agent.id);
    });
    layer.appendChild(btn);
    slot.btn = btn;
    slot.nameEl = btn.querySelector(".pv-photo-name");
    slot.roleEl = btn.querySelector(".pv-photo-role");

    var tile = document.createElement("button");
    tile.type = "button";
    tile.className = "pv-photo-tile";
    tile.style.setProperty("--ac", slot.accent);
    tile.disabled = true;
    tile.innerHTML = '<span class="pv-photo-tile-ava" aria-hidden="true"></span>'
      + '<span class="pv-photo-tile-txt"><b></b><small></small></span>'
      + '<span class="pv-photo-eq" aria-hidden="true"><i></i><i></i><i></i></span>'
      + '<span class="pv-photo-tile-dot" aria-hidden="true"></span>';
    tile.addEventListener("click", function (ev) {
      ev.preventDefault();
      if (slot.agent && opts.onAgentClick) opts.onAgentClick(slot.agent.id);
    });
    tilesEl.appendChild(tile);
    slot.tile = tile;
    slot.tileAva = tile.querySelector(".pv-photo-tile-ava");
    slot.tileName = tile.querySelector(".pv-photo-tile-txt b");
    slot.tileRole = tile.querySelector(".pv-photo-tile-txt small");

    var sayEl = document.createElement("div");
    sayEl.className = "pv3d-say";
    chat.appendChild(sayEl);
    slot.sayEl = sayEl;
    paintSlot(slot);
  });

  function paintSlot(s) {
    var a = s.agent;
    var name = a ? String(a.name || a.full_name || "AI teammate").trim() : "";
    var first = name ? name.split(/\s+/)[0] : "";
    var role = a ? String(a.role || a.designation || "AI specialist").trim() : "";
    var hideEmpty = !isRealPackNow() && !a;
    if (s.btn) s.btn.style.display = hideEmpty ? "none" : "";
    if (s.tile) s.tile.style.display = hideEmpty ? "none" : "";

    if (s.nameEl) s.nameEl.textContent = a ? first : s.label;
    if (s.roleEl) s.roleEl.textContent = a ? role : "Connecting…";
    if (s.btn) {
      s.btn.disabled = !a;
      s.btn.title = a ? (name + " — " + role) : s.label;
      s.btn.setAttribute("aria-label", a ? ("Open " + name + ", " + role + " profile") : (s.label + " seat"));
      s.btn.classList.toggle("pv-photo-working", !!s.working);
    }
    if (s.tile) {
      s.tile.disabled = !a;
      s.tile.setAttribute("aria-label", a ? ("Open " + name + ", " + role + " profile") : (s.label + " seat"));
      s.tile.classList.toggle("pv-photo-working", !!s.working);
    }
    if (s.tileAva) s.tileAva.textContent = a ? initialsOf(name) : "+";
    if (s.tileName) s.tileName.textContent = a ? name : s.label;
    if (s.tileRole) s.tileRole.textContent = a ? role : "Connecting…";
  }

  function isWorkingAgent(a) { return !!(a && /work|busy|active|running/i.test(String(a.status || ""))); }

  /* ------------------------------------------------------------ data sync */
  function sync(employeesIn, summary) {
    employees = Array.isArray(employeesIn) ? employeesIn.filter(Boolean) : [];
    liveSummary = summary || {};
    var used = {};
    var byId = {};
    employees.forEach(function (e) { if (e && e.id != null) byId[String(e.id)] = e; });

    /* keep existing assignments stable while the employee still exists */
    SLOTS.forEach(function (s) {
      if (s.agentId && byId[s.agentId] && !used[s.agentId]) { s.agent = byId[s.agentId]; used[s.agentId] = 1; }
      else { s.agent = null; s.agentId = null; }
    });

    /* front desk: prefer a real calling specialist, ideally a female-sounding name */
    if (!SLOTS[0].agent) {
      var calling = employees.filter(function (e) { return /call/i.test(String(e.department || "")); });
      var rec = calling.find(function (e) { return /^(Priya|Ananya|Sneha|Kavita|Meera|Aisha|Neha|Riya|Pooja|Shreya|Nidhi|Simran|Isha|Tara|Zara|Diya|Komal|Sakshi)\b/i.test(String(e.name || "")); })
        || calling.find(function (e) { return /[ai]a\b/i.test(String(e.name || "")); })
        || calling[0]
        || employees.find(function (e) { return /[ai]a\b/i.test(String(e.name || "")); })
        || employees[0] || null;
      if (rec && !used[String(rec.id)]) { SLOTS[0].agent = rec; SLOTS[0].agentId = String(rec.id); used[String(rec.id)] = 1; }
    }

    /* remaining seats: best department match first, then any free employee */
    SLOTS.forEach(function (s, idx) {
      if (idx === 0 || s.agent) return;
      var pick = null;
      employees.forEach(function (e) {
        if (pick || used[String(e.id)]) return;
        if (s.want.test(String(e.department || "") + " " + String(e.role || ""))) pick = e;
      });
      if (!pick) pick = employees.find(function (e) { return !used[String(e.id)]; }) || null;
      if (pick) { s.agent = pick; s.agentId = String(pick.id); used[String(pick.id)] = 1; }
    });

    SLOTS.forEach(function (s) { s.working = isWorkingAgent(s.agent); paintSlot(s); });
    positionHotspots();
  }

  /* ------------------------------------------------------------ layout / projection */
  function computeCover(w, h) {
    var iw = (img.naturalWidth || IMG_W), ih = (img.naturalHeight || IMG_H);
    var s = Math.max(w / iw, h / ih);
    return { dw: iw * s, dh: ih * s, ox: (w - iw * s) / 2, oy: (h - ih * s) / 2 };
  }
  function project(u, v) {
    var bx = cover.ox + u * cover.dw;
    var by = cover.oy + v * cover.dh;
    return {
      x: cw / 2 + (bx - cw / 2) * view.zoom + view.panX,
      y: ch / 2 + (by - ch / 2) * view.zoom + view.panY
    };
  }
  function applyStageTransform() {
    stage.style.transform = "translate(" + view.panX + "px," + view.panY + "px) scale(" + view.zoom + ")";
    stage.classList.toggle("pv-photo-zoomable", view.zoom > 1.01);
  }
  function positionHotspots() {
    if (isMobile() || !cw || !ch) return;
    SLOTS.forEach(function (s) {
      var p = project(s.u, s.v);
      s.btn.style.left = p.x.toFixed(1) + "px";
      s.btn.style.top = p.y.toFixed(1) + "px";
    });
    checkCoverage();
  }
  function checkCoverage() {
    if (isMobile()) { SLOTS.forEach(function (s) { s.covered = false; s.btn.classList.remove("pv-photo-covered"); }); return; }
    var blockers = [];
    [".pv-hero-copy", ".pv-teams-card", ".pv-services-dock"].forEach(function (sel) {
      var el = heroEl.querySelector(sel);
      if (el) { var r = el.getBoundingClientRect(); if (r.width && r.height) blockers.push(r); }
    });
    SLOTS.forEach(function (s) {
      var r = s.btn.getBoundingClientRect();
      if (!r.width) { s.covered = false; return; }
      var cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      var rad = Math.max(r.width, r.height) / 2 + 6;
      var covered = false;
      for (var i = 0; i < blockers.length && !covered; i++) {
        var b = blockers[i];
        if (cx + rad > b.left && cx - rad < b.right && cy + rad > b.top && cy - rad < b.bottom) covered = true;
      }
      s.covered = covered;
      s.btn.classList.toggle("pv-photo-covered", covered);
    });
  }
  function setView(z, px, py) {
    z = clamp(z, 1, 2.6);
    if (z <= 1.01) { view.zoom = 1; view.panX = 0; view.panY = 0; }
    else {
      var maxX = cw * (z - 1) / 2, maxY = ch * (z - 1) / 2;
      view.zoom = z; view.panX = clamp(px, -maxX, maxX); view.panY = clamp(py, -maxY, maxY);
    }
    applyStageTransform();
    positionHotspots();
  }

  function layout() {
    if (destroyed) return;
    if (isMobile()) {
      view.zoom = 1; view.panX = 0; view.panY = 0; applyStageTransform();
      SLOTS.forEach(function (s) { s.covered = false; s.btn.classList.remove("pv-photo-covered"); });
      return;
    }
    cw = heroEl.clientWidth || window.innerWidth || 1200;
    ch = heroEl.clientHeight || 790;
    cover = computeCover(cw, ch);
    applyStageTransform();
    positionHotspots();
  }
  var layoutRaf = 0;
  function scheduleLayout() {
    if (layoutRaf) return;
    layoutRaf = requestAnimationFrame(function () { layoutRaf = 0; layout(); });
  }

  /* ------------------------------------------------------------ zoom / drag (desktop) */
  stage.addEventListener("pointerdown", function (ev) {
    if (isMobile() || view.zoom <= 1.01) return;
    if (ev.pointerType === "mouse" && ev.button !== 0) return;
    drag = { id: ev.pointerId, x: ev.clientX, y: ev.clientY, panX: view.panX, panY: view.panY };
    try { stage.setPointerCapture(ev.pointerId); } catch (e) {}
    stage.classList.add("pv-photo-dragging");
    ev.preventDefault();
  });
  stage.addEventListener("pointermove", function (ev) {
    if (!drag || ev.pointerId !== drag.id) return;
    setView(view.zoom, drag.panX + (ev.clientX - drag.x), drag.panY + (ev.clientY - drag.y));
  });
  function endDrag(ev) {
    if (!drag || (ev && ev.pointerId !== drag.id)) return;
    drag = null; stage.classList.remove("pv-photo-dragging");
  }
  stage.addEventListener("pointerup", endDrag);
  stage.addEventListener("pointercancel", endDrag);
  stage.addEventListener("wheel", function (ev) {
    if (isMobile()) return;
    if (!(ev.ctrlKey || ev.metaKey)) return; /* pinch-zoom on trackpads / explicit zoom only, so page scroll is never hijacked */
    ev.preventDefault();
    setView(view.zoom * Math.exp(-ev.deltaY * 0.0016), view.panX, view.panY);
  }, { passive: false });
  stage.addEventListener("dblclick", function (ev) {
    if (isMobile()) return;
    if (ev.target && ev.target.closest && ev.target.closest("a,button")) return;
    if (view.zoom > 1.01) { setView(1, 0, 0); return; }
    var r = stage.getBoundingClientRect();
    var cx = ev.clientX - r.left, cy = ev.clientY - r.top;
    var z = 1.7;
    setView(z, -(z - 1) * (cx - cw / 2), -(z - 1) * (cy - ch / 2));
  });

  /* ------------------------------------------------------------ talk / greeting API */
  function normName(s) { return String(s || "").toLowerCase().replace(/[^a-z]/g, ""); }
  function findSlotByName(name) {
    var want = normName(name);
    if (!want) return null;
    for (var i = 0; i < SLOTS.length; i++) {
      var s = SLOTS[i], a = s.agent; if (!a) continue;
      var full = normName(a.name || "");
      var first = normName(String(a.name || "").trim().split(/\s+/)[0]);
      if (first && (first === want || want.indexOf(first) === 0 || first.indexOf(want) === 0)) return s;
      if (full && full.indexOf(want) === 0) return s;
    }
    return null;
  }
  function highlight(name, ms) {
    var s = findSlotByName(name);
    if (!s) return false;
    var dur = mtgOn ? 14000 : Math.max(1200, Number(ms) || 3500);
    s.talkUntil = nowMs() + dur;
    return true;
  }
  function greetSlot() {
    var mobile = isMobile();
    for (var i = 0; i < SLOTS.length; i++) { if (SLOTS[i].agent && (mobile || !SLOTS[i].covered)) return SLOTS[i]; }
    for (var j = 0; j < SLOTS.length; j++) { if (SLOTS[j].agent) return SLOTS[j]; }
    return SLOTS[0];
  }
  function greetingLine() {
    var s = greetSlot(); var a = s.agent;
    var online = (liveSummary && (liveSummary.online != null ? liveSummary.online : liveSummary.total)) || employees.length;
    var lines = [];
    if (isRealPackNow()) {
      if (a) lines.push({ title: "Hello Namaste!", body: "I am " + a.name + ", " + (a.role || "front desk specialist") + ". How can I help you today?" });
      else lines.push({ title: "Hello Namaste!", body: "Welcome to Ghar Leads. How can I help you today?" });
      lines.push({ title: "Live office", body: "Click any teammate to open their live profile." });
      if (online) lines.push({ title: "Meet the team", body: online + " AI specialists are online right now." });
      lines.push({ title: "Talk to your team", body: "Ask about leads, property matches, site visits or follow-ups." });
    } else {
      if (a) lines.push({ title: "Hello Namaste!", body: "I am " + a.name + ", " + (a.role || "AI specialist") + ". How can I help you today?" });
      else lines.push({ title: "Hello Namaste!", body: "Welcome to " + packDisplayName() + ". How can I help you today?" });
      lines.push({ title: "Live office", body: "Click any teammate to open their live profile." });
      if (online) lines.push({ title: "Meet the team", body: online + " AI specialists are online right now." });
      lines.push({ title: "Talk to your team", body: "Ask about your team's work, tasks or updates." });
    }
    return lines[greetIdx++ % lines.length];
  }

  function runGreeting(force) {
    if (destroyed) return;
    var l = greetingLine();
    if (opts.onSay) { try { opts.onSay(l.title, l.body); } catch (e) {} }
    var s = greetSlot();
    if (!s.agent) return;
    s.sayText = l.title;
    s.sayUntil = nowMs() + 5200;
    s.talkUntil = nowMs() + 2800;
  }

  var CHATTER = [
    ["Leads list ready?", "Verifying the contacts now."],
    ["Site visit confirmed?", "Sending the reminder now."],
    ["Follow-up batch ready?", "Final review is done."],
    ["Outreach draft ready?", "Sending it for approval."]
  ];
  var GENERIC_CHATTER = [
    ["Task list ready?", "Checking the details now."],
    ["Update confirmed?", "Sharing the summary now."],
    ["Follow-up ready?", "Final review is done."],
    ["Draft ready?", "Sending it for approval."]
  ];
  function chatterTick() {
    if (destroyed || mtgOn || document.hidden) return;
    var now = nowMs();
    if (SLOTS.some(function (s) { return (s.talkUntil || 0) > now + 600; })) return;
    var mobile = isMobile();
    var vis = SLOTS.filter(function (s) { return s.agent && (mobile || !s.covered); });
    if (vis.length < 2) return;
    var pool = isRealPackNow() ? CHATTER : GENERIC_CHATTER;
    var pair = pool[chatIdx % pool.length]; chatIdx++;
    var a = vis[chatIdx % vis.length];
    var b = vis[(chatIdx + 1) % vis.length];
    if (a === b) return;
    a.sayText = pair[0]; a.sayUntil = now + 4800; a.talkUntil = now + 3000;
    b.sayText = pair[1]; b.sayUntil = now + 6200; b.talkUntil = now + 5000;
  }
  chatTimer = setInterval(chatterTick, 15000);

  function meetingSet(on) {
    if (on === mtgOn) return;
    mtgOn = !!on;
    heroEl.classList.toggle("pv-photo-meeting", mtgOn);
    if (mtgOn) {
      SLOTS.forEach(function (s) { s.talkUntil = 0; s.sayUntil = 0; s.talking = false; s.btn.classList.remove("talking"); s.tile.classList.remove("talking"); if (s.sayEl) s.sayEl.classList.remove("on"); });
    }
  }

  /* ------------------------------------------------------------ animation loop: speech bubbles + talking waveform */
  function frame() {
    if (destroyed) return;
    raf = requestAnimationFrame(frame);
    if (document.hidden) return;
    var now = nowMs();
    for (var i = 0; i < SLOTS.length; i++) {
      var s = SLOTS[i];
      var talking = !mtgOn && now < (s.talkUntil || 0);
      if (talking !== s.talking) {
        s.talking = talking;
        s.btn.classList.toggle("talking", talking);
        s.tile.classList.toggle("talking", talking);
      }
      var showSay = !mtgOn && now < (s.sayUntil || 0) && !!s.sayText;
      if (showSay) {
        var ref = isMobile() ? s.tile : s.btn;
        var rr = ref.getBoundingClientRect();
        if (!rr.width) { s.sayEl.classList.remove("on"); continue; }
        var cr = chat.getBoundingClientRect();
        if (s.sayEl.textContent !== s.sayText) s.sayEl.textContent = s.sayText;
        s.sayEl.style.left = (rr.left + rr.width / 2 - cr.left) + "px";
        s.sayEl.style.top = (rr.top - cr.top - 4) + "px";
        s.sayEl.style.transform = "translate(-50%,-100%)";
        if (!s.sayEl.classList.contains("on")) s.sayEl.classList.add("on");
      } else if (s.sayEl.classList.contains("on")) {
        s.sayEl.classList.remove("on");
      }
    }
  }

  /* ------------------------------------------------------------ boot */
  if (img.complete && img.naturalWidth) { /* already cached */ }
  img.addEventListener("load", function () { if (img.naturalWidth) { IMG_W = img.naturalWidth; IMG_H = img.naturalHeight; } scheduleLayout(); });
  img.addEventListener("error", function () { /* keep dark stage; hero text + hotspots still usable */ });

  if (window.ResizeObserver) { try { ro = new ResizeObserver(scheduleLayout); ro.observe(heroEl); } catch (e) {} }
  window.addEventListener("resize", scheduleLayout);
  layout();
  setTimeout(layout, 120);
  setTimeout(layout, 450);

  /* replace the legacy hint copy with accurate photoreal wording */
  try {
    var hint = heroEl.querySelector(".pv-live-hint");
    if (hint) hint.innerHTML = "<i></i> Live office &middot; Click a teammate";
  } catch (e) {}

  raf = requestAnimationFrame(frame);
  setTimeout(function () { runGreeting(false); }, 900);
  setTimeout(function () { runGreeting(false); }, 7800);

  return {
    sync: sync,
    resize: layout,
    say: function () { runGreeting(true); },
    meeting: function (on) { meetingSet(on !== false); },
    talk: function (name, ms) { if (mtgOn) { var s = findSlotByName(name); if (s) { s.talkUntil = nowMs() + 14000; return true; } return false; } return highlight(name, ms); },
    speak: function (name, ms) { return highlight(name, ms); },
    dispose: function () {
      destroyed = true;
      cancelAnimationFrame(raf); if (layoutRaf) cancelAnimationFrame(layoutRaf);
      if (chatTimer) clearInterval(chatTimer);
      window.removeEventListener("resize", scheduleLayout);
      if (ro) { try { ro.disconnect(); } catch (e) {} }
      try { heroEl.classList.remove("pv-photo-hero", "pv-photo-meeting"); } catch (e) {}
      try { stage.remove(); layer.remove(); chat.remove(); styleEl.remove(); } catch (e) {}
      try { canvas.style.removeProperty("display"); } catch (e) {}
    }
  };
}

export function initHero3D(opts) {
  return initPhotoHero(opts);
}

/* Compatibility for any older importer of this module. */
export function initOffice3D(opts) {
  return initPhotoHero(opts);
}
