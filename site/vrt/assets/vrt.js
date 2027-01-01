(function () {
  "use strict";

  const SHA_RE = /^[0-9a-f]{64}$/;
  const YIQ_THRESHOLD = 0.08;
  const YIQ_MAX_DELTA = 35215.0 * YIQ_THRESHOLD * YIQ_THRESHOLD;
  const VALID_MODES = new Set(["two-up", "swipe", "onion", "diff", "blink"]);
  const VALID_SECTIONS = new Set(["diff", "screens", "components", "platforms", "foundations"]);
  const motionMq = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
  let reducedMotion = Boolean(motionMq && motionMq.matches);

  const state = {
    registry: null,
    manifestPromises: new Map(),
    pairPromises: new Map(),
    compareGen: 0,
    canvasJobGen: 0,
    scanRunning: false,
    verA: "",
    verB: "",
    section: "diff",
    statusFilter: "visual",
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
    btnVerifyPerceptual: document.getElementById("btn-verify-perceptual"),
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

  function loadPairDiff(verA, verB) {
    if (!verA || !verB || verA === verB) return Promise.resolve(null);
    const pairs = state.registry && Array.isArray(state.registry.pairs) ? state.registry.pairs : [];
    const fwd = verA + "__" + verB;
    const rev = verB + "__" + verA;
    let chosen = "";
    if (pairs.indexOf(fwd) !== -1) chosen = fwd;
    else if (pairs.indexOf(rev) !== -1) chosen = rev;
    if (!chosen) return Promise.resolve(null);
    if (state.pairPromises.has(chosen)) return state.pairPromises.get(chosen);
    const p = fetchJson("./pairs/" + encodeURIComponent(chosen) + ".json").then(function (data) {
      if (!data || data.schema_version !== 1 || typeof data.items !== "object" || !data.items) {
        return null;
      }
      return data;
    }).catch(function () {
      state.pairPromises.delete(chosen);
      return null;
    });
    state.pairPromises.set(chosen, p);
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
          platform: typeof item.platform === "string" ? item.platform : "",
          id: String(item.id || k),
          label: String(item.label || k),
          group: String(item.group || cat),
          width: Number(item.width || 0),
          height: Number(item.height || 0),
          sha256: item.sha256,
          interior_sha256: (typeof item.interior_sha256 === "string" && SHA_RE.test(item.interior_sha256)) ? item.interior_sha256 : "",
          bytes: Number(item.bytes || 0),
        });
      });
    });
    return map;
  }

  function computeRows(mfA, mfB, pairDiff) {
    const mapA = flattenManifest(mfA);
    const mapB = flattenManifest(mfB);
    const pairItems = pairDiff && pairDiff.items ? pairDiff.items : null;
    const keys = Array.from(new Set(Array.from(mapA.keys()).concat(Array.from(mapB.keys())))).sort();
    const out = [];
    for (let i = 0; i < keys.length; i++) {
      const key = keys[i];
      const a = mapA.get(key) || null;
      const b = mapB.get(key) || null;
      let status = "same";
      let diffInfo = null;
      if (a && !b) {
        status = "removed";
      } else if (!a && b) {
        status = "added";
      } else if (a && b && a.sha256 !== b.sha256) {
        const pre = pairItems && pairItems[key] ? pairItems[key] : null;
        if (pre && (pre.verdict === "visual" || pre.verdict === "subpixel" || pre.verdict === "chrome_only")) {
          status = pre.verdict;
          diffInfo = pre;
        } else if (a.interior_sha256 && b.interior_sha256 && a.interior_sha256 === b.interior_sha256) {
          status = "chrome_only";
          diffInfo = { verdict: "chrome_only" };
        } else {
          status = "changed";
        }
      }
      const ref = b || a;
      out.push({
        key: key,
        category: ref.category,
        platform: ref.platform || "",
        id: ref.id,
        label: ref.label,
        group: ref.group,
        status: status,
        diffInfo: diffInfo,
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

  function matchesStatusFilter(row, statusFilter) {
    if (statusFilter === "all") return true;
    if (statusFilter === "visual") return row.status === "visual" || row.status === "changed";
    if (statusFilter === "noise") return row.status === "subpixel" || row.status === "chrome_only";
    return row.status === statusFilter;
  }

  function badgeMetaForRow(row) {
    if (row.status === "visual") return { cls: "badge-visual", text: "visual" };
    if (row.status === "changed") return { cls: "badge-changed", text: "byte diff" };
    if (row.status === "subpixel") return { cls: "badge-noise", text: "subpixel" };
    if (row.status === "chrome_only") return { cls: "badge-noise", text: "os chrome" };
    if (row.status === "added") return { cls: "badge-added", text: "added" };
    if (row.status === "removed") return { cls: "badge-removed", text: "removed" };
    return { cls: "badge-same", text: "unchanged" };
  }

  function detailSuffixForRow(row) {
    const info = row.diffInfo;
    if (row.status === "visual") {
      if (info && info.reason === "dim_mismatch") return " · Dimensions changed";
      if (info && typeof info.visual_px === "number") {
        const pct = Number(info.visual_pct || 0).toFixed(2);
        return " · " + pct + "% visual (" + info.visual_px + " px)";
      }
      return " · visual change";
    }
    if (row.status === "chrome_only") return " · OS chrome only";
    if (row.status === "subpixel") {
      const aa = info && typeof info.aa_px === "number" ? info.aa_px : 0;
      return " · 0 visual px (" + aa + " AA/subpixel)";
    }
    if (row.status === "changed") return " · unverified bytes";
    return "";
  }

  function renderList() {
    disconnectThumbObserver();
    if (state.section === "foundations") return;

    const q = state.search.trim().toLowerCase();
    const isGallery = state.section === "screens" || state.section === "components" || state.section === "platforms";
    el.btnClearFilters.hidden = !(state.groupFilter || q || (state.section === "diff" && state.statusFilter !== "all"));

    const filtered = state.rows.filter(function (r) {
      if (state.section !== "diff" && r.category !== state.section) return false;
      if (state.section === "diff" && !matchesStatusFilter(r, state.statusFilter)) return false;
      if (state.groupFilter && r.group !== state.groupFilter) return false;
      if (q && r.key.toLowerCase().indexOf(q) === -1 && r.label.toLowerCase().indexOf(q) === -1) return false;
      return true;
    });
    state.filteredRows = filtered;

    const counts = { visual: 0, changed: 0, subpixel: 0, chrome_only: 0, added: 0, removed: 0, same: 0 };
    state.rows.forEach(function (r) {
      if (state.section === "diff" || r.category === state.section) {
        counts[r.status] = (counts[r.status] || 0) + 1;
      }
    });

    const noiseTotal = counts.subpixel + counts.chrome_only;
    const summaryParts = [
      counts.visual + " visual",
    ];
    if (counts.changed > 0) summaryParts.push(counts.changed + " unverified");
    if (noiseTotal > 0) {
      summaryParts.push(
        noiseTotal + " noise (" + counts.subpixel + " subpixel, " + counts.chrome_only + " OS chrome)"
      );
    }
    summaryParts.push(counts.added + " added");
    summaryParts.push(counts.removed + " removed");
    summaryParts.push(counts.same + " unchanged");

    el.resultsSummary.textContent = "Showing " + filtered.length + " items (" + summaryParts.join(", ") + ").";

    if (state.section === "diff" && counts.changed > 0 && !state.scanRunning) {
      el.btnVerifyPerceptual.hidden = false;
      el.btnVerifyPerceptual.disabled = false;
      el.btnVerifyPerceptual.textContent = "Verify " + counts.changed + " perceptually";
    } else if (!state.scanRunning) {
      el.btnVerifyPerceptual.hidden = true;
    }

    el.resultsList.textContent = "";
    const frag = document.createDocumentFragment();
    const lazyImgs = [];

    filtered.forEach(function (row, idx) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "item-card";
      btn.dataset.status = row.status;
      btn.addEventListener("click", function () { openDialog(idx, true); });

      const top = document.createElement("div");
      top.className = "item-top";
      const lbl = document.createElement("span");
      lbl.className = "item-label";
      lbl.textContent = row.label;
      const bm = badgeMetaForRow(row);
      const badge = document.createElement("span");
      badge.className = "badge " + bm.cls;
      badge.textContent = bm.text;
      top.appendChild(lbl);
      top.appendChild(badge);

      const sub = document.createElement("div");
      sub.className = "item-sub";
      const ref = row.b || row.a;
      sub.textContent = row.key + " · " + ref.width + "×" + ref.height + detailSuffixForRow(row);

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

  function interiorBounds(w, h, platform) {
    const plat = String(platform || "").toLowerCase();
    let x0 = 0;
    let y0 = 0;
    let x1 = w;
    let y1 = h;
    if (plat.indexOf("android") !== -1 || plat.indexOf("ios") !== -1) {
      if (h >= w) {
        y0 = Math.floor(h * 0.07);
        y1 = Math.floor(h * 0.93);
        x0 = Math.floor(w * 0.02);
        x1 = Math.floor(w * 0.98);
      } else {
        y0 = Math.floor(h * 0.08);
        y1 = Math.floor(h * 0.92);
        x0 = Math.floor(w * 0.06);
        x1 = Math.floor(w * 0.94);
      }
    }
    y0 = Math.max(0, y0);
    y1 = Math.max(y0 + 1, Math.min(h, y1));
    x0 = Math.max(0, x0);
    x1 = Math.max(x0 + 1, Math.min(w, x1));
    return { x0: x0, y0: y0, x1: x1, y1: y1 };
  }

  function yiqDeltaRgba(d1, d2, p) {
    const dr = d1[p] - d2[p];
    const dg = d1[p + 1] - d2[p + 1];
    const db = d1[p + 2] - d2[p + 2];
    const y = dr * 0.29889531 + dg * 0.58662247 + db * 0.11448223;
    const i = dr * 0.59597799 - dg * 0.27417610 - db * 0.32180189;
    const q = dr * 0.21147017 - dg * 0.52261711 + db * 0.31114694;
    return 0.5053 * y * y + 0.299 * i * i + 0.1957 * q * q;
  }

  function hasManySiblingsRgba(d, x1, y1, w, h) {
    const xMin = Math.max(0, x1 - 1);
    const yMin = Math.max(0, y1 - 1);
    const xMax = Math.min(w - 1, x1 + 1);
    const yMax = Math.min(h - 1, y1 + 1);
    const pos = (y1 * w + x1) * 4;
    const r0 = d[pos];
    const g0 = d[pos + 1];
    const b0 = d[pos + 2];
    let zeroes = (x1 === xMin || x1 === xMax || y1 === yMin || y1 === yMax) ? 1 : 0;
    for (let y = yMin; y <= yMax; y++) {
      const rowBase = y * w * 4;
      for (let x = xMin; x <= xMax; x++) {
        if (x === x1 && y === y1) continue;
        const p = rowBase + x * 4;
        if (d[p] === r0 && d[p + 1] === g0 && d[p + 2] === b0) {
          zeroes++;
          if (zeroes > 2) return true;
        }
      }
    }
    return false;
  }

  function isAntialiasedRgba(d1, x1, y1, w, h, d2) {
    const xMin = Math.max(0, x1 - 1);
    const yMin = Math.max(0, y1 - 1);
    const xMax = Math.min(w - 1, x1 + 1);
    const yMax = Math.min(h - 1, y1 + 1);
    const pos = (y1 * w + x1) * 4;
    const r0 = d1[pos];
    const g0 = d1[pos + 1];
    const b0 = d1[pos + 2];
    let zeroes = (x1 === xMin || x1 === xMax || y1 === yMin || y1 === yMax) ? 1 : 0;
    let minY = 0;
    let maxY = 0;
    let minX = x1;
    let minYy = y1;
    let maxX = x1;
    let maxYy = y1;
    for (let y = yMin; y <= yMax; y++) {
      const rowBase = y * w * 4;
      for (let x = xMin; x <= xMax; x++) {
        if (x === x1 && y === y1) continue;
        const p = rowBase + x * 4;
        const dr = d1[p] - r0;
        const dg = d1[p + 1] - g0;
        const db = d1[p + 2] - b0;
        if (dr === 0 && dg === 0 && db === 0) {
          zeroes++;
          if (zeroes > 2) return false;
          continue;
        }
        const yd = dr * 0.29889531 + dg * 0.58662247 + db * 0.11448223;
        if (yd < minY) {
          minY = yd;
          minX = x;
          minYy = y;
        } else if (yd > maxY) {
          maxY = yd;
          maxX = x;
          maxYy = y;
        }
      }
    }
    if (minY === 0 || maxY === 0) return false;
    return (
      (hasManySiblingsRgba(d1, minX, minYy, w, h) && hasManySiblingsRgba(d2, minX, minYy, w, h)) ||
      (hasManySiblingsRgba(d1, maxX, maxYy, w, h) && hasManySiblingsRgba(d2, maxX, maxYy, w, h))
    );
  }

  // Chunked YIQ (0.08) + 3x3 AA perceptual diff (yields <= 24 ms per frame, cancellable)
  function runChunkedYiqDiff(imgA, imgB, platform, targetCanvas, isCancelled, onDone) {
    const w = imgA.naturalWidth;
    const h = imgA.naturalHeight;
    if (!w || !h || w !== imgB.naturalWidth || h !== imgB.naturalHeight) {
      onDone({ verdict: "visual", reason: "dim_mismatch", visual_px: 0, aa_px: 0, visual_pct: 0, max_yiq: 0 });
      return;
    }
    const cA = document.createElement("canvas");
    const cB = document.createElement("canvas");
    cA.width = cB.width = w;
    cA.height = cB.height = h;
    const ctxA = cA.getContext("2d", { willReadFrequently: true });
    const ctxB = cB.getContext("2d", { willReadFrequently: true });
    ctxA.drawImage(imgA, 0, 0);
    ctxB.drawImage(imgB, 0, 0);
    const dA = ctxA.getImageData(0, 0, w, h).data;
    const dB = ctxB.getImageData(0, 0, w, h).data;

    let ctxOut = null;
    let outImg = null;
    let outData = null;
    if (targetCanvas) {
      targetCanvas.width = w;
      targetCanvas.height = h;
      ctxOut = targetCanvas.getContext("2d");
      outImg = ctxOut.createImageData(w, h);
      outData = outImg.data;
    }

    const bounds = interiorBounds(w, h, platform);
    const totalInteriorPx = Math.max(1, (bounds.x1 - bounds.x0) * (bounds.y1 - bounds.y0));
    const BAND_ROWS = 48;
    let y = 0;
    let visualPx = 0;
    let aaPx = 0;
    let maxYiq = 0;

    function step() {
      if (isCancelled()) return;
      const t0 = performance.now();
      while (y < h) {
        const yEnd = Math.min(h, y + BAND_ROWS);
        for (let row = y; row < yEnd; row++) {
          const inY = row >= bounds.y0 && row < bounds.y1;
          const rowBase = row * w * 4;
          for (let x = 0; x < w; x++) {
            const p = rowBase + x * 4;
            const inInterior = inY && x >= bounds.x0 && x < bounds.x1;
            const same = dA[p] === dB[p] && dA[p + 1] === dB[p + 1] && dA[p + 2] === dB[p + 2];
            let cls = 0; // 0=unchanged, 1=aa/subpixel, 2=visual
            if (!same && inInterior) {
              const delta = yiqDeltaRgba(dA, dB, p);
              if (delta > maxYiq) maxYiq = delta;
              if (delta > YIQ_MAX_DELTA) {
                if (isAntialiasedRgba(dA, x, row, w, h, dB) || isAntialiasedRgba(dB, x, row, w, h, dA)) {
                  aaPx++;
                  cls = 1;
                } else {
                  visualPx++;
                  cls = 2;
                }
              } else {
                aaPx++;
                cls = 1;
              }
            }
            if (outData) {
              if (cls === 2) {
                // Magenta = real visual diff
                outData[p] = 225;
                outData[p + 1] = 29;
                outData[p + 2] = 72;
                outData[p + 3] = 255;
              } else if (cls === 1) {
                // Amber/yellow = AA/subpixel noise
                outData[p] = 245;
                outData[p + 1] = 158;
                outData[p + 2] = 11;
                outData[p + 3] = 255;
              } else {
                // Dimmed grayscale = unchanged (or masked OS chrome)
                const gray = ((dB[p] * 77 + dB[p + 1] * 150 + dB[p + 2] * 29) >> 8) >> 2;
                outData[p] = gray;
                outData[p + 1] = gray;
                outData[p + 2] = gray;
                outData[p + 3] = 255;
              }
            }
          }
        }
        y = yEnd;
        if (performance.now() - t0 >= 24) break;
      }
      if (y < h) {
        window.requestAnimationFrame(step);
      } else {
        if (ctxOut && outImg) ctxOut.putImageData(outImg, 0, 0);
        let verdict = "subpixel";
        if (visualPx > 0) verdict = "visual";
        else if (aaPx === 0) verdict = "chrome_only";
        onDone({
          verdict: verdict,
          visual_px: visualPx,
          aa_px: aaPx,
          visual_pct: Number(((100 * visualPx) / totalInteriorPx).toFixed(4)),
          max_yiq: Number(maxYiq.toFixed(2)),
        });
      }
    }
    window.requestAnimationFrame(step);
  }

  function runChunkedCanvasDiff(imgA, imgB, platform, targetCanvas, jobGen) {
    el.valDiffStats.textContent = "Computing YIQ (0.08) + 3×3 AA perceptual diff…";
    try {
      runChunkedYiqDiff(
        imgA,
        imgB,
        platform,
        targetCanvas,
        function () { return jobGen !== state.canvasJobGen || !el.dialog.open; },
        function (res) {
          if (jobGen !== state.canvasJobGen || !el.dialog.open) return;
          if (res.reason === "dim_mismatch") {
            el.valDiffStats.textContent =
              "Dimension mismatch (" + imgA.naturalWidth + "×" + imgA.naturalHeight + " vs " +
              imgB.naturalWidth + "×" + imgB.naturalHeight + ")";
            return;
          }
          el.valDiffStats.textContent =
            "Visual: " + res.visual_px + " px (" + res.visual_pct.toFixed(2) + "%) · AA/Subpixel: " +
            res.aa_px + " px · YIQ (0.08)";
        }
      );
    } catch (_err) {
      el.valDiffStats.textContent = "Canvas readback unavailable in this browser context.";
    }
  }

  async function runOptInPerceptualScan() {
    if (state.scanRunning) return;
    const scanGen = state.compareGen;
    const targets = state.rows.filter(function (r) { return r.status === "changed" && r.a && r.b; });
    if (targets.length === 0) return;

    state.scanRunning = true;
    el.btnVerifyPerceptual.hidden = false;
    el.btnVerifyPerceptual.disabled = true;

    try {
      for (let i = 0; i < targets.length; i++) {
        if (scanGen !== state.compareGen) return;
        const row = targets[i];
        el.btnVerifyPerceptual.textContent = "Verifying " + (i + 1) + " / " + targets.length + "…";
        if (row.a.width !== row.b.width || row.a.height !== row.b.height) {
          row.status = "visual";
          row.diffInfo = { verdict: "visual", reason: "dim_mismatch" };
          continue;
        }
        try {
          const imgs = await Promise.all([
            loadImageChecked(blobUrl(row.a.sha256), "", row.a.width, row.a.height),
            loadImageChecked(blobUrl(row.b.sha256), "", row.b.width, row.b.height),
          ]);
          if (scanGen !== state.compareGen) return;
          const res = await new Promise(function (resolve) {
            runChunkedYiqDiff(
              imgs[0],
              imgs[1],
              row.platform,
              null,
              function () { return scanGen !== state.compareGen; },
              resolve
            );
          });
          if (scanGen !== state.compareGen) return;
          row.status = res.verdict;
          row.diffInfo = res;
        } catch (_err) {
          // Leave row as unverified byte diff if image decode fails
        }
      }
    } finally {
      if (scanGen === state.compareGen) {
        state.scanRunning = false;
        renderList();
      }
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
          runChunkedCanvasDiff(imgA, imgB, row.platform, canvas, jobGen);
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
    state.scanRunning = false;
    el.btnVerifyPerceptual.hidden = true;
    const reqA = state.verA;
    const reqB = state.verB;
    showBanner("", false);
    el.coverageBar.textContent = "Loading manifests…";
    try {
      const pA = loadManifest(reqA);
      const pB = reqB === reqA ? pA : loadManifest(reqB);
      const pDiff = loadPairDiff(reqA, reqB);
      const pair = await Promise.all([pA, pB, pDiff]);
      if (gen !== state.compareGen) return;
      const mfA = pair[0];
      const mfB = pair[1];
      const pairDiff = pair[2];
      state.rows = computeRows(mfA, mfB, pairDiff);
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
    el.btnVerifyPerceptual.addEventListener("click", runOptInPerceptualScan);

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
        const isoTs = String(v.captured_at || "").trim();
        const label = v.id + " · " + tagOrKind + (isoTs ? " (" + isoTs + ")" : "");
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
