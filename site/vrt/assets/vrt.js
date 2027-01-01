(function () {
  "use strict";

  const SHA_RE = /^[0-9a-f]{64}$/;
  const VALID_MODES = new Set(["two-up", "swipe", "onion", "diff", "blink"]);
  const VALID_SECTIONS = new Set(["diff", "screens", "components", "platforms", "foundations"]);
  const REDUCED_MOTION = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const state = {
    registry: null,
    manifests: new Map(),
    verA: "",
    verB: "",
    section: "diff",
    statusFilter: "changed",
    groupFilter: "",
    search: "",
    rows: [],
    filteredRows: [],
    openIndex: -1,
    mode: "two-up",
    sweep: 50,
    onion: 50,
    zoom: 1,
    blinkShowB: true,
    autoBlinkTimer: null,
    ampCanvas: false,
    lastFocus: null,
  };

  const el = {
    selA: document.getElementById("sel-ver-a"),
    selB: document.getElementById("sel-ver-b"),
    btnSwap: document.getElementById("btn-swap"),
    coverageBar: document.getElementById("coverage-bar"),
    filterBar: document.getElementById("filter-bar"),
    selGroup: document.getElementById("sel-group"),
    inpSearch: document.getElementById("inp-search"),
    statusBanner: document.getElementById("status-banner"),
    foundationsPanel: document.getElementById("foundations-panel"),
    resultsPanel: document.getElementById("results-panel"),
    resultsSummary: document.getElementById("results-summary"),
    resultsList: document.getElementById("results-list"),
    dialog: document.getElementById("diff-dialog"),
    dlgTitle: document.getElementById("dlg-title"),
    dlgMeta: document.getElementById("dlg-meta"),
    dlgStage: document.getElementById("dlg-stage"),
    btnPrev: document.getElementById("btn-prev"),
    btnNext: document.getElementById("btn-next"),
    btnCopyLink: document.getElementById("btn-copy-link"),
    btnClose: document.getElementById("btn-close"),
    selZoom: document.getElementById("sel-zoom"),
    ctlSwipe: document.getElementById("ctl-swipe"),
    rngSwipe: document.getElementById("rng-swipe"),
    valSwipe: document.getElementById("val-swipe"),
    ctlOnion: document.getElementById("ctl-onion"),
    rngOnion: document.getElementById("rng-onion"),
    valOnion: document.getElementById("val-onion"),
    ctlDiff: document.getElementById("ctl-diff"),
    chkAmp: document.getElementById("chk-amp"),
    valDiffStats: document.getElementById("val-diff-stats"),
    ctlBlink: document.getElementById("ctl-blink"),
    btnBlinkFlip: document.getElementById("btn-blink-flip"),
    chkAutoBlink: document.getElementById("chk-auto-blink"),
    valBlinkSide: document.getElementById("val-blink-side"),
  };

  function blobUrl(sha) {
    if (typeof sha !== "string" || !SHA_RE.test(sha)) {
      throw new Error("Invalid blob SHA-256");
    }
    return "./blobs/" + sha + ".png";
  }

  function showBanner(msg) {
    if (!msg) {
      el.statusBanner.hidden = true;
      el.statusBanner.textContent = "";
      return;
    }
    el.statusBanner.textContent = msg;
    el.statusBanner.hidden = false;
  }

  async function fetchJson(relPath) {
    const resp = await fetch(relPath, { credentials: "same-origin" });
    if (!resp.ok) {
      throw new Error("HTTP " + resp.status + " loading " + relPath);
    }
    return resp.json();
  }

  async function loadManifest(verId) {
    if (!verId) return null;
    if (state.manifests.has(verId)) return state.manifests.get(verId);
    const valid = state.registry && state.registry.versions.some(function (v) { return v.id === verId; });
    if (!valid) throw new Error("Unknown version ID: " + verId);
    const mf = await fetchJson("./v/" + encodeURIComponent(verId) + "/manifest.json");
    state.manifests.set(verId, mf);
    return mf;
  }

  function flattenManifest(mf) {
    const map = new Map();
    if (!mf || !mf.categories) return map;
    ["screens", "components", "platforms"].forEach(function (cat) {
      const entries = mf.categories[cat] || {};
      Object.keys(entries).sort().forEach(function (k) {
        const item = entries[k];
        if (!item || typeof item.sha256 !== "string" || !SHA_RE.test(item.sha256)) return;
        const qkey = cat + ":" + k;
        map.set(qkey, {
          key: qkey,
          category: cat,
          id: String(item.id || k),
          label: String(item.label || k),
          group: String(item.group || cat),
          width: Number(item.width || 0),
          height: Number(item.height || 0),
          sha256: item.sha256,
          bytes: Number(item.bytes || 0),
        });
      });
    });
    return map;
  }

  function computeRows(mfA, mfB) {
    const mapA = flattenManifest(mfA);
    const mapB = flattenManifest(mfB);
    const keys = Array.from(new Set(Array.from(mapA.keys()).concat(Array.from(mapB.keys())))).sort();
    const out = [];
    for (let i = 0; i < keys.length; i++) {
      const key = keys[i];
      const a = mapA.get(key) || null;
      const b = mapB.get(key) || null;
      let status = "same";
      if (a && !b) status = "removed";
      else if (!a && b) status = "added";
      else if (a && b && a.sha256 !== b.sha256) status = "changed";
      const ref = b || a;
      out.push({
        key: key,
        category: ref.category,
        id: ref.id,
        label: ref.label,
        group: ref.group,
        status: status,
        a: a,
        b: b,
      });
    }
    return out;
  }

  function updateGroupSelect() {
    const groups = new Set();
    state.rows.forEach(function (r) {
      if (state.section === "diff" || r.category === state.section) {
        groups.add(r.group);
      }
    });
    const prev = state.groupFilter;
    el.selGroup.textContent = "";
    const optAll = document.createElement("option");
    optAll.value = "";
    optAll.textContent = "All groups";
    el.selGroup.appendChild(optAll);
    Array.from(groups).sort().forEach(function (g) {
      const o = document.createElement("option");
      o.value = g;
      o.textContent = g;
      el.selGroup.appendChild(o);
    });
    el.selGroup.value = groups.has(prev) ? prev : "";
    state.groupFilter = el.selGroup.value;
  }

  function renderList() {
    const isFoundations = state.section === "foundations";
    el.foundationsPanel.hidden = !isFoundations;
    el.filterBar.hidden = isFoundations;
    el.resultsPanel.hidden = isFoundations;
    if (isFoundations) return;

    const q = state.search.trim().toLowerCase();
    const filtered = state.rows.filter(function (r) {
      if (state.section !== "diff" && r.category !== state.section) return false;
      if (state.section === "diff") {
        if (state.statusFilter !== "all" && r.status !== state.statusFilter) return false;
      }
      if (state.groupFilter && r.group !== state.groupFilter) return false;
      if (q && r.key.toLowerCase().indexOf(q) === -1 && r.label.toLowerCase().indexOf(q) === -1) return false;
      return true;
    });
    state.filteredRows = filtered;

    const counts = { changed: 0, added: 0, removed: 0, same: 0 };
    state.rows.forEach(function (r) {
      if (state.section === "diff" || r.category === state.section) {
        counts[r.status] = (counts[r.status] || 0) + 1;
      }
    });

    el.resultsSummary.textContent =
      "Showing " + filtered.length + " items (" +
      counts.changed + " changed, " + counts.added + " added, " +
      counts.removed + " removed, " + counts.same + " unchanged bytes).";

    el.resultsList.textContent = "";
    const frag = document.createDocumentFragment();
    filtered.forEach(function (row, idx) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "item-card";
      btn.addEventListener("click", function () { openDialog(idx); });

      const top = document.createElement("div");
      top.className = "item-top";
      const lbl = document.createElement("span");
      lbl.className = "item-label";
      lbl.textContent = row.label;
      const badge = document.createElement("span");
      badge.className = "badge badge-" + row.status;
      badge.textContent = row.status === "same" ? "unchanged" : row.status;
      top.appendChild(lbl);
      top.appendChild(badge);

      const sub = document.createElement("div");
      sub.className = "item-sub";
      const ref = row.b || row.a;
      sub.textContent = row.key + " · " + ref.width + "×" + ref.height;

      btn.appendChild(top);
      btn.appendChild(sub);
      frag.appendChild(btn);
    });
    el.resultsList.appendChild(frag);
  }

  function stopAutoBlink() {
    if (state.autoBlinkTimer !== null) {
      window.clearInterval(state.autoBlinkTimer);
      state.autoBlinkTimer = null;
    }
    el.chkAutoBlink.checked = false;
  }

  function updateHash() {
    if (!el.dialog.open || state.openIndex < 0) return;
    const row = state.filteredRows[state.openIndex];
    if (!row) return;
    const params = new URLSearchParams();
    if (state.verA) params.set("a", state.verA);
    if (state.verB) params.set("b", state.verB);
    params.set("id", row.key);
    params.set("mode", state.mode);
    history.replaceState(null, "", "#diff?" + params.toString());
  }

  function renderAmplifiedCanvas(imgA, imgB, targetCanvas) {
    el.valDiffStats.textContent = "Computing browser Canvas estimate…";
    try {
      const wA = imgA.naturalWidth, hA = imgA.naturalHeight;
      const wB = imgB.naturalWidth, hB = imgB.naturalHeight;
      if (!wA || !hA || !wB || !hB) {
        el.valDiffStats.textContent = "Waiting for image decode…";
        return;
      }
      if (wA !== wB || hA !== hB) {
        el.valDiffStats.textContent = "Dimension mismatch (" + wA + "×" + hA + " vs " + wB + "×" + hB + ")";
        return;
      }
      const cA = document.createElement("canvas");
      const cB = document.createElement("canvas");
      cA.width = cB.width = targetCanvas.width = wA;
      cA.height = cB.height = targetCanvas.height = hA;
      const ctxA = cA.getContext("2d");
      const ctxB = cB.getContext("2d");
      const ctxOut = targetCanvas.getContext("2d");
      ctxA.drawImage(imgA, 0, 0);
      ctxB.drawImage(imgB, 0, 0);
      const dA = ctxA.getImageData(0, 0, wA, hA).data;
      const dB = ctxB.getImageData(0, 0, wA, hA).data;
      const out = ctxOut.createImageData(wA, hA);
      const o = out.data;
      let changed = 0;
      let maxDelta = 0;
      let absSum = 0;
      const pixels = wA * hA;
      for (let i = 0; i < dA.length; i += 4) {
        const dr = Math.abs(dA[i] - dB[i]);
        const dg = Math.abs(dA[i + 1] - dB[i + 1]);
        const db = Math.abs(dA[i + 2] - dB[i + 2]);
        const md = Math.max(dr, dg, db);
        absSum += dr + dg + db;
        if (md > maxDelta) maxDelta = md;
        if (md > 2) {
          changed++;
          const amp = Math.min(255, 6 * md);
          o[i] = Math.min(255, 80 + amp);
          o[i + 1] = 20;
          o[i + 2] = Math.min(255, 60 + amp);
          o[i + 3] = 255;
        } else {
          o[i] = dB[i] >> 2;
          o[i + 1] = dB[i + 1] >> 2;
          o[i + 2] = dB[i + 2] >> 2;
          o[i + 3] = 255;
        }
      }
      ctxOut.putImageData(out, 0, 0);
      const pct = ((100 * changed) / pixels).toFixed(4);
      const mae = (absSum / (pixels * 3)).toFixed(3);
      el.valDiffStats.textContent =
        "Browser estimate: " + changed + " px (" + pct + "%), max_delta=" + maxDelta + ", MAE=" + mae;
    } catch (_err) {
      el.valDiffStats.textContent = "Canvas readback unavailable in this browser context.";
    }
  }

  function renderDialogStage() {
    stopAutoBlink();
    const row = state.filteredRows[state.openIndex];
    if (!row) return;

    el.dlgTitle.textContent = row.label;
    el.dlgMeta.textContent =
      row.key + " · " + row.status +
      (row.a ? " · A=" + row.a.width + "×" + row.a.height + " (" + row.a.sha256.slice(0, 8) + ")" : " · A=absent") +
      (row.b ? " · B=" + row.b.width + "×" + row.b.height + " (" + row.b.sha256.slice(0, 8) + ")" : " · B=absent");

    document.querySelectorAll(".mode-btn").forEach(function (b) {
      b.classList.toggle("is-active", b.dataset.mode === state.mode);
    });
    el.ctlSwipe.hidden = state.mode !== "swipe";
    el.ctlOnion.hidden = state.mode !== "onion";
    el.ctlDiff.hidden = state.mode !== "diff";
    el.ctlBlink.hidden = state.mode !== "blink";
    el.chkAutoBlink.disabled = REDUCED_MOTION;

    el.dlgStage.style.setProperty("--zoom", String(state.zoom));
    el.dlgStage.style.setProperty("--sweep", state.sweep + "%");
    el.dlgStage.style.setProperty("--onion", String(state.onion / 100));
    el.dlgStage.textContent = "";

    const urlA = row.a ? blobUrl(row.a.sha256) : null;
    const urlB = row.b ? blobUrl(row.b.sha256) : null;

    if (state.mode === "two-up" || !urlA || !urlB) {
      const grid = document.createElement("div");
      grid.className = "two-up-grid";
      [
        { title: "Base (A): " + (state.verA || "none"), url: urlA, item: row.a },
        { title: "Head (B): " + (state.verB || "none"), url: urlB, item: row.b },
      ].forEach(function (side) {
        const pane = document.createElement("div");
        pane.className = "pane";
        const hdr = document.createElement("div");
        hdr.className = "pane-hdr";
        hdr.textContent = side.title + (side.item ? " · " + side.item.width + "×" + side.item.height : " · Not present");
        pane.appendChild(hdr);
        if (side.url) {
          const img = document.createElement("img");
          img.src = side.url;
          img.alt = side.title + " " + row.label;
          pane.appendChild(img);
        }
        grid.appendChild(pane);
      });
      el.dlgStage.appendChild(grid);
      updateHash();
      return;
    }

    const wrap = document.createElement("div");
    wrap.className = "overlay-stage";
    const imgA = document.createElement("img");
    imgA.src = urlA;
    imgA.alt = "Base A " + row.label;
    const imgB = document.createElement("img");
    imgB.src = urlB;
    imgB.alt = "Head B " + row.label;
    imgB.className = "overlay-top";

    if (state.mode === "swipe") {
      imgB.classList.add("overlay-swipe");
      const handle = document.createElement("div");
      handle.className = "swipe-handle";
      handle.setAttribute("role", "slider");
      handle.setAttribute("tabindex", "0");
      handle.setAttribute("aria-label", "Swipe comparison divider");
      handle.setAttribute("aria-valuemin", "0");
      handle.setAttribute("aria-valuemax", "100");
      handle.setAttribute("aria-valuenow", String(state.sweep));

      const setSweep = function (pct) {
        const clamped = Math.max(0, Math.min(100, Math.round(pct)));
        state.sweep = clamped;
        el.rngSwipe.value = String(clamped);
        el.valSwipe.textContent = clamped + "%";
        el.dlgStage.style.setProperty("--sweep", clamped + "%");
        handle.setAttribute("aria-valuenow", String(clamped));
      };
      const onMove = function (ev) {
        const rect = wrap.getBoundingClientRect();
        if (rect.width <= 0) return;
        setSweep(((ev.clientX - rect.left) / rect.width) * 100);
      };
      wrap.addEventListener("pointerdown", function (ev) {
        wrap.setPointerCapture(ev.pointerId);
        onMove(ev);
      });
      wrap.addEventListener("pointermove", function (ev) {
        if (ev.buttons > 0) onMove(ev);
      });
      handle.addEventListener("keydown", function (ev) {
        const step = ev.shiftKey ? 10 : 2;
        if (ev.key === "ArrowLeft") { ev.preventDefault(); setSweep(state.sweep - step); }
        else if (ev.key === "ArrowRight") { ev.preventDefault(); setSweep(state.sweep + step); }
        else if (ev.key === "Home") { ev.preventDefault(); setSweep(0); }
        else if (ev.key === "End") { ev.preventDefault(); setSweep(100); }
      });
      wrap.appendChild(imgA);
      wrap.appendChild(imgB);
      wrap.appendChild(handle);
    } else if (state.mode === "onion") {
      imgB.classList.add("overlay-onion");
      wrap.appendChild(imgA);
      wrap.appendChild(imgB);
    } else if (state.mode === "diff") {
      if (state.ampCanvas) {
        const canvas = document.createElement("canvas");
        wrap.appendChild(canvas);
        let loaded = 0;
        const onLoad = function () {
          loaded++;
          if (loaded === 2) renderAmplifiedCanvas(imgA, imgB, canvas);
        };
        imgA.addEventListener("load", onLoad);
        imgB.addEventListener("load", onLoad);
        if (imgA.complete) onLoad();
        if (imgB.complete) onLoad();
      } else {
        el.valDiffStats.textContent = "CSS mix-blend-mode: difference (visual aid)";
        imgB.classList.add("overlay-diff");
        wrap.appendChild(imgA);
        wrap.appendChild(imgB);
      }
    } else if (state.mode === "blink") {
      imgB.classList.toggle("blink-hidden", !state.blinkShowB);
      el.valBlinkSide.textContent = state.blinkShowB ? "Showing: B (Head)" : "Showing: A (Base)";
      wrap.appendChild(imgA);
      wrap.appendChild(imgB);
    }

    el.dlgStage.appendChild(wrap);
    updateHash();
  }

  function openDialog(idx) {
    if (idx < 0 || idx >= state.filteredRows.length) return;
    state.openIndex = idx;
    state.lastFocus = document.activeElement;
    if (!el.dialog.open) el.dialog.showModal();
    renderDialogStage();
  }

  function closeDialog() {
    stopAutoBlink();
    if (el.dialog.open) el.dialog.close();
    state.openIndex = -1;
    if (state.lastFocus && typeof state.lastFocus.focus === "function") {
      state.lastFocus.focus();
    }
  }

  async function refreshComparison() {
    showBanner("");
    try {
      const pair = await Promise.all([loadManifest(state.verA), loadManifest(state.verB)]);
      const mfA = pair[0];
      const mfB = pair[1];
      state.rows = computeRows(mfA, mfB);
      const covB = mfB && mfB.coverage ? mfB.coverage : { screens: 0, components: 0, platforms: {} };
      const platTotal = Object.values(covB.platforms || {}).reduce(function (acc, n) { return acc + Number(n || 0); }, 0);
      el.coverageBar.textContent =
        "Head " + state.verB + ": " + covB.screens + " screens · " + covB.components +
        " components · " + platTotal + " platform goldens";
      updateGroupSelect();
      renderList();
    } catch (err) {
      showBanner("Unable to load comparison: " + String(err.message || err));
    }
  }

  function applyHashRoute() {
    const raw = window.location.hash || "";
    const clean = raw.replace(/^#/, "");
    const qIdx = clean.indexOf("?");
    const sec = (qIdx >= 0 ? clean.slice(0, qIdx) : clean).toLowerCase();
    if (VALID_SECTIONS.has(sec)) {
      state.section = sec;
      document.querySelectorAll(".tab").forEach(function (t) {
        t.classList.toggle("is-active", t.dataset.section === state.section);
      });
    }
    if (qIdx >= 0 && sec === "diff") {
      const params = new URLSearchParams(clean.slice(qIdx + 1));
      const a = params.get("a") || "";
      const b = params.get("b") || "";
      const id = params.get("id") || "";
      const mode = params.get("mode") || "";
      if (VALID_MODES.has(mode)) state.mode = mode;
      if (a && state.registry.versions.some(function (v) { return v.id === a; })) {
        state.verA = a;
        el.selA.value = a;
      }
      if (b && state.registry.versions.some(function (v) { return v.id === b; })) {
        state.verB = b;
        el.selB.value = b;
      }
      if (id) {
        state.statusFilter = "all";
        document.querySelectorAll(".pill").forEach(function (p) {
          p.classList.toggle("is-active", p.dataset.status === "all");
        });
        return id;
      }
    }
    return "";
  }

  function wireEvents() {
    document.querySelectorAll(".tab").forEach(function (t) {
      t.addEventListener("click", function () {
        state.section = t.dataset.section;
        document.querySelectorAll(".tab").forEach(function (x) {
          x.classList.toggle("is-active", x === t);
        });
        updateGroupSelect();
        renderList();
      });
    });

    document.querySelectorAll(".pill").forEach(function (p) {
      p.addEventListener("click", function () {
        state.statusFilter = p.dataset.status;
        document.querySelectorAll(".pill").forEach(function (x) {
          x.classList.toggle("is-active", x === p);
        });
        renderList();
      });
    });

    el.selA.addEventListener("change", function () { state.verA = el.selA.value; refreshComparison(); });
    el.selB.addEventListener("change", function () { state.verB = el.selB.value; refreshComparison(); });
    el.btnSwap.addEventListener("click", function () {
      const tmp = state.verA;
      state.verA = state.verB;
      state.verB = tmp;
      el.selA.value = state.verA;
      el.selB.value = state.verB;
      refreshComparison();
    });
    el.selGroup.addEventListener("change", function () { state.groupFilter = el.selGroup.value; renderList(); });
    el.inpSearch.addEventListener("input", function () { state.search = el.inpSearch.value; renderList(); });

    el.btnClose.addEventListener("click", closeDialog);
    el.btnPrev.addEventListener("click", function () {
      if (state.openIndex > 0) openDialog(state.openIndex - 1);
    });
    el.btnNext.addEventListener("click", function () {
      if (state.openIndex + 1 < state.filteredRows.length) openDialog(state.openIndex + 1);
    });
    el.btnCopyLink.addEventListener("click", function () {
      updateHash();
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(window.location.href).catch(function () {});
      }
    });

    document.querySelectorAll(".mode-btn").forEach(function (b) {
      b.addEventListener("click", function () {
        state.mode = b.dataset.mode;
        renderDialogStage();
      });
    });

    el.selZoom.addEventListener("change", function () {
      state.zoom = Number(el.selZoom.value || 1);
      el.dlgStage.style.setProperty("--zoom", String(state.zoom));
    });
    el.rngSwipe.addEventListener("input", function () {
      state.sweep = Number(el.rngSwipe.value);
      el.valSwipe.textContent = state.sweep + "%";
      el.dlgStage.style.setProperty("--sweep", state.sweep + "%");
    });
    el.rngOnion.addEventListener("input", function () {
      state.onion = Number(el.rngOnion.value);
      el.valOnion.textContent = state.onion + "%";
      el.dlgStage.style.setProperty("--onion", String(state.onion / 100));
    });
    el.chkAmp.addEventListener("change", function () {
      state.ampCanvas = el.chkAmp.checked;
      renderDialogStage();
    });
    el.btnBlinkFlip.addEventListener("click", function () {
      state.blinkShowB = !state.blinkShowB;
      renderDialogStage();
    });
    el.chkAutoBlink.addEventListener("change", function () {
      if (REDUCED_MOTION) { el.chkAutoBlink.checked = false; return; }
      if (el.chkAutoBlink.checked) {
        state.autoBlinkTimer = window.setInterval(function () {
          state.blinkShowB = !state.blinkShowB;
          const topImg = el.dlgStage.querySelector(".overlay-top");
          if (topImg) topImg.classList.toggle("blink-hidden", !state.blinkShowB);
          el.valBlinkSide.textContent = state.blinkShowB ? "Showing: B (Head)" : "Showing: A (Base)";
        }, 700);
      } else {
        stopAutoBlink();
      }
    });

    document.addEventListener("keydown", function (ev) {
      const tag = ev.target && ev.target.tagName ? ev.target.tagName.toUpperCase() : "";
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (!el.dialog.open) return;
      if (ev.key === "j") { ev.preventDefault(); if (state.openIndex + 1 < state.filteredRows.length) openDialog(state.openIndex + 1); }
      else if (ev.key === "k") { ev.preventDefault(); if (state.openIndex > 0) openDialog(state.openIndex - 1); }
      else if (ev.key === "1") { state.mode = "two-up"; renderDialogStage(); }
      else if (ev.key === "2") { state.mode = "swipe"; renderDialogStage(); }
      else if (ev.key === "3") { state.mode = "onion"; renderDialogStage(); }
      else if (ev.key === "4") { state.mode = "diff"; renderDialogStage(); }
      else if (ev.key === "5") { state.mode = "blink"; renderDialogStage(); }
      else if ((ev.key === " " || ev.key === "b" || ev.key === "B") && state.mode === "blink") {
        ev.preventDefault();
        state.blinkShowB = !state.blinkShowB;
        renderDialogStage();
      }
    });
  }

  async function init() {
    wireEvents();
    try {
      const reg = await fetchJson("./versions.json");
      if (!reg || reg.schema_version !== 1 || !Array.isArray(reg.versions)) {
        throw new Error("Invalid versions.json schema");
      }
      state.registry = reg;
      el.selA.textContent = "";
      el.selB.textContent = "";
      reg.versions.forEach(function (v) {
        const label = v.id + " (" + String(v.captured_at || "").slice(0, 10) + ")";
        [el.selA, el.selB].forEach(function (sel) {
          const o = document.createElement("option");
          o.value = v.id;
          o.textContent = label;
          sel.appendChild(o);
        });
      });

      if (reg.versions.length === 0) {
        showBanner("No VRT snapshots published yet.");
        return;
      }
      state.verB = reg.latest.main || reg.versions[0].id;
      state.verA = reg.versions.length > 1 ? reg.versions[1].id : state.verB;
      el.selA.value = state.verA;
      el.selB.value = state.verB;

      const deepId = applyHashRoute();
      await refreshComparison();
      if (deepId) {
        const idx = state.filteredRows.findIndex(function (r) { return r.key === deepId; });
        if (idx >= 0) openDialog(idx);
        else showBanner("Requested comparison item not found in selected versions: " + deepId);
      }
    } catch (err) {
      showBanner("Failed to initialize VRT portal: " + String(err.message || err));
    }
  }

  init();
})();
