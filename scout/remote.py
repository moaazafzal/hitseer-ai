"""Remote access: keep the Firebase launcher page pointed at the Cloudflare tunnel of this Mac.

The app keeps running on the Mac (database, worker, X-Ray, AI). `cloudflared` opens a quick tunnel from a random
https://<words>.trycloudflare.com address to 127.0.0.1:8710 and reports that hostname on its metrics server
(`/quicktunnel`). The hostname changes whenever cloudflared restarts, so the `remote_publish` job compares it with
the last published one and, when it changed, writes `endpoint.json` next to the launcher page and runs
`firebase deploy --only hosting`. The launcher (deploy/firebase/public/index.html, served at
https://<project>.web.app) reads endpoint.json, checks /api/healthz through the tunnel and forwards the visitor.

Firebase only serves the static launcher (free Spark plan, no billing account). See Docs/REMOTE_ACCESS.md.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from . import config, db

SITE_SRC = config.ROOT / "deploy" / "firebase"
KV_KEY = "remote_endpoint"
NOT_ANSWERING = "the tunnel does not answer yet; next run retries"


def site_dir() -> Path:
    return config.DATA_DIR / "firebase"


def tunnel_hostname() -> str | None:
    """The quick-tunnel hostname cloudflared reports, or None when cloudflared is not running."""
    try:
        r = httpx.get(f"http://{config.TUNNEL_METRICS}/quicktunnel", timeout=5)
        r.raise_for_status()
        host = str((r.json() or {}).get("hostname") or "").strip().lower()
    except (httpx.HTTPError, ValueError):
        return None
    # Only a plain hostname is accepted: it ends up in a URL on a public page.
    if not host or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-." for c in host):
        return None
    return host


def tunnel_alive(url: str) -> bool:
    try:
        r = httpx.get(f"{url}/api/healthz", timeout=15)
        return r.status_code == 200 and r.json().get("ok") is True
    except (httpx.HTTPError, ValueError):
        return False


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def build_site(url: str | None, published_at: str | None = None) -> Path:
    """Copy the launcher into data/firebase, fill in the product name and write endpoint.json (none without an
    address: the page then says the Mac has not published one yet)."""
    out = site_dir()
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(SITE_SRC, out)
    index = out / "public" / "index.html"
    index.write_text(index.read_text().replace("{{BRAND}}", config.BRAND))
    if url:
        endpoint = {"url": url, "name": config.BRAND, "published_at": published_at or _now()}
        (out / "public" / "endpoint.json").write_text(json.dumps(endpoint) + "\n")
    (out / ".firebaserc").write_text(json.dumps({"projects": {"default": config.FIREBASE_PROJECT}}) + "\n")
    return out


def deploy(site: Path) -> None:
    cmd = [config.FIREBASE_BIN, "deploy", "--only", "hosting", "--project", config.FIREBASE_PROJECT, "--non-interactive"]
    if config.FIREBASE_ACCOUNT:
        cmd += ["--account", config.FIREBASE_ACCOUNT]
    r = subprocess.run(cmd, cwd=site, capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise RuntimeError(((r.stderr or "") + (r.stdout or "")).strip()[-600:] or "firebase deploy failed")


def last_published() -> dict:
    return db.val("SELECT value FROM kv WHERE key=%s", (KV_KEY,)) or {}


def deploy_page() -> dict:
    """Deploy the launcher page itself (first setup, or after changing it), keeping the last published address."""
    if not config.FIREBASE_PROJECT:
        return {"skipped": True, "reason": "SCOUT_FIREBASE_PROJECT is not set"}
    last = last_published()
    deploy(build_site(last.get("url"), last.get("published_at")))
    return {"url": last.get("url"), "site": f"https://{config.FIREBASE_PROJECT}.web.app"}


def publish(force: bool = False) -> dict:
    """Publish the current tunnel address when it changed (or always with force). Returns job stats."""
    if not config.REMOTE_ENABLED:
        return {"skipped": True, "reason": "remote access is off (SCOUT_REMOTE_ENABLED)"}
    if not config.FIREBASE_PROJECT:
        return {"skipped": True, "reason": "SCOUT_FIREBASE_PROJECT is not set"}
    host = tunnel_hostname()
    if not host:
        return {"skipped": True, "reason": f"no tunnel: cloudflared does not answer on {config.TUNNEL_METRICS} "
                                           "(scripts/remote.sh start)"}
    url = f"https://{host}"
    if not force and last_published().get("url") == url:
        return {"url": url, "published": False}
    if not tunnel_alive(url):
        return {"url": url, "published": False, "errors": [NOT_ANSWERING]}
    try:
        site = build_site(url)
        deploy(site)
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        return {"url": url, "published": False, "errors": [f"firebase deploy: {e}"]}
    value = {"url": url, "published_at": json.loads((site / "public" / "endpoint.json").read_text())["published_at"],
             "site": f"https://{config.FIREBASE_PROJECT}.web.app"}
    db.x("""INSERT INTO kv(key, value, updated_at) VALUES (%s, %s, now())
            ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()""", (KV_KEY, db.j(value)))
    return {"url": url, "published": True, "site": value["site"]}


def publish_now(wait_s: float = 120, every_s: float = 10) -> dict:
    """Publish the current address right away (scripts/remote.sh start and publish). A new quick-tunnel address can
    take up to a minute or two to answer, so this retries for wait_s instead of leaving it to the next job run."""
    deadline = time.monotonic() + wait_s
    while True:
        result = publish(force=True)
        if result.get("errors") != [NOT_ANSWERING] or time.monotonic() >= deadline:
            return result
        time.sleep(every_s)
