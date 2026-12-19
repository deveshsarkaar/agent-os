/* ---------- Reports screen · data from /api/reports/summary ---------- */
(function () {
  "use strict";

  var API = "/api/reports/summary";
  var DAY_MS = 86400000;
  var view = document.getElementById("rpView");
  if (!view) return;

  var elRange = document.getElementById("rpRange");
  var elKpiLeads = document.getElementById("rpLeads");
  var elLeadsTrend = document.getElementById("rpLeadsTrend");
  var elOrders = document.getElementById("rpOrders");
  var elRevenue = document.getElementById("rpRevenue");
  var elGrowth = document.getElementById("rpGrowth");
  var elChart = document.getElementById("rpChart");
  var elAxis = document.getElementById("rpAxis");
  var elTip = document.getElementById("rpTip");
  var elServices = document.getElementById("rpServices");
  var elChartNote = document.getElementById("rpChartNote");

  var state = { days: 7, rows: [], points: [], loading: false };

  /* ---------- helpers ---------- */
  function num(v) { return typeof v === "number" && isFinite(v) ? v : null; }
  function sum(rows, key) {
    var t = 0, seen = false;
    rows.forEach(function (r) { var n = num(r[key]); if (n !== null) { t += n; seen = true; } });
    return seen ? t : null;
  }
  function fmt(n) { return n === null ? "\u2014" : n.toLocaleString("en-IN"); }
  function weekdayOf(row, i) {
    var d = row && (row.day || row.date);
    if (typeof d === "string" && /^\d{4}-\d{2}-\d{2}/.test(d)) {
      var dt = new Date(d.slice(0, 10) + "T00:00:00");
      if (!isNaN(dt)) return dt.toLocaleDateString("en-US", { weekday: "short" });
    }
    return typeof d === "string" && d.length <= 3 ? d : "D" + (i + 1);
  }
  function isoDay(row, i) {
    var d = row && (row.day || row.date);
    if (typeof d === "string" && /^\d{4}-\d{2}-\d{2}/.test(d)) return d.slice(0, 10);
    return "Day " + (i + 1);
  }

  /* ---------- auth + fetch ---------- */
  async function token() {
    try { if (typeof apiToken === "function") return await apiToken(); } catch (e) {}
    return null;
  }
  async function fetchSummary(days) {
    var url = API + "?days=" + days;
    var t = await token();
    var res = await fetch(url, t ? { headers: { Authorization: "Bearer " + t } } : {});
    if (!res.ok && t) res = await fetch(url);
    if (!res.ok) throw new Error("reports " + res.status);
    return res.json();
  }

  /* ---------- rendering ---------- */
  function renderKpis(data) {
    var rows = state.rows;
    var leads = sum(rows, "leads");

    if (elKpiLeads) elKpiLeads.textContent = fmt(leads);

    if (elLeadsTrend) {
      if (rows.length >= 2) {
        var prev = num(rows[rows.length - 2].leads);
        var last = num(rows[rows.length - 1].leads);
        if (prev !== null && last !== null) {
          if (prev === 0) {
            elLeadsTrend.textContent = last > 0 ? "new" : "\u2014";
            elLeadsTrend.className = "rp-chip" + (last > 0 ? "" : " flat");
          } else {
            var pct = Math.round(((last - prev) / prev) * 100);
            elLeadsTrend.textContent = (pct > 0 ? "+" : "") + pct + "%";
            elLeadsTrend.className = "rp-chip" + (pct < 0 ? " down" : pct === 0 ? " flat" : "");
            elLeadsTrend.title = "Latest day vs previous day";
          }
        } else {
          elLeadsTrend.textContent = "\u2014";
          elLeadsTrend.className = "rp-chip flat";
        }
      } else {
        elLeadsTrend.textContent = "\u2014";
        elLeadsTrend.className = "rp-chip flat";
      }
    }

    var totals = (data && (data.totals || data.summary)) || {};
    if (elOrders) elOrders.textContent = fmt(num(totals.orders));
    if (elRevenue) {
      var rev = num(totals.revenue);
      elRevenue.textContent = rev === null ? "\u2014" : (totals.currency || "\u20B9") + " " + rev.toLocaleString("en-IN");
    }
    if (elGrowth) {
      var g = num(totals.growth);
      elGrowth.textContent = g === null ? "\u2014" : (g > 0 ? "+" : "") + g + "%";
    }
  }

  function renderChart() {
    if (!elChart) return;
    var rows = state.rows.slice(-7);
    var vw = 320, vh = 150, pad = 6;
    var vals = rows.map(function (r) { var n = num(r.leads); return n === null ? 0 : n; });
    var max = Math.max.apply(null, vals.concat([1]));
    state.points = [];

    if (!rows.length) {
      elChart.innerHTML = "";
      if (elChartNote) elChartNote.textContent = "No report data yet. The endpoint returns nothing for this window.";
      if (elAxis) elAxis.innerHTML = "";
      return;
    }

    var step = rows.length > 1 ? (vw - pad * 2) / (rows.length - 1) : 0;
    var pts = vals.map(function (v, i) {
      var x = pad + step * i;
      var y = vh - pad - (v / max) * (vh - pad * 2);
      return { x: x, y: y, v: v, i: i };
    });
    state.points = pts;

    var line = pts.map(function (p, i) { return (i ? "L" : "M") + p.x.toFixed(1) + " " + p.y.toFixed(1); }).join(" ");
    var area = line + " L" + pts[pts.length - 1].x.toFixed(1) + " " + (vh - pad) + " L" + pts[0].x.toFixed(1) + " " + (vh - pad) + " Z";

    elChart.setAttribute("viewBox", "0 0 " + vw + " " + vh);
    elChart.setAttribute("preserveAspectRatio", "none");
    elChart.innerHTML =
      '<defs><linearGradient id="rpFill" x1="0" y1="0" x2="0" y2="1">' +
        '<stop offset="0%" stop-color="#1d6bff" stop-opacity=".55"/>' +
        '<stop offset="100%" stop-color="#1d6bff" stop-opacity="0"/>' +
      "</linearGradient></defs>" +
      '<path d="' + area + '" fill="url(#rpFill)"/>' +
      '<path d="' + line + '" fill="none" stroke="#4d8bff" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>' +
      pts.map(function (p) {
        return '<circle cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="2.6" fill="#0a1730" stroke="#7aa8ff" stroke-width="1.6" vector-effect="non-scaling-stroke"/>';
      }).join("");

    if (elAxis) {
      elAxis.innerHTML = rows.map(function (r, i) { return "<span>" + weekdayOf(r, i) + "</span>"; }).join("");
    }
    if (elChartNote) {
      elChartNote.textContent = "Leads per day from the reports API. Revenue and orders are not returned by this endpoint yet, so they show \u2014.";
    }
  }

  function renderServices(data) {
    if (!elServices) return;
    var rows = state.rows;
    var svc = (data && Array.isArray(data.services)) ? data.services : null;

    if (svc && svc.length) {
      elServices.innerHTML = svc.slice(0, 5).map(function (s) {
        var val = num(s.value) !== null ? num(s.value).toLocaleString("en-IN") : (s.value || "\u2014");
        return '<li class="rp-row">' +
          '<span class="rp-ico blue">' + (s.icon || "\u2728") + "</span>" +
          '<span class="rp-row-txt"><b>' + (s.name || "Service") + "</b><span>" + (s.sub || "") + "</span></span>" +
          '<span class="rp-row-val">' + val + "</span></li>";
      }).join("");
      return;
    }

    /* No service breakdown in the API yet: show the real activity totals, never invented values. */
    var leads = sum(rows, "leads");
    var runs = sum(rows, "runs");
    var approvals = sum(rows, "approvals");
    var items = [
      { icon: "\uD83D\uDC65", name: "Owner leads", sub: "Enquiries received", val: leads },
      { icon: "\u26A1", name: "Agent runs", sub: "AI tasks executed", val: runs },
      { icon: "\u2705", name: "Approvals", sub: "Decisions queued", val: approvals }
    ];
    elServices.innerHTML = items.map(function (it) {
      var has = it.val !== null;
      return '<li class="rp-row">' +
        '<span class="rp-ico blue">' + it.icon + "</span>" +
        '<span class="rp-row-txt"><b>' + it.name + "</b><span>" + it.sub + "</span></span>" +
        '<span class="rp-row-val' + (has ? "" : " na") + '">' + (has ? it.val.toLocaleString("en-IN") : "\u2014") + "</span></li>";
    }).join("");
  }

  /* ---------- tooltip ---------- */
  function moveTip(evt) {
    if (!elChart || !state.points.length || !elTip) return;
    var box = elChart.getBoundingClientRect();
    var cx = (evt.touches ? evt.touches[0].clientX : evt.clientX) - box.left;
    var ratio = Math.min(1, Math.max(0, cx / (box.width || 1)));
    var idx = Math.round(ratio * (state.points.length - 1));
    var p = state.points[idx];
    var row = state.rows.slice(-7)[idx] || {};
    elTip.innerHTML = "<b>" + p.v.toLocaleString("en-IN") + " leads</b><small>" + weekdayOf(row, idx) + " \u00B7 runs " +
      (num(row.runs) === null ? "\u2014" : row.runs) + " \u00B7 approvals " +
      (num(row.approvals) === null ? "\u2014" : row.approvals) + "</small>";
    elTip.style.left = (p.x / 320) * 100 + "%";
    elTip.style.top = (p.y / 150) * 100 + "%";
    elTip.classList.add("on");
  }
  if (elChart) {
    elChart.addEventListener("mousemove", moveTip);
    elChart.addEventListener("mouseleave", function () { elTip && elTip.classList.remove("on"); });
    elChart.addEventListener("touchstart", moveTip, { passive: true });
    elChart.addEventListener("touchmove", moveTip, { passive: true });
    elChart.addEventListener("touchend", function () { elTip && elTip.classList.remove("on"); });
  }

  /* ---------- load ---------- */
  async function load(days) {
    state.days = days || state.days;
    if (elRange) elRange.textContent = "Last " + state.days + " Days";
    if (state.loading) return;
    state.loading = true;
    try {
      var data = await fetchSummary(state.days);
      state.rows = (data && Array.isArray(data.days) ? data.days : []).slice();
      renderKpis(data || {});
      renderChart();
      renderServices(data || {});
    } catch (err) {
      state.rows = [];
      renderKpis({});
      renderChart();
      renderServices({});
      if (elChartNote) elChartNote.textContent = "Report endpoint unavailable (" + err.message + "). Nothing is shown rather than invented.";
    } finally {
      state.loading = false;
    }
  }

  /* ---------- open / close ---------- */
  function setTab(on) {
    document.querySelectorAll(".m-tabbar a").forEach(function (a) {
      var isReports = (a.getAttribute("href") || "") === "#reports";
      if (isReports) a.classList.toggle("on", on);
    });
  }
  function open() {
    document.body.classList.add("reports-open");
    setTab(true);
    document.querySelectorAll(".nav-item").forEach(function (n) {
      var t = (n.textContent || "").replace("New", "").trim();
      n.classList.toggle("active", t === "Reports");
    });
    if (!state.rows.length) load(state.days);
  }
  function close() {
    document.body.classList.remove("reports-open");
    setTab(false);
    document.querySelectorAll(".nav-item").forEach(function (n) {
      var t = (n.textContent || "").replace("New", "").trim();
      if (t === "Reports") n.classList.remove("active");
    });
  }

  /* sidebar + tabbar */
  document.addEventListener("click", function (e) {
    var nav = e.target.closest ? e.target.closest(".nav-item") : null;
    if (nav) {
      var label = (nav.textContent || "").replace("New", "").trim();
      if (label === "Reports") {
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation();
        open();
        return;
      }
      close();
    }
    var tab = e.target.closest ? e.target.closest(".m-tabbar a") : null;
    if (tab) {
      var href = tab.getAttribute("href") || "";
      if (href === "#reports") { e.preventDefault(); open(); }
      else close();
    }
  }, true);

  window.addEventListener("hashchange", function () {
    if (location.hash === "#reports") open(); else close();
  });

  if (elRange) {
    elRange.addEventListener("click", function () {
      var next = state.days === 7 ? 30 : 7;
      state.rows = [];
      load(next);
    });
  }

  if (location.hash === "#reports") open();
})();
