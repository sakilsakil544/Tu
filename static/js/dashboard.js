/* =========================================================================
   dashboard.js - live dashboard statistics + host CPU/memory polling
   ========================================================================= */
(function () {
  "use strict";

  function setNum(id, val) {
    var el = document.getElementById(id);
    if (el) el.textContent = val;
  }

  function fetchStats() {
    fetch("/api/dashboard/stats", { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (s) {
        setNum("statTotal", s.total);
        setNum("statRunning", s.running);
      })
      .catch(function () { /* keep previous values */ });

    fetch("/api/host/stats", { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (s) {
        setNum("statCpu", s.cpu + "%");
        setNum("statMemory", s.memory + "%");
      })
      .catch(function () { /* keep previous values */ });
  }

  fetchStats();
  setInterval(fetchStats, 6000);
})();
