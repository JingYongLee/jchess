(function () {
  var t = "dark";
  try {
    if (window.localStorage && window.localStorage.getItem("jchess.theme") === "light") {
      t = "light";
    }
  } catch (_e) {}
  document.documentElement.setAttribute("data-theme", t);
})();
