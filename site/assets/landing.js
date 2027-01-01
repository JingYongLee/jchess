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
})();
