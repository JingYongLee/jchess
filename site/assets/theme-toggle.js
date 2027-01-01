(function () {
  "use strict";

  var KEY = "jchess.theme";
  var root = document.documentElement;

  function currentTheme() {
    return root.getAttribute("data-theme") === "light" ? "light" : "dark";
  }

  function syncButtons(theme) {
    var isLight = theme === "light";
    var label = isLight ? "Switch to Obsidian Ruby Dark" : "Switch to Porcelain Light";
    var glyph = isLight ? "\u263E\uFE0E" : "\u2600\uFE0E";
    var buttons = document.querySelectorAll("[data-theme-toggle]");
    for (var i = 0; i < buttons.length; i++) {
      var btn = buttons[i];
      btn.setAttribute("aria-label", label);
      btn.setAttribute("title", label);
      var icon = btn.querySelector(".theme-toggle-icon");
      if (icon) {
        icon.textContent = glyph;
      } else {
        btn.textContent = glyph;
      }
    }
  }

  function applyTheme(theme, persist) {
    var norm = theme === "light" ? "light" : "dark";
    root.setAttribute("data-theme", norm);
    if (persist) {
      try {
        if (window.localStorage) window.localStorage.setItem(KEY, norm);
      } catch (_e) {}
    }
    syncButtons(norm);
  }

  root.setAttribute("data-theme-ready", "1");
  syncButtons(currentTheme());

  document.addEventListener("click", function (ev) {
    var target = ev.target && ev.target.closest ? ev.target.closest("[data-theme-toggle]") : null;
    if (!target) return;
    applyTheme(currentTheme() === "light" ? "dark" : "light", true);
  });

  window.addEventListener("storage", function (ev) {
    if (ev.key === KEY) {
      applyTheme(ev.newValue === "light" ? "light" : "dark", false);
    }
  });
})();
