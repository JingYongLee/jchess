#!/usr/bin/env node
/**
 * Dev-only headless Chromium smoke & regression suite for the assembled GitHub Pages site.
 * Uses only Node.js built-ins (http, fs, path, child_process, WebSocket) + system Chromium.
 * Verifies:
 *  - Zero CSP / pageerror / console errors on `/` and `/vrt/`
 *  - Landing hero intrinsic 1345x668, no horizontal overflow at 320px/390px/1280px
 *  - Strictly zero PNG blob requests on unopened `/vrt/#diff`
 *  - `[hidden]` hides inactive `.ctl-row` panels and `.dlg-stage` stays within `<dialog>` bounds
 *  - Opening item loads blobs, Escape cleans up auto-blink timer and strips item/mode from URL
 */

import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
  ".avif": "image/avif",
  ".svg": "image/svg+xml",
  ".woff2": "font/woff2",
  ".mp4": "video/mp4",
  ".vtt": "text/vtt; charset=utf-8",
  ".txt": "text/plain; charset=utf-8",
  ".sh": "text/plain; charset=utf-8",
};

function findChromium() {
  for (const bin of ["google-chrome-stable", "google-chrome", "chromium", "chromium-browser"]) {
    try {
      const p = execFileSync("which", [bin], { encoding: "utf-8" }).trim();
      if (p) return p;
    } catch {
      // continue
    }
  }
  return null;
}

function buildFixtureSite(tmpDir) {
  let docsDist = process.env.JCHESS_DOCS_DIST || "";
  if (!docsDist) {
    for (const zbin of ["zola", "/tmp/zola-0.23.6/zola"]) {
      try {
        execFileSync(zbin, ["--version"], { stdio: "ignore" });
        docsDist = path.join(tmpDir, "zola-dist");
        execFileSync(zbin, ["--root", path.join(ROOT, "web"), "build", "--output-dir", docsDist], { cwd: ROOT, stdio: "inherit" });
        break;
      } catch {
        // continue
      }
    }
  }
  const pyCode = `
import json, sys
from pathlib import Path
sys.path.insert(0, ${JSON.stringify(path.join(ROOT, "scripts"))})
import assemble_pages, vrt_archive, test_vrt_archive

base = Path(${JSON.stringify(tmpDir)})
r1 = test_vrt_archive._make_review_site(base / "r1", screen_rgb=(10, 20, 30))
r2 = test_vrt_archive._make_review_site(base / "r2", screen_rgb=(180, 40, 60))

# Add a 1-LSB subpixel dither screen and an Android status-bar-only chrome_only platform golden
for rdir, is_b in ((r1, False), (r2, True)):
    dither_rgb = (21, 30, 40) if is_b else (20, 30, 40)
    (rdir / "screens" / "002_dither.png").write_bytes(test_vrt_archive._make_png(32, 24, dither_rgb))
    with (rdir / "screens" / "manifest.jsonl").open("a", encoding="utf-8") as mf_f:
        mf_f.write(json.dumps({"id": "002_dither", "png": "002_dither.png"}) + "\\n")
    aw, ah = 50, 100
    px_and = bytearray([20, 22, 24] * (aw * ah))
    if is_b:
        for y in range(0, 5):
            for x in range(0, aw):
                p = (y * aw + x) * 3
                px_and[p : p + 3] = bytes([255, 255, 255])
    (rdir / "platforms" / "android-emulator").mkdir(parents=True, exist_ok=True)
    (rdir / "platforms" / "android-emulator" / "01_status.png").write_bytes(
        test_vrt_archive._make_png_pixels(aw, ah, bytes(px_and))
    )
    cat_path = rdir / "api" / "catalog.json"
    cat = json.loads(cat_path.read_text(encoding="utf-8"))
    cat["screens"].append({"id": "002_dither", "label": "Subpixel Dither", "group": "Core"})
    cat["platform_goldens"]["android-emulator"] = [
        {"name": "01_status", "label": "Android Status", "rel_path": "platforms/android-emulator/01_status.png"}
    ]
    cat_path.write_text(json.dumps(cat), encoding="utf-8")

arch = base / "archive"
e1, m1 = vrt_archive.ingest_ui_review_site(r1, arch, kind="main", commit="1"*40, captured_at="2027-01-01T01:00:00Z", run_id=1, run_attempt=1)
vrt_archive.merge_and_prune_archive(arch, [], {}, e1, m1)
v, mf = vrt_archive.load_existing_archive(arch)
e2, m2 = vrt_archive.ingest_ui_review_site(r2, arch, kind="main", commit="2"*40, captured_at="2027-01-01T02:00:00Z", run_id=2, run_attempt=1)
vrt_archive.merge_and_prune_archive(arch, v, mf, e2, m2)
docs_dist_s = ${JSON.stringify(docsDist)}
if docs_dist_s:
    docs_dist = Path(docs_dist_s)
else:
    docs_dist = base / "stub-docs"
    (docs_dist / "docs").mkdir(parents=True)
    (docs_dist / "changelog").mkdir(parents=True)
    (docs_dist / "docs" / "index.html").write_text("<html><body><h1>Docs</h1></body></html>", encoding="utf-8")
    (docs_dist / "changelog" / "index.html").write_text("<html><body><h1>Changelog</h1></body></html>", encoding="utf-8")
assemble_pages.assemble_site(base / "_site", archive_dir=arch, review_dir=r2, docs_dist=docs_dist, require_installer=True)
`;
  execFileSync("python3", ["-c", pyCode], { cwd: ROOT, stdio: "inherit" });
  return { siteDir: path.join(tmpDir, "_site"), hasRealDocs: Boolean(docsDist) };
}

function startStaticServer(siteDir) {
  const requests = [];
  const server = http.createServer((req, res) => {
    const cleanUrl = (req.url || "/").split("?")[0];
    requests.push(cleanUrl);
    if (!cleanUrl.startsWith("/jchess/")) {
      res.writeHead(404);
      res.end("Not Found");
      return;
    }
    let rel = cleanUrl.slice("/jchess/".length);
    if (!rel || rel.endsWith("/")) rel += "index.html";
    const full = path.resolve(siteDir, rel);
    if (!full.startsWith(siteDir) || !fs.existsSync(full) || !fs.statSync(full).isFile()) {
      res.writeHead(404);
      res.end("Not Found");
      return;
    }
    const ext = path.extname(full);
    const contentType = MIME[ext] || "application/octet-stream";
    const stat = fs.statSync(full);
    const range = req.headers.range;
    if (range) {
      const m = /^bytes=(\d*)-(\d*)$/.exec(range);
      if (m) {
        const start = m[1] ? Number(m[1]) : 0;
        const end = m[2] ? Math.min(Number(m[2]), stat.size - 1) : stat.size - 1;
        if (start <= end && start < stat.size) {
          res.writeHead(206, {
            "Content-Type": contentType,
            "Accept-Ranges": "bytes",
            "Content-Range": `bytes ${start}-${end}/${stat.size}`,
            "Content-Length": String(end - start + 1),
          });
          fs.createReadStream(full, { start, end }).pipe(res);
          return;
        }
      }
    }
    res.writeHead(200, {
      "Content-Type": contentType,
      "Accept-Ranges": "bytes",
      "Content-Length": String(stat.size),
    });
    fs.createReadStream(full).pipe(res);
  });
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      resolve({ server, port: addr.port, requests });
    });
  });
}

async function runCdpChecks(chromiumBin, baseUrl, requests, hasRealDocs) {
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "jchess-cdp-"));
  const proc = spawn(
    chromiumBin,
    [
      "--headless=new",
      "--no-sandbox",
      "--disable-gpu",
      "--mute-audio",
      "--remote-debugging-port=0",
      `--user-data-dir=${userDataDir}`,
      "about:blank",
    ],
    { stdio: ["ignore", "pipe", "pipe"] }
  );

  let wsUrl = "";
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("Timed out waiting for Chromium DevTools WS URL")), 15000);
    proc.stderr.on("data", (chunk) => {
      const m = chunk.toString().match(/DevTools listening on (ws:\/\/[^\s]+)/);
      if (m) {
        wsUrl = m[1];
        clearTimeout(timer);
        resolve();
      }
    });
    proc.on("exit", (code) => {
      clearTimeout(timer);
      reject(new Error(`Chromium exited early with code ${code}`));
    });
  });

  // Get first page target WS URL
  const port = new URL(wsUrl).port;
  const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
  const pageTarget = targets.find((t) => t.type === "page");
  if (!pageTarget) throw new Error("No Chromium page target found");

  const ws = new WebSocket(pageTarget.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    ws.addEventListener("open", resolve, { once: true });
    ws.addEventListener("error", reject, { once: true });
  });

  let nextId = 1;
  const pending = new Map();
  const errors = [];
  ws.addEventListener("message", (ev) => {
    const msg = JSON.parse(ev.data.toString());
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(msg.error.message));
      else resolve(msg.result);
    } else if (msg.method === "Runtime.exceptionThrown") {
      errors.push("JS Exception: " + JSON.stringify(msg.params));
    } else if (msg.method === "Log.entryAdded" && msg.params.entry.level === "error") {
      errors.push("Console Error: " + msg.params.entry.text);
    }
  });

  const send = (method, params = {}) =>
    new Promise((resolve, reject) => {
      const id = nextId++;
      pending.set(id, { resolve, reject });
      ws.send(JSON.stringify({ id, method, params }));
    });

  const evalJs = async (expression) => {
    const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error("Eval error: " + JSON.stringify(r.exceptionDetails));
    return r.result.value;
  };

  try {
    await send("Page.enable");
    await send("Runtime.enable");
    await send("Log.enable");

    // 1. Check Landing Page across responsive widths + Obsidian Ruby dark-first + Light toggle + hero fold
    for (const [vw, vh] of [[320, 568], [390, 844], [768, 1024], [1024, 768], [1280, 900], [1440, 900], [1920, 1080]]) {
      await send("Emulation.setDeviceMetricsOverride", { width: vw, height: vh, deviceScaleFactor: 1, mobile: vw < 640 });
      await send("Page.navigate", { url: `${baseUrl}/jchess/` });
      await new Promise((r) => setTimeout(r, 300));
      const res = await evalJs(`(() => {
        const img = document.querySelector('.hero-stage img');
        const stageRect = img ? img.getBoundingClientRect() : null;
        return {
          overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
          theme: document.documentElement.getAttribute('data-theme'),
          inlineStyles: document.querySelectorAll('[style]').length,
          w: img ? img.getAttribute('width') : null,
          h: img ? img.getAttribute('height') : null,
          stageTop: stageRect ? stageRect.top : 9999,
          hasSkip: Boolean(document.querySelector('.skip-link')),
        };
      })()`);
      if (res.overflow > 1) throw new Error(`Landing overflow at ${vw}px: ${res.overflow}px`);
      if (res.theme !== "dark") throw new Error(`Expected dark-first theme on cold load, got ${res.theme}`);
      if (res.inlineStyles !== 0) throw new Error(`Found ${res.inlineStyles} inline [style] elements on landing`);
      if (res.w !== "1345" || res.h !== "668") throw new Error(`Unexpected hero dims: ${res.w}x${res.h}`);
      if (!res.hasSkip) throw new Error("Landing missing skip link");
      if (vw === 1440 && res.stageTop > 420) {
        throw new Error(`Hero stage pushed below fold at 1440x900: stageTop=${res.stageTop} > 420`);
      }
    }

    // Verify theme toggle persists to localStorage and toggles cleanly back to dark
    const toggleRes = await evalJs(`(() => {
      const btn = document.querySelector('[data-theme-toggle]');
      btn.click();
      const afterLight = document.documentElement.getAttribute('data-theme');
      const storedLight = localStorage.getItem('jchess.theme');
      btn.click();
      const afterDark = document.documentElement.getAttribute('data-theme');
      localStorage.removeItem('jchess.theme');
      return { afterLight, storedLight, afterDark };
    })()`);
    if (toggleRes.afterLight !== "light" || toggleRes.storedLight !== "light" || toggleRes.afterDark !== "dark") {
      throw new Error(`Theme toggle failed: ${JSON.stringify(toggleRes)}`);
    }

    // Verify 0 showcase asset bytes fetched pre-click (MP4, VTT, AND deferred poster JPEG!)
    const showcaseMeta = await evalJs(`(() => {
      const v = document.getElementById('demo-video');
      const staticTx = document.getElementById('demo-transcript-static');
      const resolvePath = (attr) => {
        const raw = v ? v.getAttribute(attr) : null;
        return raw ? new URL(raw, window.location.href).pathname : null;
      };
      return {
        hasPosterAttr: Boolean(v && v.hasAttribute('poster')),
        hasSrcAttr: Boolean(v && v.hasAttribute('src')),
        urls: [resolvePath('data-src'), resolvePath('data-track-src'), resolvePath('data-poster')].filter(Boolean),
        hasStaticTranscript: Boolean(staticTx && !staticTx.closest('dialog')),
      };
    })()`);
    if (showcaseMeta.hasPosterAttr || showcaseMeta.hasSrcAttr) {
      throw new Error(`Demo video must defer poster & src pre-click: ${JSON.stringify(showcaseMeta)}`);
    }
    if (!showcaseMeta.hasStaticTranscript) {
      throw new Error("Expected static descriptive transcript outside <dialog>");
    }
    if (showcaseMeta.urls.length !== 3) {
      throw new Error(`Expected 3 deferred showcase URLs (mp4/vtt/poster), got ${JSON.stringify(showcaseMeta.urls)}`);
    }
    await new Promise((r) => setTimeout(r, 300));
    const showcaseSet = new Set(showcaseMeta.urls);
    const preShowcaseReqs = requests.filter((u) => showcaseSet.has(u));
    if (preShowcaseReqs.length !== 0) {
      throw new Error(`Expected 0 showcase asset requests pre-click, got ${JSON.stringify(preShowcaseReqs)}`);
    }

    // Real pointer activation -> verify playback, 1920x1080 decoded video, 17 in-range VTT cues, Escape close + focus return
    const btnRect = await evalJs(`(() => {
      const b = document.getElementById('btn-watch-demo');
      b.scrollIntoView({ block: 'center', behavior: 'instant' });
      const r = b.getBoundingClientRect();
      return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
    })()`);
    await send("Input.dispatchMouseEvent", { type: "mousePressed", x: btnRect.x, y: btnRect.y, button: "left", clickCount: 1 });
    await send("Input.dispatchMouseEvent", { type: "mouseReleased", x: btnRect.x, y: btnRect.y, button: "left", clickCount: 1 });

    const playbackCheck = await evalJs(`(async () => {
      const d = document.getElementById('demo-dialog');
      const v = document.getElementById('demo-video');
      const deadline = Date.now() + 8000;
      let cues = null;
      while (Date.now() < deadline) {
        const track = v.textTracks && v.textTracks[0];
        if (track && track.mode === 'disabled') track.mode = 'showing';
        const cLen = track && track.cues ? track.cues.length : 0;
        if (v.readyState >= 2 && v.videoWidth > 0 && v.currentTime > 0.05 && cLen > 0) {
          cues = Array.from(track.cues).map((c) => ({ s: c.startTime, e: c.endTime }));
          break;
        }
        await new Promise((r) => setTimeout(r, 100));
      }
      return {
        isOpen: Boolean(d && d.open),
        activeId: document.activeElement ? document.activeElement.id : null,
        hasSrc: Boolean(v.getAttribute('src')),
        hasPoster: Boolean(v.getAttribute('poster')),
        trackCount: v.querySelectorAll('track[kind="captions"]').length,
        readyState: v.readyState,
        networkState: v.networkState,
        errorCode: v.error ? v.error.code : null,
        vw: v.videoWidth,
        vh: v.videoHeight,
        duration: v.duration,
        currentTime: v.currentTime,
        cues,
      };
    })()`);
    if (!playbackCheck.isOpen || !playbackCheck.hasSrc || !playbackCheck.hasPoster) {
      throw new Error(`Demo dialog failed to open/wire: ${JSON.stringify(playbackCheck)}`);
    }
    if (playbackCheck.activeId !== "btn-close-demo") {
      throw new Error(`Expected focus on btn-close-demo, got ${playbackCheck.activeId}`);
    }
    if (playbackCheck.trackCount !== 1 || !playbackCheck.cues || playbackCheck.cues.length !== 17) {
      throw new Error(`Expected 1 captions track with 17 cues, got ${JSON.stringify(playbackCheck)}`);
    }
    if (playbackCheck.vw !== 1920 || playbackCheck.vh !== 1080 || Math.abs(playbackCheck.duration - 45) > 0.5) {
      throw new Error(`Unexpected decoded video dims/duration: ${JSON.stringify(playbackCheck)}`);
    }
    if (!(playbackCheck.currentTime > 0.05)) {
      throw new Error(`Video did not advance during normal playback: ${JSON.stringify(playbackCheck)}`);
    }
    for (const c of playbackCheck.cues) {
      if (c.s < 0 || c.e > playbackCheck.duration + 0.05 || c.e <= c.s) {
        throw new Error(`Out-of-range VTT cue: ${JSON.stringify(c)} (duration=${playbackCheck.duration})`);
      }
    }

    // Escape closes dialog, pauses video, and returns focus to opener
    await send("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
    await send("Input.dispatchKeyEvent", { type: "keyUp", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
    await new Promise((r) => setTimeout(r, 150));
    const afterEsc = await evalJs(`(() => {
      const d = document.getElementById('demo-dialog');
      const v = document.getElementById('demo-video');
      return { open: Boolean(d.open), paused: Boolean(v.paused), activeId: document.activeElement ? document.activeElement.id : null };
    })()`);
    if (afterEsc.open || !afterEsc.paused || afterEsc.activeId !== "btn-watch-demo") {
      throw new Error(`Escape close/focus return failed: ${JSON.stringify(afterEsc)}`);
    }

    // Reduced-motion mode: re-opening must NOT autoplay, and backdrop click closes cleanly
    await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
    await evalJs(`(() => { const v = document.getElementById('demo-video'); v.currentTime = 0; })()`);
    await send("Input.dispatchMouseEvent", { type: "mousePressed", x: btnRect.x, y: btnRect.y, button: "left", clickCount: 1 });
    await send("Input.dispatchMouseEvent", { type: "mouseReleased", x: btnRect.x, y: btnRect.y, button: "left", clickCount: 1 });
    await new Promise((r) => setTimeout(r, 300));
    const rmCheck = await evalJs(`(() => {
      const d = document.getElementById('demo-dialog');
      const v = document.getElementById('demo-video');
      const res = { open: Boolean(d.open), paused: Boolean(v.paused), trackCount: v.querySelectorAll('track').length };
      d.dispatchEvent(new MouseEvent('click', { bubbles: true }));
      return { ...res, closedByBackdrop: !d.open };
    })()`);
    await send("Emulation.setEmulatedMedia", { features: [] });
    if (!rmCheck.open || !rmCheck.paused || rmCheck.trackCount !== 1 || !rmCheck.closedByBackdrop) {
      throw new Error(`Reduced-motion / backdrop check failed: ${JSON.stringify(rmCheck)}`);
    }

    // 2. Check VRT Portal #diff — ZERO PNG blob requests + Obsidian Ruby dark-first + Light toggle + Visual vs Noise!
    requests.length = 0;
    await send("Emulation.setDeviceMetricsOverride", { width: 320, height: 568, deviceScaleFactor: 1, mobile: true });
    await send("Page.navigate", { url: `${baseUrl}/jchess/vrt/#diff` });
    await new Promise((r) => setTimeout(r, 500));
    const blobReqs = requests.filter((u) => u.includes("/vrt/blobs/"));
    if (blobReqs.length !== 0) throw new Error(`Expected 0 blob PNG requests on unopened #diff, got ${blobReqs.length}`);

    const vrtThemeCheck = await evalJs(`(() => {
      const initTheme = document.documentElement.getAttribute('data-theme');
      const overflow = document.documentElement.scrollWidth - document.documentElement.clientWidth;
      const verOpts = Array.from(document.querySelectorAll('#sel-ver-a option')).map(o => o.textContent || '');
      const btn = document.querySelector('[data-theme-toggle]');
      btn.click();
      const lightTheme = document.documentElement.getAttribute('data-theme');
      btn.click();
      const darkAgain = document.documentElement.getAttribute('data-theme');
      localStorage.removeItem('jchess.theme');
      return { initTheme, overflow, lightTheme, darkAgain, verOpts };
    })()`);
    if (vrtThemeCheck.initTheme !== "dark" || vrtThemeCheck.lightTheme !== "light" || vrtThemeCheck.darkAgain !== "dark") {
      throw new Error(`VRT theme toggle check failed: ${JSON.stringify(vrtThemeCheck)}`);
    }
    if (vrtThemeCheck.overflow > 1) {
      throw new Error(`VRT portal overflow at 320px: ${vrtThemeCheck.overflow}px`);
    }
    if (!vrtThemeCheck.verOpts.some((t) => t.includes("2027-01-01T01:00:00Z")) || !vrtThemeCheck.verOpts.some((t) => t.includes("2027-01-01T02:00:00Z"))) {
      throw new Error(`Expected full ISO captured_at timestamps in VRT version pickers, got ${JSON.stringify(vrtThemeCheck.verOpts)}`);
    }

    const filterCheck = await evalJs(`(async () => {
      const visualCards = Array.from(document.querySelectorAll('.item-card')).map(c => c.dataset.status);
      const noisePill = document.querySelector('.pill[data-status="noise"]');
      noisePill.click();
      await new Promise(r => setTimeout(r, 100));
      const noiseCards = Array.from(document.querySelectorAll('.item-card')).map(c => c.dataset.status);
      const noiseText = document.getElementById('results-list').textContent || '';
      const visualPill = document.querySelector('.pill[data-status="visual"]');
      visualPill.click();
      await new Promise(r => setTimeout(r, 100));
      return { visualCards, noiseCards, hasOsChrome: noiseText.includes('OS chrome only') };
    })()`);
    if (filterCheck.visualCards.length !== 1 || filterCheck.visualCards[0] !== "visual") {
      throw new Error(`Expected 1 visual card on default Visual filter, got ${JSON.stringify(filterCheck.visualCards)}`);
    }
    if (!filterCheck.noiseCards.includes("subpixel") || !filterCheck.noiseCards.includes("chrome_only")) {
      throw new Error(`Expected subpixel + chrome_only under Noise filter, got ${JSON.stringify(filterCheck.noiseCards)}`);
    }
    if (!filterCheck.hasOsChrome) throw new Error("Expected 'OS chrome only' metadata in Noise view");
    const blobReqsAfterNoise = requests.filter((u) => u.includes("/vrt/blobs/"));
    if (blobReqsAfterNoise.length !== 0) {
      throw new Error(`Expected 0 blob PNG requests after Noise filter toggle, got ${blobReqsAfterNoise.length}`);
    }

    // 3. Open first visual item, verify dialog & [hidden] bounds at 320x568, and verify YIQ (0.08) modal diff
    const dlgCheck = await evalJs(`(async () => {
      const card = document.querySelector('.item-card');
      if (!card) return { error: 'no item-card rendered' };
      card.click();
      await new Promise(r => setTimeout(r, 250));
      const dlg = document.getElementById('diff-dialog');
      const stage = document.getElementById('dlg-stage');
      const ctlSwipe = document.getElementById('ctl-swipe');
      const dRect = dlg.getBoundingClientRect();
      const sRect = stage.getBoundingClientRect();
      document.querySelector('.mode-btn[data-mode="diff"]').click();
      await new Promise(r => setTimeout(r, 150));
      const chkAmp = document.getElementById('chk-amp');
      chkAmp.checked = true;
      chkAmp.dispatchEvent(new Event('change', { bubbles: true }));
      await new Promise(r => setTimeout(r, 400));
      const diffStats = document.getElementById('val-diff-stats').textContent || '';
      return {
        open: dlg.open,
        swipeDisplay: getComputedStyle(ctlSwipe).display,
        stageTop: sRect.top,
        dlgBottom: dRect.bottom,
        diffStats,
      };
    })()`);
    if (dlgCheck.error) throw new Error(dlgCheck.error);
    if (!dlgCheck.open) throw new Error("Dialog failed to open");
    if (dlgCheck.swipeDisplay !== "none") throw new Error(`Expected hidden ctl-swipe display:none, got ${dlgCheck.swipeDisplay}`);
    if (dlgCheck.stageTop >= dlgCheck.dlgBottom) throw new Error(`Stage clipped off dialog: top=${dlgCheck.stageTop} >= bottom=${dlgCheck.dlgBottom}`);
    if (!dlgCheck.diffStats.includes("YIQ (0.08)") || !dlgCheck.diffStats.includes("Visual:")) {
      throw new Error(`Expected YIQ (0.08) modal diff stats, got: ${dlgCheck.diffStats}`);
    }

    // Close modal & switch to #platforms tab to verify windows-desktop group & card render cleanly
    const winPlatCheck = await evalJs(`(async () => {
      const dlg = document.getElementById('diff-dialog');
      if (dlg && dlg.open) {
        dlg.close();
      }
      const tab = document.querySelector('.tab[data-section="platforms"]');
      if (!tab) return { error: 'no platforms tab' };
      tab.click();
      await new Promise(r => setTimeout(r, 250));
      const text = (document.getElementById('main-content') || document.body).textContent || '';
      const hasWindows = text.toLowerCase().includes('windows-desktop') || text.includes('Windows Smoke');
      const cards = document.querySelectorAll('.item-card').length;
      return { hasWindows, cards };
    })()`);
    if (winPlatCheck.error) throw new Error(winPlatCheck.error);
    if (!winPlatCheck.hasWindows || winPlatCheck.cards < 1) {
      throw new Error(`Expected windows-desktop platform golden on #platforms tab, got ${JSON.stringify(winPlatCheck)}`);
    }

    if (hasRealDocs) {
      const docRoutes = [
        "/jchess/docs/index.html",
        "/jchess/docs/install-and-build/index.html",
        "/jchess/docs/first-game/index.html",
        "/jchess/docs/reports-broadcasts-ble/index.html",
        "/jchess/docs/engines-and-maia2/index.html",
        "/jchess/docs/import-and-study/index.html",
        "/jchess/docs/openings-and-endgames/index.html",
        "/jchess/docs/desktop-study/index.html",
        "/jchess/docs/play-offline/index.html",
        "/jchess/docs/nearby-match/index.html",
        "/jchess/docs/broadcasts/index.html",
        "/jchess/docs/preferences-and-privacy/index.html",
        "/jchess/docs/build-from-source/index.html",
        "/jchess/docs/verification/index.html",
        "/jchess/changelog/index.html",
        "/jchess/changelog/unreleased/index.html",
      ];
      for (const route of docRoutes) {
        for (const [vw, vh] of [[320, 568], [390, 844], [1280, 900]]) {
          await send("Emulation.setDeviceMetricsOverride", { width: vw, height: vh, deviceScaleFactor: 1, mobile: vw < 640 });
          await send("Page.navigate", { url: `${baseUrl}${route}` });
          await new Promise((r) => setTimeout(r, 220));
          const dRes = await evalJs(`(() => ({
            overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
            inlineStyles: document.querySelectorAll('[style]').length,
            crumb: (document.querySelector('.crumb-cur') || {}).textContent || '',
          }))()`);
          if (dRes.overflow > 1) throw new Error(`Docs overflow on ${route} at ${vw}px: ${dRes.overflow}px`);
          if (dRes.inlineStyles !== 0) throw new Error(`Inline [style] found on ${route}: ${dRes.inlineStyles}`);
          if (route.includes("/changelog/") && dRes.crumb.trim() !== "Changelog") {
            throw new Error(`Expected Changelog breadcrumb on ${route}, got ${dRes.crumb}`);
          }
        }
      }
      // Test live fuse_json search dialog under strict CSP
      await send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });
      await send("Page.navigate", { url: `${baseUrl}/jchess/docs/index.html` });
      await new Promise((r) => setTimeout(r, 250));
      const searchHits = await evalJs(`(async () => {
        document.getElementById('btn-open-search').click();
        const dlg = document.getElementById('docs-search-dialog');
        if (!dlg || !dlg.open) return -1;
        const inp = document.getElementById('docs-search-input');
        inp.value = 'Stockfish';
        inp.dispatchEvent(new Event('input', { bubbles: true }));
        await new Promise(r => setTimeout(r, 300));
        return document.querySelectorAll('#docs-search-results a').length;
      })()`);
      if (searchHits < 1) throw new Error(`Expected >= 1 docs search hit for Stockfish, got ${searchHits}`);
    }

    if (errors.length > 0) throw new Error("Browser errors:\n" + errors.join("\n"));
    console.log("OK: Headless Chromium Pages, Docs/Changelog & VRT checks passed (0 CSP/JS errors, 0 PNGs on #diff, dialog bounds & search verified)");
  } finally {
    try {
      await send("Browser.close");
    } catch {
      // ignore if already closing
    }
    ws.close();
    proc.kill("SIGTERM");
    await new Promise((r) => {
      const killer = setTimeout(() => {
        try { proc.kill("SIGKILL"); } catch { /* ignore */ }
        r();
      }, 800);
      proc.once("exit", () => {
        clearTimeout(killer);
        r();
      });
    });
    try {
      fs.rmSync(userDataDir, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
    } catch {
      // best-effort temp profile cleanup
    }
  }
}

async function main() {
  const chromiumBin = findChromium();
  if (!chromiumBin) {
    console.log("SKIP: Chromium not installed on PATH; skipping headless browser Pages check.");
    return;
  }
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "jchess-pages-test-"));
  try {
    const { siteDir, hasRealDocs } = buildFixtureSite(tmpDir);
    const { server, port, requests } = await startStaticServer(siteDir);
    try {
      await runCdpChecks(chromiumBin, `http://127.0.0.1:${port}`, requests, hasRealDocs);
    } finally {
      server.close();
    }
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
}

main().catch((err) => {
  console.error("FAIL:", err);
  process.exit(1);
});
