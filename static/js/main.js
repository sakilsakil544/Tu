/* =========================================================================
   SAKIL BotHoster - main.js
   Particles, sidebar, toasts, loading bar, flash dismissal, CSRF helper.
   ========================================================================= */

(function () {
  "use strict";

  // ---- animated particles -------------------------------------------------
  function initParticles() {
    var canvas = document.getElementById("particles");
    if (!canvas) return;
    var ctx = canvas.getContext("2d");
    var particles = [];
    var count = window.innerWidth < 700 ? 40 : 80;
    var colors = ["#00ff88", "#7dffb3", "#00e5ff", "#a855f7", "#ff4dd8"];

    function resize() {
      canvas.width = window.innerWidth;
      canvas.height = window.innerHeight;
    }
    resize();
    window.addEventListener("resize", resize);

    function makeParticle(randPos) {
      return {
        x: randPos ? Math.random() * canvas.width : canvas.width / 2,
        y: randPos ? Math.random() * canvas.height : canvas.height / 2,
        r: Math.random() * 1.8 + 0.6,
        vx: (Math.random() - 0.5) * 0.4,
        vy: (Math.random() - 0.5) * 0.4,
        color: colors[Math.floor(Math.random() * colors.length)],
        tw: Math.random() * Math.PI * 2,
      };
    }

    for (var i = 0; i < count; i++) particles.push(makeParticle(true));

    function draw() {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      for (var i = 0; i < particles.length; i++) {
        var p = particles[i];
        p.x += p.vx;
        p.y += p.vy;
        p.tw += 0.02;
        if (p.x < 0 || p.x > canvas.width) p.vx *= -1;
        if (p.y < 0 || p.y > canvas.height) p.vy *= -1;
        ctx.globalAlpha = 0.5 + 0.5 * Math.sin(p.tw);
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.fillStyle = p.color;
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      requestAnimationFrame(draw);
    }
    draw();
  }

  // ---- sidebar toggle -------------------------------------------------------
  function initSidebar() {
    var toggle = document.getElementById("menuToggle");
    var sidebar = document.getElementById("sidebar");
    if (!toggle || !sidebar) return;
    toggle.addEventListener("click", function () {
      sidebar.classList.toggle("open");
    });
    document.addEventListener("click", function (e) {
      if (sidebar.classList.contains("open") &&
          !sidebar.contains(e.target) &&
          !toggle.contains(e.target)) {
        sidebar.classList.remove("open");
      }
    });
  }

  // ---- toasts ----------------------------------------------------------------
  function toast(msg, type) {
    var el = document.getElementById("toast");
    if (!el) return;
    el.textContent = msg;
    el.style.borderColor = type === "error" ? "#f43f5e" : "#22d3a5";
    el.classList.add("show");
    clearTimeout(el._t);
    el._t = setTimeout(function () { el.classList.remove("show"); }, 3200);
  }
  window.SakilToast = toast;

  // ---- auto-dismiss flash alerts ----------------------------------------------
  function initAlerts() {
    document.querySelectorAll(".alert").forEach(function (a) {
      setTimeout(function () {
        a.style.transition = "opacity .5s, transform .5s";
        a.style.opacity = "0";
        a.style.transform = "translateY(-6px)";
        setTimeout(function () { a.remove(); }, 520);
      }, 5200);
    });
  }

  // ---- CSRF helper ------------------------------------------------------------
  function getCookie(name) {
    var m = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
    return m ? decodeURIComponent(m[1]) : null;
  }
  window.csrf = function () { return getCookie("csrf_token") || ""; };

  // ---- fetch helper that injects CSRF on POST ---------------------------------
  window.sakilFetch = function (url, opts) {
    opts = opts || {};
    opts.headers = opts.headers || {};
    if (opts.method && opts.method.toUpperCase() !== "GET") {
      opts.headers["X-CSRFToken"] = csrf();
    }
    if (opts.body && typeof opts.body !== "string") {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.body);
    }
    return fetch(url, opts);
  };

  // ---- global error handler -----------------------------------------------------
  window.addEventListener("error", function (e) {
    if (e.message && e.message.indexOf("particles") === -1) {
      console.error("[SAKIL BotHoster]", e.message);
    }
  });

  document.addEventListener("DOMContentLoaded", function () {
    initParticles();
    initSidebar();
    initAlerts();
  });
})();
