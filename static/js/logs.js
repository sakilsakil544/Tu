/* =========================================================================
   logs.js - deployment log viewer with step indicator + refresh.
   ========================================================================= */
(function () {
  "use strict";

  var logView = document.getElementById("logView");
  var refreshBtn = document.getElementById("refreshLogs");
  var select = document.getElementById("deploySelect");

  var steps = ["Build Started", "Installing Dependencies", "Build Completed",
               "Deployment Started", "Deployment Successful"];

  function refresh() {
    var deployment = select ? select.value : (new URLSearchParams(location.search).get("deployment") || "");
    var base = window.location.pathname;
    var url = base + "?deployment=" + encodeURIComponent(deployment || "");
    fetch(url, { credentials: "same-origin", headers: { "X-Requested-With": "XMLHttpRequest" } })
      .then(function (r) { return r.text(); })
      .then(function (html) {
        var parser = new DOMParser();
        var doc = parser.parseFromString(html, "text/html");
        var view = doc.getElementById("logView");
        if (view && logView) logView.textContent = view.textContent;
        updateSteps(doc);
      })
      .catch(function () { /* keep */ });
  }

  function updateSteps(doc) {
    var container = document.querySelector(".log-header");
    if (!container) return;
    var src = doc.querySelector(".log-header") || container;
    container.innerHTML = src.innerHTML;
  }

  if (refreshBtn) refreshBtn.addEventListener("click", refresh);
  if (select) select.addEventListener("change", refresh);

  // Poll while a deployment may still be running (page stays live).
  setInterval(function () {
    var badge = document.getElementById("statusBadge");
    if (badge && badge.textContent === "building") refresh();
  }, 7000);
})();
