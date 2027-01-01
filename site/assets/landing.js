(function () {
  "use strict";

  // Legacy root VRT fragment redirects
  var h = window.location.hash || "";
  var legacy = ["#foundations", "#components", "#screens", "#platforms", "#diff"];
  for (var i = 0; i < legacy.length; i++) {
    if (h === legacy[i] || h.indexOf(legacy[i] + "?") === 0) {
      window.location.replace("./vrt/" + h);
      return;
    }
  }

  // Click-to-play 45s demo modal (0 media or poster bytes fetched until user clicks)
  var btnDemo = document.getElementById("btn-watch-demo");
  var demoDlg = document.getElementById("demo-dialog");
  var btnCloseDemo = document.getElementById("btn-close-demo");
  var demoVideo = document.getElementById("demo-video");
  var demoOpener = null;
  var demoWired = false;

  function prefersReducedMotion() {
    return Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  function closeDemo() {
    if (demoDlg && demoDlg.open) demoDlg.close();
  }

  if (btnDemo && demoDlg && demoVideo) {
    btnDemo.addEventListener("click", function () {
      demoOpener = document.activeElement;
      if (!demoWired) {
        demoWired = true;
        var poster = demoVideo.getAttribute("data-poster");
        if (poster) demoVideo.setAttribute("poster", poster);
        var src = demoVideo.getAttribute("data-src");
        if (src) demoVideo.setAttribute("src", src);
        var trackSrc = demoVideo.getAttribute("data-track-src");
        if (trackSrc) {
          var tr = document.createElement("track");
          tr.kind = "captions";
          tr.srclang = "en";
          tr.label = "English";
          tr.default = true;
          tr.src = trackSrc;
          demoVideo.appendChild(tr);
        }
      }
      demoDlg.showModal();
      if (btnCloseDemo) btnCloseDemo.focus();
      if (!prefersReducedMotion() && typeof demoVideo.play === "function") {
        demoVideo.play().catch(function () {});
      }
    });
    if (btnCloseDemo) btnCloseDemo.addEventListener("click", closeDemo);
    demoDlg.addEventListener("close", function () {
      if (typeof demoVideo.pause === "function") demoVideo.pause();
      var op = demoOpener;
      demoOpener = null;
      if (op && typeof op.focus === "function" && document.contains(op)) op.focus();
    });
    demoDlg.addEventListener("click", function (ev) {
      if (ev.target === demoDlg) closeDemo();
    });
  }
})();
