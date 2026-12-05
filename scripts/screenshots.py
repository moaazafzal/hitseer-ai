"""Log in and screenshot every page (light + dark) with the installed Google Chrome.

Usage: .venv/bin/python scripts/screenshots.py OUT_DIR [--base http://127.0.0.1:8710] [--dark] [--pages /,/radar]
Reads the admin password from data/admin-password.txt unless SCOUT_E2E_PASSWORD is set.
Prints console errors and failed API calls per page.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
PAGES = ["/", "/radar", "/new", "/updates", "/charts", "/movers", "/showcase", "/search", "/apps/201", "/studios", "/publishers",
         "/publishers/voodoo", "/transfers", "/pulse", "/opportunities", "/tags", "/steam", "/ads", "/xray", "/xray/1", "/ai", "/ideas",
         "/ideas/1", "/lists", "/saved", "/alerts", "/compare?ids=201,1", "/health", "/settings"]


def password() -> str:
    if os.getenv("SCOUT_E2E_PASSWORD"):
        return os.environ["SCOUT_E2E_PASSWORD"]
    return re.search(r"password: (\S+)", (ROOT / "data/admin-password.txt").read_text()).group(1)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--base", default="http://127.0.0.1:8710")
    ap.add_argument("--dark", action="store_true")
    ap.add_argument("--pages", default="")
    ap.add_argument("--width", type=int, default=1440)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    pages = [p for p in a.pages.split(",") if p] or PAGES
    problems = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        ctx = browser.new_context(viewport={"width": a.width, "height": 1000}, color_scheme="dark" if a.dark else "light")
        page = ctx.new_page()
        page.goto(a.base + "/")
        page.fill("input[autocomplete=username]", "admin")
        page.fill("input[type=password]", password())
        page.click("button[type=submit]")
        page.wait_for_selector("text=Overview", timeout=20000)
        page.evaluate(f"localStorage.setItem('scout-theme', '{'dark' if a.dark else 'light'}')")
        errors: list[str] = []
        # third-party images (store CDNs, expired ad previews) may 404/403; API failures are caught by the response hook
        page.on("console", lambda m: errors.append(f"console {m.type}: {m.text[:200]}") if m.type == "error" and "Failed to load resource" not in m.text else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {str(e)[:200]}"))
        page.on("response", lambda r: errors.append(f"HTTP {r.status} {r.url[:120]}") if r.status >= 400 and "/api/" in r.url else None)
        for path in pages:
            errors.clear()
            page.goto(a.base + path, wait_until="networkidle")
            page.wait_for_timeout(600)
            name = (path.strip("/") or "overview").replace("/", "_").replace("?", "_").replace("=", "-").replace(",", "-")
            page.screenshot(path=str(out / f"{name}{'-dark' if a.dark else ''}.png"), full_page=False)
            crash = page.locator("text=Something went wrong").count()
            status = "OK" if not errors and not crash else "PROBLEM"
            problems += status != "OK"
            print(f"{status:8} {path:24} {'; '.join(errors)[:300]}", flush=True)
        browser.close()
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
