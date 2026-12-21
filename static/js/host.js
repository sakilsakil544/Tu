/* =========================================================================
   host.js - hosting form behaviour: ZIP UPLOAD / PASTE CODE switcher.
   ========================================================================= */
(function () {
  "use strict";

  var modeInput = document.getElementById("mode");
  var modeSegs = document.querySelectorAll("#modeSegmented .seg");
  var uploadFields = document.getElementById("uploadFields");
  var pasteFields = document.getElementById("pasteFields");
  var uploadFile = document.getElementById("uploadFile");
  var pasteCode = document.getElementById("pasteCode");
  var submitBtn = document.getElementById("submitHost");
  var hostForm = document.getElementById("hostForm");
  var appName = document.getElementById("appName");

  // keep both entrypoint fields in sync (only one is submitted)
  var entryA = document.getElementById("entryFile");
  var entryB = document.getElementById("entryFile2");
  if (entryA && entryB) {
    entryA.addEventListener("input", function () { entryB.value = entryA.value; });
    entryB.addEventListener("input", function () { entryA.value = entryB.value; });
  }

  function setMode(mode) {
    if (modeInput) modeInput.value = mode;
    modeSegs.forEach(function (s) {
      s.classList.toggle("active", s.dataset.mode === mode);
    });
    if (uploadFields) uploadFields.hidden = mode !== "upload";
    if (pasteFields) pasteFields.hidden = mode !== "paste";
    if (uploadFile) uploadFile.required = mode === "upload";
    if (pasteCode) pasteCode.required = mode === "paste";
    if (submitBtn) {
      submitBtn.textContent = mode === "upload" ? "📤 Deploy Upload" : "⌨ Deploy Pasted Code";
    }
  }

  // --- inline validation -------------------------------------------------
  function setError(field, msg) {
    var box = document.getElementById(field.id + "-error");
    if (!msg) {
      if (box) box.textContent = "";
      field.classList.remove("input-error");
      return;
    }
    if (!box) {
      box = document.createElement("small");
      box.id = field.id + "-error";
      box.className = "field-error";
      var parent = field.closest(".field");
      if (parent) parent.appendChild(box);
    }
    box.textContent = msg;
    field.classList.add("input-error");
  }

  function validate() {
    var ok = true;
    var name = (appName && appName.value || "").trim();
    if (!name) {
      setError(appName, "Application name is required.");
      ok = false;
    } else if (name.length < 3) {
      setError(appName, "Application name must be at least 3 characters.");
      ok = false;
    } else if (name.length > 60) {
      setError(appName, "Application name must be at most 60 characters.");
      ok = false;
    } else {
      setError(appName, "");
    }

    var mode = (modeInput && modeInput.value) || "upload";
    if (mode === "upload" && uploadFile && !uploadFile.files.length) {
      setError(uploadFile, "Please choose a .py or .zip file to upload.");
      ok = false;
    } else if (uploadFile) {
      setError(uploadFile, "");
    }

    if (mode === "paste" && pasteCode && !pasteCode.value.trim()) {
      setError(pasteCode, "Please paste your Python source code.");
      ok = false;
    } else if (pasteCode) {
      setError(pasteCode, "");
    }
    return ok;
  }

  if (hostForm) {
    hostForm.addEventListener("submit", function (e) {
      if (!validate()) {
        e.preventDefault();
        var firstErr = hostForm.querySelector(".input-error");
        if (firstErr) firstErr.focus();
      }
    });
    [appName, uploadFile, pasteCode].forEach(function (f) {
      if (!f) return;
      f.addEventListener("input", function () { setError(f, ""); });
      f.addEventListener("change", function () { setError(f, ""); });
    });
  }

  if (modeSegs.length) {
    modeSegs.forEach(function (s) {
      s.addEventListener("click", function () {
        setMode(s.dataset.mode);
        if (s.dataset.mode === "upload" && uploadFile) setError(uploadFile, "");
        if (s.dataset.mode === "paste" && pasteCode) setError(pasteCode, "");
      });
    });
    setMode(modeInput ? modeInput.value || "upload" : "upload");
  }
})();
