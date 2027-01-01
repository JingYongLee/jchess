(function () {
  "use strict";

  var dlg = document.getElementById("docs-search-dialog");
  var btnOpen = document.getElementById("btn-open-search");
  var btnClose = document.getElementById("btn-close-search");
  var input = document.getElementById("docs-search-input");
  var box = document.getElementById("docs-search-results");
  if (!input || !box) return;

  var rootRel = document.body.getAttribute("data-root") || "../";
  var lang = document.body.getAttribute("data-lang") || "en";
  var indexPromise = null;
  var requestSeq = 0;
  var openerFocus = null;

  function loadIndex() {
    if (indexPromise) return indexPromise;
    var url = rootRel + "docs-assets/search_index." + encodeURIComponent(lang) + ".json";
    indexPromise = fetch(url, { credentials: "same-origin" }).then(function (resp) {
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      return resp.json();
    }).catch(function (err) {
      indexPromise = null;
      throw err;
    });
    return indexPromise;
  }

  function toRelativeHref(rawUrl) {
    var s = String(rawUrl || "");
    var idx = s.indexOf("/docs/");
    if (idx >= 0) return rootRel + s.slice(idx + 1).replace(/\/?$/, "/index.html");
    idx = s.indexOf("/changelog/");
    if (idx >= 0) return rootRel + s.slice(idx + 1).replace(/\/?$/, "/index.html");
    return "";
  }

  function appendHighlighted(parent, text, qLower) {
    var raw = String(text || "");
    if (!qLower) {
      parent.appendChild(document.createTextNode(raw));
      return;
    }
    var lower = raw.toLowerCase();
    var pos = 0;
    while (pos < raw.length) {
      var hit = lower.indexOf(qLower, pos);
      if (hit === -1) {
        parent.appendChild(document.createTextNode(raw.slice(pos)));
        break;
      }
      if (hit > pos) {
        parent.appendChild(document.createTextNode(raw.slice(pos, hit)));
      }
      var mk = document.createElement("mark");
      mk.textContent = raw.slice(hit, hit + qLower.length);
      parent.appendChild(mk);
      pos = hit + qLower.length;
    }
  }

  function renderResults(items, query) {
    box.textContent = "";
    if (!query) {
      var hint = document.createElement("p");
      hint.className = "muted";
      hint.textContent = "Type to search guides and changelog entries.";
      box.appendChild(hint);
      return;
    }
    var q = query.toLowerCase();
    var scored = [];
    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      var href = toRelativeHref(it.url);
      if (!href) continue;
      var title = String(it.title || href);
      var desc = String(it.description || "");
      var body = String(it.body || "");
      var score = 0;
      if (title.toLowerCase().indexOf(q) !== -1) score += 10;
      if (desc.toLowerCase().indexOf(q) !== -1) score += 5;
      if (body.toLowerCase().indexOf(q) !== -1) score += 1;
      if (score > 0) {
        scored.push({ title: title, desc: desc, href: href, score: score });
      }
    }
    scored.sort(function (a, b) { return b.score - a.score; });
    var matches = scored.slice(0, 8);
    if (matches.length === 0) {
      var p = document.createElement("p");
      p.className = "muted";
      p.textContent = "No matching pages.";
      box.appendChild(p);
      return;
    }
    var ul = document.createElement("ul");
    for (var j = 0; j < matches.length; j++) {
      var li = document.createElement("li");
      var a = document.createElement("a");
      a.href = matches[j].href;
      var tSpan = document.createElement("span");
      tSpan.className = "search-res-title";
      appendHighlighted(tSpan, matches[j].title, q);
      a.appendChild(tSpan);
      if (matches[j].desc) {
        var dSpan = document.createElement("span");
        dSpan.className = "search-res-desc";
        appendHighlighted(dSpan, matches[j].desc, q);
        a.appendChild(dSpan);
      }
      li.appendChild(a);
      ul.appendChild(li);
    }
    box.appendChild(ul);
  }

  function openSearch() {
    if (!dlg || dlg.open) return;
    openerFocus = document.activeElement;
    dlg.showModal();
    input.focus();
    input.select();
  }

  function closeSearch() {
    if (dlg && dlg.open) dlg.close();
  }

  if (btnOpen) btnOpen.addEventListener("click", openSearch);
  if (btnClose) btnClose.addEventListener("click", closeSearch);
  if (dlg) {
    dlg.addEventListener("close", function () {
      var op = openerFocus;
      openerFocus = null;
      if (op && typeof op.focus === "function" && document.contains(op)) op.focus();
    });
    dlg.addEventListener("click", function (ev) {
      if (ev.target === dlg) closeSearch();
    });
  }

  document.addEventListener("keydown", function (ev) {
    if ((ev.ctrlKey || ev.metaKey) && (ev.key === "k" || ev.key === "K")) {
      ev.preventDefault();
      if (dlg && dlg.open) closeSearch();
      else openSearch();
    }
  });

  input.addEventListener("input", function () {
    var seq = ++requestSeq;
    var q = input.value.trim();
    if (!q) {
      renderResults([], "");
      return;
    }
    loadIndex().then(function (items) {
      if (seq !== requestSeq) return;
      if (Array.isArray(items)) renderResults(items, q);
    }).catch(function () {
      if (seq !== requestSeq) return;
      box.textContent = "Search index unavailable.";
    });
  });
})();
