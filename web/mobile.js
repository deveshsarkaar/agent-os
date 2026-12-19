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
  document.addEventListener("DOMContentLoaded", syncMobile);
  setInterval(syncMobile, 2000);
})();
