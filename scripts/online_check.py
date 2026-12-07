"""Page check for the online version (Docs/CLOUD.md) in headless Chrome, served like Firebase Hosting does.

    (cd web && npm run build:static)
    .venv/bin/python -m scout export-static /tmp/site-data
    .venv/bin/python scripts/online_check.py web/dist-static /tmp/site-data [/tmp/shots]
    .venv/bin/python scripts/online_check.py https://hitseer-ai.web.app [/tmp/shots]      # the live site
    ONLY=/apps/ .venv/bin/python scripts/online_check.py ...                              # only pages with this in their address

Every page at 320, 390, 820 and 1280 px: no script errors, no error boxes, no spinner left, nothing wider than the
screen (wide tables scroll inside their card), no text that runs out of its card. Also the icons, the app manifest and
the share picture. Exit code 1 on problems.
"""
from __future__ import annotations

import gzip
import http.server
import json
import os
import re
import socket
import sys
import threading
import urllib.request
from pathlib import Path
from typing import Any, Callable

from playwright.sync_api import sync_playwright


WIDTHS = (320, 390, 820, 1280)
# Texts that end to the right of their card, unless something around them scrolls or cuts them off on purpose.
TEXT_OUT = """() => {
  const out = new Set();
  for (const card of document.querySelectorAll("main .rounded-xl")) {
    const right = card.getBoundingClientRect().right + 1, texts = document.createTreeWalker(card, NodeFilter.SHOW_TEXT);
    while (texts.nextNode()) {
      const text = texts.currentNode, range = document.createRange();
      range.selectNodeContents(text);
      if (!text.data.trim() || range.getBoundingClientRect().right <= right) continue;
      let e = text.parentElement;
      while (e !== card && getComputedStyle(e).overflowX === "visible") e = e.parentElement;
      if (e === card && getComputedStyle(card).overflowX === "visible") out.add(text.data.trim().slice(0, 60));
    }
  }
  return [...out].slice(0, 5);
}"""


def serve(site: Path, data: Path) -> str:
    """Files first, then index.html for every other path (the SPA rewrite in deploy/cloud/firebase.json)."""

    class Handler(http.server.SimpleHTTPRequestHandler):
        def translate_path(self, path: str) -> str:
            path = path.split("?")[0]
            if path.startswith("/data/"):
                return str(data / path[len("/data/"):])
            return str(site / path.lstrip("/"))

        def send_head(self):
            if not os.path.isfile(self.translate_path(self.path)):
                self.path = "/index.html"
            return super().send_head()

        def log_message(self, *a):
            pass

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{port}"


def pages(load: Callable[[str], Any]) -> list[str]:
    apps = load("apps.json")
    rows = [dict(zip(apps["fields"], r)) for r in apps["rows"]]
    ios = next((r for r in rows if r["platform"] == "ios" and r["best_rank"]), rows[0])
    android = next((r for r in rows if r["platform"] == "android"), rows[0])
    pubs = load("publishers.json")
    xray = load("xray.json")["items"]
    ideas = load("ideas.json")
    ads = load("ads.json")
    ad = dict(zip(ads["fields"], ads["rows"][0])) if ads["rows"] else None
    google = load("google-ads.json")
    companies = [dict(zip(google["fields"], r)) for r in google["rows"]]
    studio = next((c for c in companies if c["games"]), None)
    out = ["/", "/radar", "/new", "/new?days=upcoming", "/updates", "/charts", "/charts?platform=steam", "/movers",
           "/movers?days=6h", "/movers?tab=installs", "/showcase", "/search", "/search?q=puzzle", f"/apps/{ios['id']}",
           f"/apps/{android['id']}", f"/apps/{ios['platform']}/{ios['store_id']}", f"/compare?ids={ios['id']},{android['id']}",
           f"/compare?ids={','.join(str(r['id']) for r in rows[:4])}",
           "/studios", f"/studios/{ios['developer_id']}", "/publishers", "/transfers", "/pulse", "/opportunities",
           "/tags", "/steam", "/ads", "/xray", "/ideas", "/health", "/ai", "/lists", "/saved", "/alerts", "/settings"]
    out += [f"/apps/{ios['id']}?tab={t}" for t in ("history", "timeline", "reviews", "similar", "ads", "xray")]
    out += [f"/apps/{ad['app_id']}?tab=ads", f"/ads?app_id={ad['app_id']}&sort=newest", f"/ads?ad={ad['id']}"] if ad else []
    out += ["/ads?sort=growth&status=active", "/ads?q=no%20such%20game"]
    out += ["/ads/google", "/ads/google?sort=new&linked=true", "/ads/google?sort=started&days=90&country=DE"]
    out += [f"/ads/google/{companies[0]['id']}"] if companies else []
    out += [f"/ads/google/{studio['id']}", f"/studios/{studio['studios'][0]['id']}", f"/apps/{studio['games'][0]}?tab=ads"] if studio else []
    out += [f"/publishers/{pubs[0]['slug']}"] if pubs else []
    out += [f"/xray/{xray[0]['id']}"] if xray else []
    out += [f"/ideas/{ideas[0]['id']}"] if ideas else []
    return out


def head_files(base: str) -> list[str]:
    """Icons, manifest and share picture: a missing file is answered with index.html and status 200 (the SPA rewrite)."""
    def get(path: str) -> bytes:
        with urllib.request.urlopen(base + path, timeout=60) as r:
            return r.read()

    html = get("/").decode()
    paths = re.findall(r'<link rel="(?:icon|apple-touch-icon|manifest)" href="(/[^"]+)"', html)
    paths += re.findall(r'<meta property="og:image" content="https://[^/"]+(/[^"]+)"', html)
    if "/site.webmanifest" in paths and not get("/site.webmanifest").startswith(b"<"):
        paths += [i["src"] for i in json.loads(get("/site.webmanifest"))["icons"]]
    bad = [p for p in paths if get(p)[:9].lower() == b"<!doctype"]
    return [f"missing: {p}" for p in bad] if len(paths) >= 8 else [f"only {len(paths)} icon files named in the page head"]


def main() -> int:
    if sys.argv[1].startswith("http"):  # a deployed site: read its data over HTTP
        base, rest = sys.argv[1].rstrip("/"), sys.argv[2:]

        def load(rel: str) -> Any:
            # compressed: the free plan serves 360 MB a day, and the app index alone has 20 MB
            with urllib.request.urlopen(urllib.request.Request(f"{base}/data/{rel}", headers={"Accept-Encoding": "gzip"}), timeout=60) as r:
                body = r.read()
                return json.loads(gzip.decompress(body) if r.headers.get("Content-Encoding") == "gzip" else body)
    else:
        site, data, rest = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:]
        base = serve(site, data)

        def load(rel: str) -> Any:
            return json.loads((data / rel).read_text())
    shots = Path(rest[0]) if rest else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    paths = [p for p in pages(load) if os.environ.get("ONLY", "") in p]
    problems: list[Any] = head_files(base)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        for width in WIDTHS:
            page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
            errs: list[str] = []
            page.on("pageerror", lambda e: errs.append(f"page error: {e}"))
            page.on("console", lambda m: errs.append(f"console: {m.text}")
                    if m.type == "error" and "Failed to load resource" not in m.text else None)
            for path in paths:
                errs.clear()
                page.goto(base + path, wait_until="networkidle")
                page.wait_for_timeout(300)
                for _ in range(40):  # a busy computer needs longer for the large files
                    if not page.locator(".animate-spin").count():
                        break
                    page.wait_for_timeout(500)
                boxes = [t for t in page.locator("div.text-bad").all_inner_texts() if t.strip()]
                spinning = page.locator(".animate-spin").count()
                wide = page.evaluate("Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) - window.innerWidth")
                texts = page.evaluate(TEXT_OUT)
                if errs or boxes or spinning or wide > 1 or texts or not page.locator("main").count():
                    problems.append({"width": width, "page": path, "errors": errs[:3], "boxes": boxes[:3], "spinner": spinning,
                                     "too_wide_px": wide, "text_out_of_card": texts})
                if shots:
                    name = path.strip("/").replace("/", "_").replace("?", "_").replace("=", "-") or "home"
                    page.screenshot(path=str(shots / f"{width}-{name}.png"))
            page.context.close()
        browser.close()
    print(json.dumps(problems, indent=1) if problems else f"all pages fine at {', '.join(map(str, WIDTHS))} px ({len(paths)} pages)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
