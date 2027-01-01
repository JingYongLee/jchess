(function () {
  "use strict";

  var h = window.location.hash || "";
  var legacy = ["#foundations", "#components", "#screens", "#platforms", "#diff"];
  for (var i = 0; i < legacy.length; i++) {
    if (h === legacy[i] || h.indexOf(legacy[i] + "?") === 0) {
      window.location.replace("./vrt/" + h);
      return;
    }
  }

  var btn = document.getElementById("btn-copy-install");
  var cmd = document.getElementById("install-cmd");
  var status = document.getElementById("copy-status");
  if (btn && cmd) {
    btn.addEventListener("click", function () {
      var text = (cmd.textContent || "").trim();
      if (!text || !navigator.clipboard || !navigator.clipboard.writeText) {
        if (status) status.textContent = "Select and copy the command manually.";
        return;
      }
      navigator.clipboard.writeText(text).then(function () {
        btn.textContent = "Copied";
        if (status) status.textContent = "Download command copied to clipboard.";
        window.setTimeout(function () { btn.textContent = "Copy download command"; }, 1800);
      }).catch(function () {
        if (status) status.textContent = "Clipboard access unavailable; copy the command manually.";
      });
    });
  }
})();
