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
  document.addEventListener("DOMContentLoaded", function () {
    syncMobile(); kickScene();
    setTimeout(kickScene, 400);
    setTimeout(kickScene, 1500);
  });
  window.addEventListener("load", kickScene);
  setInterval(syncMobile, 2000);
})();
