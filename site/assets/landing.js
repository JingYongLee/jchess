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

  // WAI-ARIA Platform Tabs (progressive enhancement; all panels visible under zero-JS)
  var root = document.getElementById("platform-tabs-root");
  var tabs = root ? Array.prototype.slice.call(root.querySelectorAll('[role="tab"]')) : [];
  var panels = root ? Array.prototype.slice.call(root.querySelectorAll('[role="tabpanel"]')) : [];
  var activePanelId = "panel-linux";

  function activateTab(tab, focusTab) {
    if (!tab) return;
    var targetId = tab.getAttribute("aria-controls") || "";
    activePanelId = targetId;
    for (var j = 0; j < tabs.length; j++) {
      var isSel = tabs[j] === tab;
      tabs[j].setAttribute("aria-selected", isSel ? "true" : "false");
      tabs[j].setAttribute("tabindex", isSel ? "0" : "-1");
      tabs[j].classList.toggle("is-active", isSel);
    }
    for (var k = 0; k < panels.length; k++) {
      panels[k].hidden = panels[k].id !== targetId;
    }
    if (focusTab) tab.focus();
  }

  if (root && tabs.length > 0 && panels.length > 0) {
    root.setAttribute("data-tabs-ready", "1");
    activateTab(tabs[0], false);
    for (var t = 0; t < tabs.length; t++) {
      (function (idx) {
        tabs[idx].addEventListener("click", function () {
          activateTab(tabs[idx], false);
        });
        tabs[idx].addEventListener("keydown", function (ev) {
          var next = idx;
          if (ev.key === "ArrowRight") next = (idx + 1) % tabs.length;
          else if (ev.key === "ArrowLeft") next = (idx - 1 + tabs.length) % tabs.length;
          else if (ev.key === "Home") next = 0;
          else if (ev.key === "End") next = tabs.length - 1;
          else return;
          ev.preventDefault();
          activateTab(tabs[next], true);
        });
      })(t);
    }
  }

  // Copy active platform command
  var btn = document.getElementById("btn-copy-install");
  var status = document.getElementById("copy-status");
  if (btn) {
    btn.addEventListener("click", function () {
      var activePanel = document.getElementById(activePanelId);
      var cmdEl = activePanel ? activePanel.querySelector(".panel-cmd") : document.getElementById("install-cmd");
      var text = cmdEl ? (cmdEl.textContent || "").trim() : "";
      if (!text || !navigator.clipboard || !navigator.clipboard.writeText) {
        if (status) status.textContent = "Select and copy the command manually.";
        return;
      }
      navigator.clipboard.writeText(text).then(function () {
        btn.textContent = "Copied";
        if (status) status.textContent = "Command copied to clipboard.";
        window.setTimeout(function () { btn.textContent = "Copy command"; }, 1800);
      }).catch(function () {
        if (status) status.textContent = "Clipboard access unavailable; copy the command manually.";
      });
    });
  }

  // Click-to-play 24s demo modal (0 media bytes fetched until user clicks)
  var btnDemo = document.getElementById("btn-watch-demo");
  var demoDlg = document.getElementById("demo-dialog");
  var btnCloseDemo = document.getElementById("btn-close-demo");
  var demoVideo = document.getElementById("demo-video");
  var demoOpener = null;
  var demoWired = false;
  var reducedMotion = Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

  function closeDemo() {
    if (demoDlg && demoDlg.open) demoDlg.close();
  }

  if (btnDemo && demoDlg && demoVideo) {
    btnDemo.addEventListener("click", function () {
      demoOpener = document.activeElement;
      if (!demoWired) {
        demoWired = true;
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
      if (!reducedMotion && typeof demoVideo.play === "function") {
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
