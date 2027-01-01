(function () {
  "use strict";

  var input = document.getElementById("docs-search-input");
  var box = document.getElementById("docs-search-results");
  if (!input || !box) return;

  var rootRel = document.body.getAttribute("data-root") || "../";
  var lang = document.body.getAttribute("data-lang") || "en";
  var indexPromise = null;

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

  function renderResults(items, query) {
    box.textContent = "";
    if (!query) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    var q = query.toLowerCase();
    var matches = [];
    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      var href = toRelativeHref(it.url);
      if (!href) continue;
      var hay = (String(it.title || "") + " " + String(it.description || "") + " " + String(it.body || "")).toLowerCase();
      if (hay.indexOf(q) !== -1) {
        matches.push({ title: String(it.title || href), href: href });
        if (matches.length >= 8) break;
      }
    }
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
      a.textContent = matches[j].title;
      li.appendChild(a);
      ul.appendChild(li);
    }
    box.appendChild(ul);
  }

  input.addEventListener("input", function () {
    var q = input.value.trim();
    if (!q) {
      box.hidden = true;
      box.textContent = "";
      return;
    }
    loadIndex().then(function (items) {
      if (Array.isArray(items)) renderResults(items, q);
    }).catch(function () {
      box.textContent = "Search index unavailable.";
      box.hidden = false;
    });
  });
})();
