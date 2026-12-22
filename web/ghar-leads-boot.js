/* Ghar Leads live 3D hero bootstrap — Dec 2026 */
(function () {
  function boot() {
    var canvas = document.getElementById("pvHeroCanvas");
    var hero = canvas && canvas.closest ? canvas.closest(".pv-hero") : null;
    if (!canvas || !hero) return;
    if (window.__pvHeroStarting) return;
    window.__pvHeroStarting = true;

    import("/office3d-ghar.js?v=1").then(function (mod) {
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
        canvas.setAttribute("aria-label", "Live 3D Ghar Leads office with clickable AI team members");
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
      function pullWorkforce() {
        if (document.hidden) return;
        fetch("/api/company/workforce?limit=200", { credentials: "same-origin" })
          .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
          .then(function (data) { api.sync(data.employees || [], data.summary || {}); })
          .catch(function () { /* scene remains live/generic until backend responds; retry below */ });
      }
      pullWorkforce();
      retryTimer = setInterval(pullWorkforce, 14000);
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
