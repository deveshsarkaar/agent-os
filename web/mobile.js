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
  function clampPills() {
    try {
      var pills = document.querySelectorAll(".zone-pill");
      for (var i = 0; i < pills.length; i++) {
        var el = pills[i];
        var left = parseFloat(el.style.left || "50");
        var top = parseFloat(el.style.top || "50");
        if (left > 74) left = 74;
        if (left < 26) left = 26;
        if (top > 80) top = 80;
        if (top < 14) top = 14;
        el.style.left = left + "%";
        el.style.top = top + "%";
      }
    } catch (e) {}
  }
  document.addEventListener("DOMContentLoaded", function () {
    syncMobile(); kickScene(); clampPills();
    setTimeout(clampPills, 500); setTimeout(clampPills, 1600);
    setTimeout(kickScene, 400);
    setTimeout(kickScene, 1500);
  });
  window.addEventListener("load", kickScene);
  setInterval(syncMobile, 2000);
})();
