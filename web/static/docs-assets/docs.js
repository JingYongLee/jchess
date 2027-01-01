(function () {
  "use strict";

  // Collapse mobile nav drawer on narrow viewports so H1 stays near top of viewport
  var drawer = document.querySelector(".nav-drawer");
  if (drawer && window.matchMedia && window.matchMedia("(max-width: 820px)").matches) {
    drawer.removeAttribute("open");
  }

  // Add copy buttons to prose code blocks
  var pres = document.querySelectorAll(".prose pre");
  for (var i = 0; i < pres.length; i++) {
    var pre = pres[i];
    if (pre.parentElement && pre.parentElement.classList.contains("code-wrap")) continue;
    var wrap = document.createElement("div");
    wrap.className = "code-wrap";
    pre.parentNode.insertBefore(wrap, pre);
    wrap.appendChild(pre);

    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn-code-copy";
    btn.textContent = "Copy";
    (function (codePre, copyBtn) {
      copyBtn.addEventListener("click", function () {
        var txt = (codePre.textContent || "").trim();
        if (!txt || !navigator.clipboard || !navigator.clipboard.writeText) return;
        navigator.clipboard.writeText(txt).then(function () {
          copyBtn.textContent = "Copied";
          window.setTimeout(function () { copyBtn.textContent = "Copy"; }, 1600);
        }).catch(function () {});
      });
    })(pre, btn);
    wrap.appendChild(btn);
  }

  // IntersectionObserver scroll-spy for sticky right TOC rail
  var tocLinks = document.querySelectorAll("[data-toc-link]");
  if (tocLinks.length > 0 && typeof IntersectionObserver === "function") {
    var linkById = new Map();
    var headings = [];
    for (var j = 0; j < tocLinks.length; j++) {
      var id = tocLinks[j].getAttribute("data-toc-link");
      if (!id) continue;
      linkById.set(id, tocLinks[j]);
      var h = document.getElementById(id);
      if (h) headings.push(h);
    }
    if (headings.length > 0) {
      var setActive = function (activeId) {
        linkById.forEach(function (a, key) {
          a.classList.toggle("is-current", key === activeId);
        });
      };
      var obs = new IntersectionObserver(function (entries) {
        for (var k = 0; k < entries.length; k++) {
          if (entries[k].isIntersecting) {
            setActive(entries[k].target.id);
            break;
          }
        }
      }, { rootMargin: "-80px 0px -70% 0px", threshold: 0 });
      headings.forEach(function (h) { obs.observe(h); });
    }
  }
})();
