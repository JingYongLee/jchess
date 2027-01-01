(function () {
  "use strict";

  const SHA_RE = /^[0-9a-f]{64}$/;
  const VALID_MODES = new Set(["two-up", "swipe", "onion", "diff", "blink"]);
  const VALID_SECTIONS = new Set(["diff", "screens", "components", "platforms", "foundations"]);
  const motionMq = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
  let reducedMotion = Boolean(motionMq && motionMq.matches);

  const state = {
    registry: null,
    manifestPromises: new Map(),
    compareGen: 0,
    canvasJobGen: 0,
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
    openerFocus: null,
    thumbObserver: null,
  };

  const el = {
    selA: document.getElementById("sel-ver-a"),
    selB: document.getElementById("sel-ver-b"),
    btnSwap: document.getElementById("btn-swap"),
    coverageBar: document.getElementById("coverage-bar"),
    filterBar: document.getElementById("filter-bar"),
    diffPills: document.getElementById("diff-pills"),
    selGroup: document.getElementById("sel-group"),
    inpSearch: document.getElementById("inp-search"),
    btnClearFilters: document.getElementById("btn-clear-filters"),
    statusBanner: document.getElementById("status-banner"),
    statusBannerText: document.getElementById("status-banner-text"),
    btnRetryLoad: document.getElementById("btn-retry-load"),
    foundationsPanel: document.getElementById("foundations-panel"),
    resultsPanel: document.getElementById("results-panel"),
    resultsSummary: document.getElementById("results-summary"),
    resultsList: document.getElementById("results-list"),
    dialog: document.getElementById("diff-dialog"),
    dlgTitle: document.getElementById("dlg-title"),
    dlgMeta: document.getElementById("dlg-meta"),
    dlgControls: document.getElementById("dlg-controls"),
    dlgCopyFallback: document.getElementById("dlg-copy-fallback"),
    inpCopyUrl: document.getElementById("inp-copy-url"),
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

  function showBanner(msg, showRetry) {
    if (!msg) {
      el.statusBanner.hidden = true;
      el.statusBannerText.textContent = "";
      el.btnRetryLoad.hidden = true;
      return;
    }
    el.statusBannerText.textContent = msg;
    el.btnRetryLoad.hidden = !showRetry;
    el.statusBanner.hidden = false;
  }

  function disconnectThumbObserver() {
    if (state.thumbObserver) {
      state.thumbObserver.disconnect();
      state.thumbObserver = null;
    }
  }

  async function fetchJson(relPath) {
    const resp = await fetch(relPath, { credentials: "same-origin" });
    if (!resp.ok) {
      throw new Error("HTTP " + resp.status + " loading " + relPath);
    }
    return resp.json();
  }

  function loadManifest(verId) {
    if (!verId) return Promise.resolve(null);
    const known = state.registry && state.registry.versions.some(function (v) { return v.id === verId; });
    if (!known) return Promise.reject(new Error("Unknown or pruned version: " + verId));
    if (state.manifestPromises.has(verId)) return state.manifestPromises.get(verId);
    const p = fetchJson("./v/" + encodeURIComponent(verId) + "/manifest.json").then(function (mf) {
      if (!mf || mf.schema_version !== 1 || !mf.version || mf.version.id !== verId) {
        throw new Error("Manifest identity mismatch for " + verId);
      }
      return mf;
    }).catch(function (err) {
      state.manifestPromises.delete(verId);
      throw err;
    });
    state.manifestPromises.set(verId, p);
    return p;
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

  function setSectionUi(sec) {
    state.section = VALID_SECTIONS.has(sec) ? sec : "diff";
    document.querySelectorAll(".tab").forEach(function (t) {
      const active = t.dataset.section === state.section;
      t.classList.toggle("is-active", active);
      if (active) t.setAttribute("aria-current", "page");
      else t.removeAttribute("aria-current");
    });
    const isFoundations = state.section === "foundations";
    el.foundationsPanel.hidden = !isFoundations;
    el.filterBar.hidden = isFoundations;
    el.resultsPanel.hidden = isFoundations;
    el.diffPills.hidden = state.section !== "diff";
  }

  function setStatusFilterUi(status) {
    state.statusFilter = status;
    document.querySelectorAll(".pill").forEach(function (p) {
      const active = p.dataset.status === status;
      p.classList.toggle("is-active", active);
      p.setAttribute("aria-pressed", active ? "true" : "false");
    });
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
    disconnectThumbObserver();
    if (state.section === "foundations") return;

    const q = state.search.trim().toLowerCase();
    const isGallery = state.section === "screens" || state.section === "components" || state.section === "platforms";
    el.btnClearFilters.hidden = !(state.groupFilter || q || (state.section === "diff" && state.statusFilter !== "all"));

    const filtered = state.rows.filter(function (r) {
      if (state.section !== "diff" && r.category !== state.section) return false;
      if (state.section === "diff" && state.statusFilter !== "all" && r.status !== state.statusFilter) return false;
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
    const lazyImgs = [];

    filtered.forEach(function (row, idx) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "item-card";
      btn.addEventListener("click", function () { openDialog(idx, true); });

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

      // Slice 8: Bounded lazy previews ONLY on gallery tabs (strictly 0 PNG requests on #diff!)
      if (isGallery && ref) {
        const tw = document.createElement("div");
        tw.className = "thumb-wrap";
        const img = document.createElement("img");
        img.className = "thumb-img";
        img.alt = "";
        img.decoding = "async";
        if (ref.width > 0 && ref.height > 0) {
          img.width = ref.width;
          img.height = ref.height;
        }
        img.dataset.blobSrc = blobUrl(ref.sha256);
        tw.appendChild(img);
        btn.appendChild(tw);
        lazyImgs.push(img);
      }

      frag.appendChild(btn);
    });
    el.resultsList.appendChild(frag);

    if (isGallery && lazyImgs.length > 0 && typeof IntersectionObserver === "function") {
      state.thumbObserver = new IntersectionObserver(function (entries, obs) {
        entries.forEach(function (entry) {
          if (!entry.isIntersecting) return;
          const img = entry.target;
          const src = img.dataset.blobSrc;
          if (src) {
            img.src = src;
            delete img.dataset.blobSrc;
          }
          obs.unobserve(img);
        });
      }, { rootMargin: "120px 0px" });
      lazyImgs.forEach(function (img) { state.thumbObserver.observe(img); });
    }
  }

  function stopAutoBlink() {
    if (state.autoBlinkTimer !== null) {
      window.clearInterval(state.autoBlinkTimer);
      state.autoBlinkTimer = null;
    }
    el.chkAutoBlink.checked = false;
  }

  function updateBlinkDom() {
    const topImg = el.dlgStage.querySelector(".overlay-top");
    if (topImg) topImg.classList.toggle("blink-hidden", !state.blinkShowB);
    el.valBlinkSide.textContent = state.blinkShowB ? "Showing: B (Head)" : "Showing: A (Base)";
  }

  function setSweepPct(pct) {
    const clamped = Math.max(0, Math.min(100, Math.round(pct)));
    state.sweep = clamped;
    el.rngSwipe.value = String(clamped);
    el.valSwipe.textContent = clamped + "%";
    el.dlgStage.style.setProperty("--sweep", clamped + "%");
  }

  function updateDialogHash(pushHistory) {
    if (!el.dialog.open || state.openIndex < 0) return;
    const row = state.filteredRows[state.openIndex];
    if (!row) return;
    const params = new URLSearchParams();
    if (state.verA) params.set("a", state.verA);
    if (state.verB) params.set("b", state.verB);
    params.set("id", row.key);
    params.set("mode", state.mode);
    const nextHash = "#diff?" + params.toString();
    if (pushHistory) history.pushState({ vrtDialog: true }, "", nextHash);
    else history.replaceState({ vrtDialog: true }, "", nextHash);
  }

  function loadImageChecked(url, alt, width, height) {
    return new Promise(function (resolve, reject) {
      const img = document.createElement("img");
      img.alt = alt;
      img.decoding = "async";
      if (width > 0 && height > 0) {
        img.width = width;
        img.height = height;
      }
      img.addEventListener("load", function () { resolve(img); }, { once: true });
      img.addEventListener("error", function () { reject(new Error("Failed to decode " + url)); }, { once: true });
      img.src = url;
    });
  }

  // Slice 5: Non-blocking row-band chunked Canvas RGB diff (yields <= 24 ms per frame, cancellable via canvasJobGen)
  function runChunkedCanvasDiff(imgA, imgB, targetCanvas, jobGen) {
    el.valDiffStats.textContent = "Computing browser Canvas RGB estimate…";
    try {
      const w = imgA.naturalWidth;
      const h = imgA.naturalHeight;
      if (!w || !h || w !== imgB.naturalWidth || h !== imgB.naturalHeight) {
        el.valDiffStats.textContent = "Dimension mismatch (" + w + "×" + h + " vs " + imgB.naturalWidth + "×" + imgB.naturalHeight + ")";
        return;
      }
      const cA = document.createElement("canvas");
      const cB = document.createElement("canvas");
      cA.width = cB.width = targetCanvas.width = w;
      cA.height = cB.height = targetCanvas.height = h;
      const ctxA = cA.getContext("2d", { willReadFrequently: true });
      const ctxB = cB.getContext("2d", { willReadFrequently: true });
      const ctxOut = targetCanvas.getContext("2d");
      ctxA.drawImage(imgA, 0, 0);
      ctxB.drawImage(imgB, 0, 0);

      const BAND_ROWS = 64;
      let y = 0;
      let changed = 0;
      let maxDelta = 0;
      let absSum = 0;
      const pixels = w * h;

      function step() {
        if (jobGen !== state.canvasJobGen || !el.dialog.open) return;
        const t0 = performance.now();
        while (y < h) {
          const bandH = Math.min(BAND_ROWS, h - y);
          const dA = ctxA.getImageData(0, y, w, bandH).data;
          const dB = ctxB.getImageData(0, y, w, bandH).data;
          const out = ctxOut.createImageData(w, bandH);
          const o = out.data;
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
          ctxOut.putImageData(out, 0, y);
          y += bandH;
          if (performance.now() - t0 >= 24) break;
        }
        if (y < h) {
          window.requestAnimationFrame(step);
        } else {
          const pct = ((100 * changed) / pixels).toFixed(4);
          const mae = (absSum / (pixels * 3)).toFixed(3);
          el.valDiffStats.textContent =
            "Browser RGB estimate: " + changed + " px (" + pct + "%), max_delta=" + maxDelta + ", MAE=" + mae;
        }
      }
      window.requestAnimationFrame(step);
    } catch (_err) {
      el.valDiffStats.textContent = "Canvas readback unavailable in this browser context.";
    }
  }

  function renderTwoUpPanes(row, noticeMsg) {
    if (noticeMsg) {
      const note = document.createElement("div");
      note.className = "stage-notice";
      note.textContent = noticeMsg;
      el.dlgStage.appendChild(note);
    }
    const grid = document.createElement("div");
    grid.className = "two-up-grid";
    [
      { title: "Base (A): " + (state.verA || "none"), item: row.a },
      { title: "Head (B): " + (state.verB || "none"), item: row.b },
    ].forEach(function (side) {
      const pane = document.createElement("div");
      pane.className = "pane";
      const hdr = document.createElement("div");
      hdr.className = "pane-hdr";
      hdr.textContent = side.title + (side.item ? " · " + side.item.width + "×" + side.item.height : " · Not present");
      pane.appendChild(hdr);
      if (side.item) {
        const img = document.createElement("img");
        img.src = blobUrl(side.item.sha256);
        img.alt = side.title + " " + row.label;
        img.decoding = "async";
        if (side.item.width > 0 && side.item.height > 0) {
          img.width = side.item.width;
          img.height = side.item.height;
        }
        img.addEventListener("error", function () {
          const errDiv = document.createElement("div");
          errDiv.className = "stage-notice";
          errDiv.textContent = "Failed to load PNG blob (" + side.item.sha256.slice(0, 12) + ")";
          pane.appendChild(errDiv);
        }, { once: true });
        pane.appendChild(img);
      }
      grid.appendChild(pane);
    });
    el.dlgStage.appendChild(grid);
  }

  function renderDialogStage(pushHistory) {
    state.canvasJobGen++;
    const jobGen = state.canvasJobGen;
    if (state.mode !== "blink") stopAutoBlink();
    const row = state.filteredRows[state.openIndex];
    if (!row) return;

    el.dlgCopyFallback.hidden = true;
    el.btnPrev.disabled = state.openIndex <= 0;
    el.btnNext.disabled = state.openIndex + 1 >= state.filteredRows.length;

    el.dlgTitle.textContent = row.label;
    el.dlgMeta.textContent =
      row.key + " · " + row.status +
      (row.a ? " · A=" + row.a.width + "×" + row.a.height + " (" + row.a.sha256.slice(0, 8) + ")" : " · A=absent") +
      (row.b ? " · B=" + row.b.width + "×" + row.b.height + " (" + row.b.sha256.slice(0, 8) + ")" : " · B=absent");

    const canOverlay = Boolean(row.a && row.b && row.a.width === row.b.width && row.a.height === row.b.height);
    const effMode = canOverlay ? state.mode : "two-up";

    document.querySelectorAll(".mode-btn").forEach(function (b) {
      const active = b.dataset.mode === effMode;
      b.classList.toggle("is-active", active);
      b.setAttribute("aria-pressed", active ? "true" : "false");
    });

    el.dlgControls.hidden = effMode === "two-up";
    el.ctlSwipe.hidden = effMode !== "swipe";
    el.ctlOnion.hidden = effMode !== "onion";
    el.ctlDiff.hidden = effMode !== "diff";
    el.ctlBlink.hidden = effMode !== "blink";
    el.chkAutoBlink.disabled = reducedMotion;

    el.dlgStage.style.setProperty("--zoom", String(state.zoom));
    el.dlgStage.style.setProperty("--sweep", state.sweep + "%");
    el.dlgStage.style.setProperty("--onion", String(state.onion / 100));
    el.dlgStage.textContent = "";

    if (effMode === "two-up") {
      let notice = "";
      if (state.mode !== "two-up") {
        notice = !row.a || !row.b
          ? "Showing 2-up because only one version contains this item."
          : "Showing 2-up because dimensions differ (" + row.a.width + "×" + row.a.height + " vs " + row.b.width + "×" + row.b.height + ").";
      }
      renderTwoUpPanes(row, notice);
      updateDialogHash(pushHistory);
      return;
    }

    const scrollWrap = document.createElement("div");
    scrollWrap.className = "overlay-scroll";
    const wrap = document.createElement("div");
    wrap.className = "overlay-stage";
    scrollWrap.appendChild(wrap);
    el.dlgStage.appendChild(scrollWrap);

    const urlA = blobUrl(row.a.sha256);
    const urlB = blobUrl(row.b.sha256);

    Promise.all([
      loadImageChecked(urlA, "Base A " + row.label, row.a.width, row.a.height),
      loadImageChecked(urlB, "Head B " + row.label, row.b.width, row.b.height),
    ]).then(function (imgs) {
      if (jobGen !== state.canvasJobGen || !el.dialog.open) return;
      const imgA = imgs[0];
      const imgB = imgs[1];
      if (imgA.naturalWidth !== imgB.naturalWidth || imgA.naturalHeight !== imgB.naturalHeight) {
        el.dlgStage.textContent = "";
        renderTwoUpPanes(row, "Decoded image dimensions differ; showing 2-up panes.");
        return;
      }
      imgB.className = "overlay-top";
      if (effMode === "swipe") {
        imgB.classList.add("overlay-swipe");
        const handle = document.createElement("div");
        handle.className = "swipe-handle";
        handle.setAttribute("aria-hidden", "true");
        const onPointer = function (ev) {
          const rect = wrap.getBoundingClientRect();
          if (rect.width <= 0) return;
          setSweepPct(((ev.clientX - rect.left) / rect.width) * 100);
        };
        handle.addEventListener("pointerdown", function (ev) {
          handle.setPointerCapture(ev.pointerId);
          onPointer(ev);
        });
        handle.addEventListener("pointermove", function (ev) {
          if (ev.buttons > 0) onPointer(ev);
        });
        wrap.appendChild(imgA);
        wrap.appendChild(imgB);
        wrap.appendChild(handle);
      } else if (effMode === "onion") {
        imgB.classList.add("overlay-onion");
        wrap.appendChild(imgA);
        wrap.appendChild(imgB);
      } else if (effMode === "diff") {
        if (state.ampCanvas) {
          const canvas = document.createElement("canvas");
          wrap.appendChild(canvas);
          runChunkedCanvasDiff(imgA, imgB, canvas, jobGen);
        } else {
          el.valDiffStats.textContent = "CSS mix-blend-mode: difference (visual aid)";
          imgB.classList.add("overlay-diff");
          wrap.appendChild(imgA);
          wrap.appendChild(imgB);
        }
      } else if (effMode === "blink") {
        imgB.classList.toggle("blink-hidden", !state.blinkShowB);
        el.valBlinkSide.textContent = state.blinkShowB ? "Showing: B (Head)" : "Showing: A (Base)";
        wrap.appendChild(imgA);
        wrap.appendChild(imgB);
      }
    }).catch(function (err) {
      if (jobGen !== state.canvasJobGen || !el.dialog.open) return;
      el.dlgStage.textContent = "";
      renderTwoUpPanes(row, "Unable to load overlay media: " + String(err.message || err));
    });

    updateDialogHash(pushHistory);
  }

  function cleanupDialogState() {
    state.canvasJobGen++;
    stopAutoBlink();
    state.openIndex = -1;
    el.dlgStage.textContent = "";
    el.dlgCopyFallback.hidden = true;
    const cleanHash = "#" + state.section;
    if (window.location.hash !== cleanHash) {
      history.replaceState(null, "", cleanHash);
    }
    const opener = state.openerFocus;
    state.openerFocus = null;
    if (opener && typeof opener.focus === "function" && document.contains(opener)) {
      opener.focus();
    }
  }

  function openDialog(idx, pushHistory) {
    if (idx < 0 || idx >= state.filteredRows.length) return;
    if (!el.dialog.open) {
      state.openerFocus = document.activeElement;
      el.dialog.showModal();
      el.btnClose.focus();
    }
    state.openIndex = idx;
    renderDialogStage(pushHistory);
  }

  function closeDialog() {
    if (el.dialog.open) {
      el.dialog.close();
    } else {
      cleanupDialogState();
    }
  }

  async function refreshComparison(deepOpenId) {
    const gen = ++state.compareGen;
    const reqA = state.verA;
    const reqB = state.verB;
    showBanner("", false);
    el.coverageBar.textContent = "Loading manifests…";
    try {
      const pA = loadManifest(reqA);
      const pB = reqB === reqA ? pA : loadManifest(reqB);
      const pair = await Promise.all([pA, pB]);
      if (gen !== state.compareGen) return;
      const mfA = pair[0];
      const mfB = pair[1];
      state.rows = computeRows(mfA, mfB);
      const covB = mfB && mfB.coverage ? mfB.coverage : { screens: 0, components: 0, platforms: {} };
      const platTotal = Object.values(covB.platforms || {}).reduce(function (acc, n) { return acc + Number(n || 0); }, 0);
      el.coverageBar.textContent =
        "Head " + reqB + ": " + covB.screens + " screens · " + covB.components +
        " components · " + platTotal + " platform goldens";
      updateGroupSelect();
      renderList();
      if (deepOpenId) {
        const idx = state.filteredRows.findIndex(function (r) { return r.key === deepOpenId; });
        if (idx >= 0) openDialog(idx, false);
        else showBanner("Requested comparison item not found in selected versions: " + deepOpenId, false);
      }
    } catch (err) {
      if (gen !== state.compareGen) return;
      state.rows = [];
      state.filteredRows = [];
      el.resultsList.textContent = "";
      el.resultsSummary.textContent = "";
      el.coverageBar.textContent = "Comparison unavailable.";
      showBanner("Unable to load comparison: " + String(err.message || err), true);
    }
  }

  function parseHashRoute() {
    const raw = window.location.hash || "";
    const clean = raw.replace(/^#/, "");
    const qIdx = clean.indexOf("?");
    const sec = (qIdx >= 0 ? clean.slice(0, qIdx) : clean).toLowerCase();
    const params = qIdx >= 0 ? new URLSearchParams(clean.slice(qIdx + 1)) : new URLSearchParams();
    return {
      section: VALID_SECTIONS.has(sec) ? sec : "diff",
      a: params.get("a") || "",
      b: params.get("b") || "",
      id: params.get("id") || "",
      mode: params.get("mode") || "",
    };
  }

  function pickDefaultPair(reg) {
    const headB = reg.latest.main || (reg.versions[0] ? reg.versions[0].id : "");
    let baseA = "";
    for (let i = 0; i < reg.versions.length; i++) {
      const v = reg.versions[i];
      if (v.kind === "main" && v.id !== headB) {
        baseA = v.id;
        break;
      }
    }
    if (!baseA) {
      for (let i = 0; i < reg.versions.length; i++) {
        if (reg.versions[i].id !== headB) {
          baseA = reg.versions[i].id;
          break;
        }
      }
    }
    return { a: baseA || headB, b: headB };
  }

  function wireEvents() {
    el.dialog.addEventListener("close", cleanupDialogState);

    if (motionMq && typeof motionMq.addEventListener === "function") {
      motionMq.addEventListener("change", function (ev) {
        reducedMotion = ev.matches;
        if (reducedMotion) stopAutoBlink();
        el.chkAutoBlink.disabled = reducedMotion;
      });
    }

    document.addEventListener("visibilitychange", function () {
      if (document.hidden) stopAutoBlink();
    });

    document.querySelectorAll(".tab").forEach(function (t) {
      t.addEventListener("click", function (ev) {
        ev.preventDefault();
        const sec = t.dataset.section;
        if (el.dialog.open) closeDialog();
        setSectionUi(sec);
        history.pushState(null, "", "#" + sec);
        updateGroupSelect();
        renderList();
      });
    });

    window.addEventListener("popstate", function () {
      const route = parseHashRoute();
      if (!route.id && el.dialog.open) closeDialog();
      setSectionUi(route.section);
      updateGroupSelect();
      renderList();
    });

    document.querySelectorAll(".pill").forEach(function (p) {
      p.addEventListener("click", function () {
        setStatusFilterUi(p.dataset.status);
        renderList();
      });
    });

    el.selA.addEventListener("change", function () { state.verA = el.selA.value; refreshComparison(""); });
    el.selB.addEventListener("change", function () { state.verB = el.selB.value; refreshComparison(""); });
    el.btnSwap.addEventListener("click", function () {
      const tmp = state.verA;
      state.verA = state.verB;
      state.verB = tmp;
      el.selA.value = state.verA;
      el.selB.value = state.verB;
      refreshComparison("");
    });
    el.selGroup.addEventListener("change", function () { state.groupFilter = el.selGroup.value; renderList(); });
    el.inpSearch.addEventListener("input", function () { state.search = el.inpSearch.value; renderList(); });
    el.btnClearFilters.addEventListener("click", function () {
      state.groupFilter = "";
      state.search = "";
      el.selGroup.value = "";
      el.inpSearch.value = "";
      if (state.section === "diff") setStatusFilterUi("all");
      renderList();
    });
    el.btnRetryLoad.addEventListener("click", function () { refreshComparison(""); });

    el.btnClose.addEventListener("click", closeDialog);
    el.btnPrev.addEventListener("click", function () {
      if (state.openIndex > 0) openDialog(state.openIndex - 1, false);
    });
    el.btnNext.addEventListener("click", function () {
      if (state.openIndex + 1 < state.filteredRows.length) openDialog(state.openIndex + 1, false);
    });
    el.btnCopyLink.addEventListener("click", function () {
      updateDialogHash(false);
      const url = window.location.href;
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(url).catch(function () {
          el.inpCopyUrl.value = url;
          el.dlgCopyFallback.hidden = false;
          el.inpCopyUrl.select();
        });
      } else {
        el.inpCopyUrl.value = url;
        el.dlgCopyFallback.hidden = false;
        el.inpCopyUrl.select();
      }
    });

    document.querySelectorAll(".mode-btn").forEach(function (b) {
      b.addEventListener("click", function () {
        state.mode = b.dataset.mode;
        renderDialogStage(false);
      });
    });

    el.selZoom.addEventListener("change", function () {
      state.zoom = Number(el.selZoom.value || 1);
      el.dlgStage.style.setProperty("--zoom", String(state.zoom));
    });
    el.rngSwipe.addEventListener("input", function () {
      setSweepPct(Number(el.rngSwipe.value));
    });
    el.rngOnion.addEventListener("input", function () {
      state.onion = Number(el.rngOnion.value);
      el.valOnion.textContent = state.onion + "%";
      el.dlgStage.style.setProperty("--onion", String(state.onion / 100));
    });
    el.chkAmp.addEventListener("change", function () {
      state.ampCanvas = el.chkAmp.checked;
      renderDialogStage(false);
    });
    el.btnBlinkFlip.addEventListener("click", function () {
      state.blinkShowB = !state.blinkShowB;
      updateBlinkDom();
    });
    el.chkAutoBlink.addEventListener("change", function () {
      if (reducedMotion) { el.chkAutoBlink.checked = false; return; }
      if (el.chkAutoBlink.checked) {
        state.autoBlinkTimer = window.setInterval(function () {
          state.blinkShowB = !state.blinkShowB;
          updateBlinkDom();
        }, 700);
      } else {
        stopAutoBlink();
      }
    });

    document.addEventListener("keydown", function (ev) {
      if (ev.defaultPrevented || ev.metaKey || ev.ctrlKey || ev.altKey) return;
      const tag = ev.target && ev.target.tagName ? ev.target.tagName.toUpperCase() : "";
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (!el.dialog.open) return;
      if (ev.key === "j") { ev.preventDefault(); if (state.openIndex + 1 < state.filteredRows.length) openDialog(state.openIndex + 1, false); }
      else if (ev.key === "k") { ev.preventDefault(); if (state.openIndex > 0) openDialog(state.openIndex - 1, false); }
      else if (ev.key === "1") { state.mode = "two-up"; renderDialogStage(false); }
      else if (ev.key === "2") { state.mode = "swipe"; renderDialogStage(false); }
      else if (ev.key === "3") { state.mode = "onion"; renderDialogStage(false); }
      else if (ev.key === "4") { state.mode = "diff"; renderDialogStage(false); }
      else if (ev.key === "5") { state.mode = "blink"; renderDialogStage(false); }
      else if ((ev.key === "b" || ev.key === "B") && state.mode === "blink" && tag !== "BUTTON" && tag !== "A") {
        ev.preventDefault();
        state.blinkShowB = !state.blinkShowB;
        updateBlinkDom();
      }
    });
  }

  async function init() {
    wireEvents();
    const route = parseHashRoute();
    setSectionUi(route.section);

    try {
      const reg = await fetchJson("./versions.json");
      if (!reg || reg.schema_version !== 1 || !Array.isArray(reg.versions)) {
        throw new Error("Invalid versions.json schema");
      }
      state.registry = reg;
      el.selA.textContent = "";
      el.selB.textContent = "";
      reg.versions.forEach(function (v) {
        const tagOrKind = v.kind === "release" && v.tag ? "release " + v.tag : "main";
        const label = v.id + " · " + tagOrKind + " (" + String(v.captured_at || "").slice(0, 10) + ")";
        [el.selA, el.selB].forEach(function (sel) {
          const o = document.createElement("option");
          o.value = v.id;
          o.textContent = label;
          sel.appendChild(o);
        });
      });

      if (reg.versions.length === 0) {
        el.coverageBar.textContent = "No snapshots published yet.";
        showBanner("No VRT snapshots published yet.", false);
        return;
      }

      const defs = pickDefaultPair(reg);
      const hasA = !route.a || reg.versions.some(function (v) { return v.id === route.a; });
      const hasB = !route.b || reg.versions.some(function (v) { return v.id === route.b; });

      if (!hasA || !hasB) {
        state.verA = defs.a;
        state.verB = defs.b;
        el.selA.value = state.verA;
        el.selB.value = state.verB;
        el.coverageBar.textContent = "Requested version unavailable.";
        showBanner(
          "Requested snapshot (" + (!hasA ? route.a : route.b) + ") is no longer in the rolling archive. Choose available versions above to compare.",
          false
        );
        return;
      }

      state.verA = route.a || defs.a;
      state.verB = route.b || defs.b;
      el.selA.value = state.verA;
      el.selB.value = state.verB;
      if (VALID_MODES.has(route.mode)) state.mode = route.mode;

      if (reg.versions.length === 1 || state.verA === state.verB || route.id) {
        setStatusFilterUi("all");
      }

      await refreshComparison(route.id);
    } catch (err) {
      el.coverageBar.textContent = "Registry load failed.";
      showBanner("Failed to initialize VRT portal: " + String(err.message || err), true);
    }
  }

  init();
})();
