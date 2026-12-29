/* Ghar Leads live 3D hero bootstrap — Dec 2026 */
(function () {
  var PACK_SLUG = "real_estate";
  try {
    var p = window.PV_PACK_SLUG;
    if (!p) { try { p = new URLSearchParams(location.search).get("pack"); } catch (e) {} }
    if (p && /^[a-z0-9_-]{1,48}$/.test(p)) PACK_SLUG = p;
  } catch (e) {}
  var IS_REAL_PACK = PACK_SLUG === "real_estate";

  function packDisplayName() {
    try { var info = window.PV_PACK_INFO; if (info && info.name) return String(info.name); } catch (e) {}
    return PACK_SLUG.replace(/[_-]/g, " ").replace(/\b[a-z]/g, function (c) { return c.toUpperCase(); });
  }

  function boot() {
    var canvas = document.getElementById("pvHeroCanvas");
    var hero = canvas && canvas.closest ? canvas.closest(".pv-hero") : null;
    if (!canvas || !hero) return;
    if (window.__pvHeroStarting) return;
    window.__pvHeroStarting = true;

    import("/office3d-ghar.js?v=7").then(function (mod) {
      var api;
      try {
        api = mod.initHero3D({
          canvas: canvas,
          onSay: function (title, body) {
            var b = document.querySelector(".pv-assistant-bubble b");
            var s = document.querySelector(".pv-assistant-bubble > div > span");
            if (b && title) b.textContent = title;
            if (s && body) s.textContent = body;
          },
          onAgentClick: function (id) {
            window.dispatchEvent(new CustomEvent("pv-agent-click", { detail: { id: id } }));
          }
        });
        hero.classList.add("pv-live");
        if (api.resize) { api.resize(); requestAnimationFrame(function () { api.resize(); }); }
        canvas.setAttribute("aria-hidden", "false");
        canvas.setAttribute("role", "img");
        canvas.setAttribute("aria-label", "Live 3D " + (IS_REAL_PACK ? "Ghar Leads" : packDisplayName()) + " office with clickable AI team members");
      } catch (err) {
        console.warn("Ghar Leads live 3D hero unavailable", err);
        hero.classList.remove("pv-live");
        hero.classList.add("pv-no-webgl");
        window.__pvHeroStarting = false;
        return;
      }

      window.PVHERO3D = api;
      window.addEventListener("pv-hero-sync", function (ev) {
        var d = ev && ev.detail ? ev.detail : {};
        api.sync(d.employees || [], d.summary || {});
      });

      var retryTimer = null;
      function syncPackDemo(data) {
        var agents = Array.isArray(data && data.agents) ? data.agents : [];
        api.sync(agents, { total: agents.length, online: agents.length, working: 0 });
        try {
          var label = (data && data.company && (data.company.industry_label || data.company.name)) || packDisplayName();
          canvas.setAttribute("aria-label", "Live 3D " + label + " office with clickable AI team members");
        } catch (e) {}
      }
      function pullPackDemo() {
        if (document.hidden) return;
        fetch("/api/industry-demo?pack=" + encodeURIComponent(PACK_SLUG), { credentials: "same-origin", headers: { Accept: "application/json" } })
          .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
          .then(syncPackDemo)
          .catch(function () { /* keep the pack roster from pv-hero-sync; retry below */ });
      }
      function pullWorkforce() {
        if (document.hidden) return;
        fetch("/api/company/workforce?limit=200", { credentials: "same-origin" })
          .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
          .then(function (data) { api.sync(data.employees || [], data.summary || {}); })
          .catch(function () { /* scene remains live/generic until backend responds; retry below */ });
      }
      if (IS_REAL_PACK) pullWorkforce(); else pullPackDemo();
      retryTimer = setInterval(IS_REAL_PACK ? pullWorkforce : pullPackDemo, 14000);
      window.addEventListener("beforeunload", function () { if (retryTimer) clearInterval(retryTimer); });
    }).catch(function (err) {
      console.warn("Ghar Leads live 3D module failed to load", err);
      hero.classList.remove("pv-live");
      hero.classList.add("pv-no-webgl");
      window.__pvHeroStarting = false;
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
