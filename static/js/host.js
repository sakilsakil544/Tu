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

  if (modeSegs.length) {
    modeSegs.forEach(function (s) {
      s.addEventListener("click", function () { setMode(s.dataset.mode); });
    });
    setMode(modeInput ? modeInput.value || "upload" : "upload");
  }
})();
