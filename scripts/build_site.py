"""Build a self-contained static demo site from a captured real run.

Usage (after you have run one real episode and saved it):
    python scripts/build_site.py

It reads data/demo_report.json (written by POST /api/save_demo/<sim_id>),
copies the UI assets into ./site with root-relative paths, embeds the captured
CFG image, and writes site/demo_report.json. Deploy the ./site folder to any
static host (Vercel / Netlify / GitHub Pages).
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "ui" / "static"
DEMO = ROOT / "data" / "demo_report.json"
SITE = ROOT / "site"


def main() -> int:
    if not DEMO.is_file():
        print(f"[!] {DEMO} not found. Run one real episode, then "
              f"POST /api/save_demo/<sim_id> to create it.")
        return 1

    SITE.mkdir(exist_ok=True)
    snapshot = json.loads(DEMO.read_text(encoding="utf-8"))

    # Copy the captured CFG image (if any) and rewrite its path to be relative.
    result = snapshot.get("result", {})
    graph_url = result.get("graph_url")
    if graph_url and graph_url.startswith("/static/"):
        name = graph_url.split("/static/", 1)[1]
        src = STATIC / name
        if src.is_file():
            shutil.copy2(src, SITE / name)
            result["graph_url"] = name  # relative on the static host
        else:
            result["graph_url"] = None
    (SITE / "demo_report.json").write_text(json.dumps(snapshot, indent=2), encoding="utf-8")

    # Copy CSS/JS as-is.
    for asset in ("style.css", "app.js", "chart.umd.min.js"):
        if (STATIC / asset).is_file():
            shutil.copy2(STATIC / asset, SITE / asset)

    # index.html with root-relative asset paths (no FastAPI /static prefix).
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    html = html.replace('href="/static/', 'href="').replace('src="/static/', 'src="')
    (SITE / "index.html").write_text(html, encoding="utf-8")

    print(f"[+] Built static demo site at {SITE}")
    print("    Deploy it with:  (Vercel)  npx vercel deploy site --prod")
    print("                     (Netlify) npx netlify deploy --dir site --prod")
    print("                     (GitHub)  push the 'site' folder to a gh-pages branch")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
