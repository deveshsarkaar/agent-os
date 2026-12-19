/* mobile shell counters: agents online and approval count */
(function () {
  function num(v) { return typeof v === "number" ? String(v) : "0"; }
  function syncMobile() {
    try {
      if (typeof state === "undefined") return;
      var a = document.getElementById("mAgents");
      if (a) a.textContent = num((state.agents || []).length);
      var p = document.getElementById("mApprNum");
      if (p) p.textContent = num((state.approvals || []).length);
    } catch (e) {}
  }
  function kickScene() {
    try { window.dispatchEvent(new Event("resize")); } catch (e) {}
  }
  function containPills() {
    try {
      var box = document.querySelector(".office-canvas");
      if (!box) return;
      var c = box.getBoundingClientRect();
      if (!c.width) return;
      var pills = box.querySelectorAll(".zone-pill");
      for (var pass = 0; pass < 3; pass++) {
        for (var i = 0; i < pills.length; i++) {
          var el = pills[i];
          var r = el.getBoundingClientRect();
          var dx = 0, dy = 0;
          if (r.right > c.right - 8) dx = (c.right - 8) - r.right;
          if (r.left < c.left + 8) dx = (c.left + 8) - r.left;
          if (r.bottom > c.bottom - 54) dy = (c.bottom - 54) - r.bottom;
          if (r.top < c.top + 8) dy = (c.top + 8) - r.top;
          if (dx) el.style.left = (parseFloat(el.style.left || "50") + dx / c.width * 100) + "%";
          if (dy) el.style.top = (parseFloat(el.style.top || "50") + dy / c.height * 100) + "%";
        }
      }
    } catch (e) {}
  }
  document.addEventListener("DOMContentLoaded", function () {
    syncMobile(); kickScene(); containPills();
    setTimeout(containPills, 500); setTimeout(containPills, 1600); setInterval(containPills, 2500);
    setTimeout(kickScene, 400);
    setTimeout(kickScene, 1500);
  });
  window.addEventListener("load", kickScene);
  setInterval(syncMobile, 2000);
})();
