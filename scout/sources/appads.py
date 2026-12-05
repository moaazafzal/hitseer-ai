"""app-ads.txt (IAB): public file every ad-monetised developer hosts on its website root.

The lines name the ad accounts allowed to sell the developer's inventory. Two lines matter for
publisher detection:
- MANAGERDOMAIN= / OWNERDOMAIN= variables (ads.txt 1.1) name the company that manages the inventory;
- DIRECT accounts shared with a publisher's own app-ads.txt mean the same ad account sells both.
"""
from __future__ import annotations

import hashlib
from urllib.parse import urlsplit

from ..http import Blocked, HttpError, NotFound, fetch

KNOWN_VARS = {"OWNERDOMAIN", "MANAGERDOMAIN", "CONTACT", "SUBDOMAIN", "INVENTORYPARTNERDOMAIN"}


def domain_of(url: str | None) -> str | None:
    if not url:
        return None
    if "://" not in url:
        url = "https://" + url
    host = (urlsplit(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host or None


def root_domain(host: str | None) -> str | None:
    """Registrable-ish domain: last two labels, or three for common two-part TLDs."""
    if not host:
        return None
    parts = host.split(".")
    if len(parts) >= 3 and parts[-2] in {"co", "com", "net", "org", "ac", "gov"} and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def parse(text: str) -> tuple[list[dict], dict]:
    lines: list[dict] = []
    variables: dict[str, list[str]] = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if "=" in line and "," not in line.split("=", 1)[0]:
            k, v = line.split("=", 1)
            k = k.strip().upper()
            if k in KNOWN_VARS:
                variables.setdefault(k, []).append(v.strip().lower())
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 3:
            continue
        rel = parts[2].upper()
        if rel not in ("DIRECT", "RESELLER"):
            continue
        lines.append({"system": parts[0].lower(), "account": parts[1].lower(), "rel": rel})
    return lines, variables


def fetch_domain(domain: str) -> dict:
    """Returns {http_status, lines, variables, sha256, error}. Tries https then http."""
    last_error = None
    for scheme in ("https", "http"):
        try:
            r = fetch(f"{scheme}://{domain}/app-ads.txt", "app_ads_txt")
        except NotFound:
            return {"http_status": 404, "lines": [], "variables": {}, "sha256": None, "error": "no app-ads.txt"}
        except Blocked as e:
            return {"http_status": None, "lines": [], "variables": {}, "sha256": None, "error": str(e)}
        except HttpError as e:
            last_error = str(e)
            continue
        text = r.text
        if "<html" in text[:500].lower():
            return {"http_status": r.status_code, "lines": [], "variables": {}, "sha256": None, "error": "html instead of app-ads.txt"}
        lines, variables = parse(text)
        return {"http_status": r.status_code, "lines": lines, "variables": variables,
                "sha256": hashlib.sha256(text.encode()).hexdigest(), "error": None}
    return {"http_status": None, "lines": [], "variables": {}, "sha256": None, "error": last_error}
