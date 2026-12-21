/* =========================================================================
   app.js - live status polling on the application detail page.
   ========================================================================= */
(function () {
  "use strict";

  var appId = window.location.pathname.match(/\/apps\/(\d+)/);
  if (!appId) return;
  appId = appId[1];

  function updateBadge(el, text, cls) {
    if (!el) return;
    el.textContent = text;
    el.className = "badge badge-" + cls;
  }

  function poll() {
    fetch("/api/apps/" + appId + "/status", { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (s) {
        updateBadge(document.getElementById("statusBadge"), s.status, s.status);
        var bcls = "not_built";
        if (s.build_status === "succeeded") bcls = "succeeded";
        else if (s.build_status === "building") bcls = "building";
        else if (s.build_status === "failed") bcls = "failed";
        updateBadge(document.getElementById("buildBadge"), "build: " + s.build_status, bcls);
      })
      .catch(function () { /* transient */ });
  }

  setInterval(poll, 6000);
})();
