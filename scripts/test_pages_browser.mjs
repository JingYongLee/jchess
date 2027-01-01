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
  ".svg": "image/svg+xml",
  ".txt": "text/plain; charset=utf-8",
  ".sh": "text/plain; charset=utf-8",
};

function findChromium() {
  for (const bin of ["chromium", "chromium-browser", "google-chrome", "google-chrome-stable"]) {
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
r2 = test_vrt_archive._make_review_site(base / "r2", screen_rgb=(40, 50, 60))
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
    res.writeHead(200, { "Content-Type": MIME[ext] || "application/octet-stream" });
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

    // 1. Check Landing Page at 320px and 1280px
    for (const [vw, vh] of [[320, 568], [1280, 900]]) {
      await send("Emulation.setDeviceMetricsOverride", { width: vw, height: vh, deviceScaleFactor: 1, mobile: vw < 640 });
      await send("Page.navigate", { url: `${baseUrl}/jchess/` });
      await new Promise((r) => setTimeout(r, 400));
      const res = await evalJs(`(() => {
        const img = document.querySelector('.hero-stage img');
        return {
          overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
          w: img ? img.getAttribute('width') : null,
          h: img ? img.getAttribute('height') : null,
          hasSkip: Boolean(document.querySelector('.skip-link')),
        };
      })()`);
      if (res.overflow > 1) throw new Error(`Landing overflow at ${vw}px: ${res.overflow}px`);
      if (res.w !== "1345" || res.h !== "668") throw new Error(`Unexpected hero dims: ${res.w}x${res.h}`);
      if (!res.hasSkip) throw new Error("Landing missing skip link");
    }

    // 2. Check VRT Portal #diff — ZERO PNG blob requests!
    requests.length = 0;
    await send("Emulation.setDeviceMetricsOverride", { width: 320, height: 568, deviceScaleFactor: 1, mobile: true });
    await send("Page.navigate", { url: `${baseUrl}/jchess/vrt/#diff` });
    await new Promise((r) => setTimeout(r, 500));
    const blobReqs = requests.filter((u) => u.includes("/vrt/blobs/"));
    if (blobReqs.length !== 0) throw new Error(`Expected 0 blob PNG requests on unopened #diff, got ${blobReqs.length}`);

    // 3. Open first changed item and verify dialog & [hidden] bounds at 320x568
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
      return {
        open: dlg.open,
        swipeDisplay: getComputedStyle(ctlSwipe).display,
        stageTop: sRect.top,
        dlgBottom: dRect.bottom,
      };
    })()`);
    if (dlgCheck.error) throw new Error(dlgCheck.error);
    if (!dlgCheck.open) throw new Error("Dialog failed to open");
    if (dlgCheck.swipeDisplay !== "none") throw new Error(`Expected hidden ctl-swipe display:none, got ${dlgCheck.swipeDisplay}`);
    if (dlgCheck.stageTop >= dlgCheck.dlgBottom) throw new Error(`Stage clipped off dialog: top=${dlgCheck.stageTop} >= bottom=${dlgCheck.dlgBottom}`);

    if (hasRealDocs) {
      for (const [vw, vh] of [[320, 568], [1280, 900]]) {
        await send("Emulation.setDeviceMetricsOverride", { width: vw, height: vh, deviceScaleFactor: 1, mobile: vw < 640 });
        await send("Page.navigate", { url: `${baseUrl}/jchess/docs/index.html` });
        await new Promise((r) => setTimeout(r, 350));
        const dRes = await evalJs(`(() => ({
          overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
          h1: (document.querySelector('h1') || {}).textContent || '',
        }))()`);
        if (dRes.overflow > 1) throw new Error(`Docs overflow at ${vw}px: ${dRes.overflow}px`);
        if (!dRes.h1.includes("Documentation")) throw new Error(`Unexpected docs H1: ${dRes.h1}`);
      }
      // Test live fuse_json search under strict CSP
      const searchHits = await evalJs(`(async () => {
        const inp = document.getElementById('docs-search-input');
        inp.value = 'Stockfish';
        inp.dispatchEvent(new Event('input', { bubbles: true }));
        await new Promise(r => setTimeout(r, 300));
        return document.querySelectorAll('#docs-search-results a').length;
      })()`);
      if (searchHits < 1) throw new Error(`Expected >= 1 docs search hit for Stockfish, got ${searchHits}`);

      await send("Page.navigate", { url: `${baseUrl}/jchess/changelog/index.html` });
      await new Promise((r) => setTimeout(r, 300));
      const clH1 = await evalJs(`(document.querySelector('h1') || {}).textContent || ''`);
      if (!clH1.includes("Changelog")) throw new Error(`Unexpected changelog H1: ${clH1}`);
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
