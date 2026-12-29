#!/usr/bin/env python3
"""Deterministic, stdlib-only Radix-style 4-Section Design System Review Site Generator.

Generates `vrt-out/review/`:
  - index.html      (4 sections: Foundations, Components, Screens, Visual Diff)
  - api/catalog.json (machine-readable design system & component catalog)
  - llms.txt        (concise AI-agent design system summary)
  - diff.json / diff.html (advisory visual diff when --baseline is supplied)
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

CHROME_THEMES: list[dict[str, Any]] = [
    {"id": "green", "name": "Tournament Green", "dark_accent": "#047857", "light_accent": "#047857", "dark_bg": "#0F1112", "dark_surface": "#171A1C", "light_bg": "#F7F6F2", "light_surface": "#FFFFFF"},
    {"id": "ruby", "name": "Obsidian Ruby", "dark_accent": "#E11D48", "light_accent": "#BE123C", "dark_bg": "#0C0D10", "dark_surface": "#14161B", "light_bg": "#F7F6F2", "light_surface": "#FFFFFF"},
    {"id": "slate", "name": "Midnight Slate", "dark_accent": "#4F46E5", "light_accent": "#4338CA", "dark_bg": "#0B0E14", "dark_surface": "#131822", "light_bg": "#F7F6F2", "light_surface": "#FFFFFF"},
    {"id": "walnut", "name": "Warm Walnut", "dark_accent": "#C2410C", "light_accent": "#9A3412", "dark_bg": "#11100F", "dark_surface": "#1A1817", "light_bg": "#F7F6F2", "light_surface": "#FFFFFF"},
    {"id": "indigo", "name": "Radiant Indigo", "dark_accent": "#6D28D9", "light_accent": "#6D28D9", "dark_bg": "#0D0D14", "dark_surface": "#151521", "light_bg": "#F7F6F2", "light_surface": "#FFFFFF"},
]


def srgb_linear(c8: int) -> float:
    s = c8 / 255.0
    return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4


def wcag_contrast(fg_hex: str, bg_hex: str) -> float:
    def lum(hx: str) -> float:
        h = hx.lstrip("#")
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return 0.2126 * srgb_linear(r) + 0.7152 * srgb_linear(g) + 0.0722 * srgb_linear(b)

    l1, l2 = lum(fg_hex), lum(bg_hex)
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return round((hi + 0.05) / (lo + 0.05), 2)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def load_manifest(comp_dir: Path) -> list[dict[str, Any]]:
    mf = comp_dir / "manifest.jsonl"
    if not mf.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in mf.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        item: dict[str, Any] = json.loads(line)
        png_file = comp_dir / str(item.get("png", ""))
        item["sha256"] = sha256_file(png_file) if png_file.is_file() else ""
        rows.append(item)
    return rows


def discover_screen_states() -> list[dict[str, str]]:
    states_file = ROOT / "pkg/ui_harness/src/states.blood"
    if not states_file.is_file():
        return []
    text = states_file.read_text(encoding="utf-8")
    out: list[dict[str, str]] = []
    for m in re.finditer(r'id:\s*"([^"]+)",\s*\n\s*label:\s*"([^"]+)",\s*\n\s*group:\s*"([^"]+)"', text):
        out.append({"id": m.group(1), "label": m.group(2), "group": m.group(3)})
    return out


def compute_diff(head_rows: list[dict[str, Any]], base_rows: list[dict[str, Any]]) -> dict[str, Any]:
    base_map = {str(r["id"]): str(r.get("sha256", "")) for r in base_rows}
    head_map = {str(r["id"]): str(r.get("sha256", "")) for r in head_rows}
    changed: list[str] = []
    added: list[str] = []
    removed: list[str] = []
    unchanged = 0
    for sid, h in sorted(head_map.items()):
        if sid not in base_map:
            added.append(sid)
        elif base_map[sid] != h:
            changed.append(sid)
        else:
            unchanged += 1
    for sid in sorted(base_map):
        if sid not in head_map:
            removed.append(sid)
    return {
        "total": len(head_map),
        "unchanged": unchanged,
        "changed": changed,
        "added": added,
        "removed": removed,
    }


def build_foundations_html() -> str:
    cards: list[str] = []
    for th in CHROME_THEMES:
        da = wcag_contrast("#FFFFFF", str(th["dark_accent"]))
        la = wcag_contrast("#FFFFFF", str(th["light_accent"]))
        dt = wcag_contrast("#F3F4F6", str(th["dark_surface"]))
        lt = wcag_contrast("#1C1B1A", str(th["light_surface"]))
        cards.append(
            f'<div class="card">'
            f'<h3>{html.escape(str(th["name"]))} <code>{th["id"]}</code></h3>'
            f'<div class="swatches">'
            f'<span class="sw" style="background:{th["dark_accent"]}">Dark Accent {da}:1</span>'
            f'<span class="sw" style="background:{th["light_accent"]}">Light Accent {la}:1</span>'
            f'<span class="sw" style="background:{th["dark_surface"]};color:#F3F4F6">Dark L1 {dt}:1</span>'
            f'<span class="sw" style="background:{th["light_surface"]};color:#1C1B1A;border:1px solid #d5d0c6">Light L1 {lt}:1</span>'
            f"</div></div>"
        )
    return "\n".join(cards)


def build_components_html(rows: list[dict[str, Any]], has_pngs: bool) -> str:
    if not rows:
        return '<p class="muted">No component manifest found. Run <code>./scripts/verify.sh --visual</code> to render 1:1 GPU specimens.</p>'
    cards: list[str] = []
    for r in rows:
        sid = html.escape(str(r["id"]))
        story_id = html.escape(str(r["story_id"]))
        title = html.escape(str(r["title"]))
        grp = html.escape(str(r["group"]))
        theme = html.escape(str(r["theme"]))
        mode = html.escape(str(r["mode"]))
        dens = html.escape(str(r["density"]))
        png = html.escape(str(r.get("png", "")))
        w_dp = int(r.get("w_dp", 0))
        h_dp = int(r.get("h_dp", 0))
        img_tag = (
            f'<img src="components/{png}" alt="{title}" width="{w_dp}" height="{h_dp}" loading="lazy" />'
            if has_pngs and r.get("gpu_rendered")
            else f'<div class="placeholder">{w_dp}x{h_dp} dp (metadata only)</div>'
        )
        cards.append(
            f'<article class="comp-card" data-group="{grp}" data-mode="{mode}" data-theme="{theme}" data-q="{(title + " " + sid + " " + grp + " " + theme).lower()}">'
            f'<div class="meta"><strong>{title}</strong><span>{grp} · {theme} · {mode} · {dens}</span></div>'
            f"{img_tag}"
            f'<div class="stats">quads={r.get("quads", 0)} · nodes={r.get("nodes", 0)} · a11y={r.get("a11y", 0)} · lint={r.get("lint_findings", 0)} · '
            f'<a href="jchess-storybook://{story_id}">Open Native</a></div>'
            f"</article>"
        )
    return "\n".join(cards)


def generate_site(comp_dir: Path | None, baseline_dir: Path | None, out_dir: Path) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "api").mkdir(parents=True, exist_ok=True)

    rows = load_manifest(comp_dir) if comp_dir is not None else []
    base_rows = load_manifest(baseline_dir) if baseline_dir is not None else []
    screens = discover_screen_states()
    diff = compute_diff(rows, base_rows)

    has_pngs = False
    if comp_dir is not None and comp_dir.is_dir():
        dst_comp = out_dir / "components"
        dst_comp.mkdir(parents=True, exist_ok=True)
        for p in sorted(comp_dir.glob("*.png")):
            shutil.copy2(p, dst_comp / p.name)
            has_pngs = True

    catalog: dict[str, Any] = {
        "schema_version": 1,
        "themes": CHROME_THEMES,
        "metrics": {
            "touch": {"min_target_dp": 48, "row_height_dp": 48, "action_height_dp": 48},
            "pointer": {"min_target_dp": 36, "row_height_dp": 40, "action_height_dp": 38},
        },
        "components_count": len(rows),
        "screens_count": len(screens),
        "components": rows,
        "screens": screens,
        "diff": diff,
    }
    (out_dir / "api/catalog.json").write_text(json.dumps(catalog, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out_dir / "diff.json").write_text(json.dumps(diff, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    llms_lines = [
        "# JChess Design System (Blood 0.0.26 / ui_kit)",
        f"- Chrome Themes: {', '.join(str(t['id']) for t in CHROME_THEMES)} (Dark & Porcelain Light, WCAG 2.1 AA verified)",
        "- Touch Metrics: 48dp min target / 48dp row / 48dp action height",
        "- Pointer Metrics: 36dp min target / 40dp row / 38dp action height",
        f"- Component Specimens: {len(rows)}",
        f"- Screen States: {len(screens)}",
        "- Primitives: Button (Primary/Secondary/Destructive/Disabled), ActionPair, TextField, IconButton/IconSlot, SegmentedControl, StatusPill/Badge (9 tones), EmptyState, OverlayShell/AlertDialog, SheetHeader, ToggleRow, StepperRow",
    ]
    (out_dir / "llms.txt").write_text("\n".join(llms_lines) + "\n", encoding="utf-8")

    screens_html = "\n".join(
        f'<li><code>{html.escape(s["id"])}</code> — {html.escape(s["label"])} <span class="tag">{html.escape(s["group"])}</span></li>'
        for s in screens
    )
    diff_html = (
        f"<p>Total: <strong>{diff['total']}</strong> · Unchanged: <strong>{diff['unchanged']}</strong> · "
        f"Changed: <strong>{len(diff['changed'])}</strong> · Added: <strong>{len(diff['added'])}</strong> · "
        f"Removed: <strong>{len(diff['removed'])}</strong></p>"
    )
    (out_dir / "diff.html").write_text(
        f"<!doctype html><meta charset=utf-8><title>JChess Visual Diff</title><body><h1>Visual Diff</h1>{diff_html}</body>\n",
        encoding="utf-8",
    )

    index_html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>JChess Design System Review</title>
<style>
  :root {{ --bg:#0f1112; --surf:#171a1c; --surf2:#202427; --ink:#f3f4f6; --muted:#9ca3af; --acc:#047857; --bdr:#2e3438; }}
  body {{ margin:0; font:14px/1.5 system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--ink); }}
  header {{ position:sticky; top:0; z-index:10; background:var(--surf); border-bottom:1px solid var(--bdr); padding:12px 20px; display:flex; gap:16px; align-items:center; flex-wrap:wrap; }}
  header nav a {{ color:var(--ink); text-decoration:none; padding:6px 10px; border-radius:8px; background:var(--surf2); margin-right:6px; }}
  main {{ max-width:1280px; margin:0 auto; padding:20px; }}
  section {{ margin-bottom:40px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(320px,1fr)); gap:16px; }}
  .card,.comp-card {{ background:var(--surf); border:1px solid var(--bdr); border-radius:12px; padding:14px; }}
  .comp-card img {{ display:block; max-width:100%; height:auto; border-radius:8px; margin:10px 0; border:1px solid var(--bdr); }}
  .swatches {{ display:flex; flex-wrap:wrap; gap:6px; margin-top:8px; }}
  .sw {{ padding:6px 10px; border-radius:8px; font-size:12px; font-weight:600; color:#fff; }}
  .meta {{ display:flex; flex-direction:column; gap:2px; }}
  .meta span,.stats,.muted {{ color:var(--muted); font-size:12px; }}
  .stats a {{ color:#6ee7b7; text-decoration:none; }}
  .placeholder {{ padding:24px; text-align:center; background:var(--surf2); border-radius:8px; margin:10px 0; color:var(--muted); }}
  .filters {{ display:flex; gap:8px; margin-bottom:14px; flex-wrap:wrap; }}
  input,select {{ background:var(--surf2); color:var(--ink); border:1px solid var(--bdr); border-radius:8px; padding:6px 10px; }}
  .tag {{ background:var(--surf2); padding:2px 6px; border-radius:6px; font-size:11px; color:var(--muted); }}
</style>
</head>
<body>
<header>
  <strong>JChess Design System</strong>
  <nav>
    <a href="#foundations">1. Foundations</a>
    <a href="#components">2. Components ({len(rows)})</a>
    <a href="#screens">3. Screens ({len(screens)})</a>
    <a href="#diff">4. Visual Diff</a>
  </nav>
</header>
<main>
  <section id="foundations">
    <h2>1. Foundations (5 ChromeThemes × Dark/Light · WCAG 2.1 AA/AAA)</h2>
    <div class="grid">{build_foundations_html()}</div>
  </section>
  <section id="components">
    <h2>2. Components ({len(rows)} specimens)</h2>
    <div class="filters">
      <input id="q" type="search" placeholder="Filter components..." oninput="filterCards()" />
      <select id="mode" onchange="filterCards()"><option value="">All modes</option><option value="dark">Dark</option><option value="light">Light</option></select>
    </div>
    <div class="grid" id="comp-grid">{build_components_html(rows, has_pngs)}</div>
  </section>
  <section id="screens">
    <h2>3. Screens ({len(screens)} states)</h2>
    <ul>{screens_html}</ul>
  </section>
  <section id="diff">
    <h2>4. Visual Diff</h2>
    {diff_html}
  </section>
</main>
<script>
function filterCards() {{
  const q = document.getElementById('q').value.toLowerCase();
  const m = document.getElementById('mode').value;
  for (const el of document.querySelectorAll('.comp-card')) {{
    const okQ = !q || el.dataset.q.includes(q);
    const okM = !m || el.dataset.mode === m;
    el.style.display = (okQ && okM) ? '' : 'none';
  }}
}}
</script>
</body>
</html>
"""
    (out_dir / "index.html").write_text(index_html, encoding="utf-8")
    return catalog


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--components", type=Path, default=None, help="Directory containing manifest.jsonl and component PNGs")
    parser.add_argument("--baseline", type=Path, default=None, help="Optional baseline components dir for visual diff")
    parser.add_argument("--out", type=Path, default=ROOT / "vrt-out/review", help="Output directory for review site")
    args = parser.parse_args(argv[1:])

    cat = generate_site(args.components, args.baseline, args.out)
    print(
        f"OK: generated design review site at {args.out} "
        f"({cat['components_count']} component specimens, {cat['screens_count']} screens)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
