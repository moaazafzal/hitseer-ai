"""Google Play sources: public HTML pages that robots.txt allows.

Allowed and used: /store/apps/details, /store/apps/dev, /store/apps/developer, /store/apps/category/*, /store/games.
Never used (robots.txt disallows them, and Google's terms forbid automated access against robots.txt):
/store/search, /store/getreviews, /_/ (the batchexecute RPC that scraper libraries use for search, reviews,
top-chart lists and similar-app lists). Consequence: no Play top-chart lists; we rank Android games by
our own daily install gains instead (see analysis/movers).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from urllib.parse import unquote_plus

from google_play_scraper.constants.element import ElementSpec, ElementSpecs
from google_play_scraper.features.app import parse_dom

from ..analysis.companies import company
from ..http import fetch

# "About the developer" on the page: the name that Google verified. The library does not read it.
ElementSpecs.Detail["developerLegalName"] = ElementSpec(5, [1, 2, 69, 4, 0])

BASE = "https://play.google.com"
_PKG = re.compile(r"/store/apps/details\?id=([A-Za-z0-9_][A-Za-z0-9_.]*)")
_DEV = re.compile(r"/store/apps/(dev|developer)\?id=([^\"&'<>\s]+)")


def _date(text: str | None) -> date | None:
    if not text:
        return None
    for fmt in ("%b %d, %Y", "%d %b %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def packages_in(html: str, exclude: str | None = None) -> list[str]:
    seen: list[str] = []
    for p in _PKG.findall(html):
        if p != exclude and p not in seen:
            seen.append(p)
    return seen


def details(package: str, gl: str = "us", hl: str = "en") -> dict:
    """Full listing. Raises http.NotFound when the app is not (or no longer) on Play."""
    url = f"{BASE}/store/apps/details"
    r = fetch(url, "play_web", params={"id": package, "hl": hl, "gl": gl})
    html = r.text
    d = parse_dom(dom=html, app_id=package, url=f"{url}?id={package}")
    if not d.get("title"):
        raise ValueError(f"Play page for {package} did not parse (layout change?)")
    genre_id = d.get("genreId") or ""
    cats = [c.get("name") for c in d.get("categories") or [] if c.get("name")]
    updated = d.get("updated")
    version = d.get("version")
    if version and version.lower().startswith("varies"):
        version = None
    dev_id = d.get("developerId")
    dev_numeric = None
    for kind, val in _DEV.findall(html):
        if kind == "dev":
            dev_numeric = val
            break
    legal = d.get("developerLegalName")
    extra = {"numeric_id": dev_numeric, "legal_name": legal if isinstance(legal, str) and company(legal)[1] else None}  # no private people
    return {
        "platform": "android",
        "store_id": package,
        "bundle_id": package,
        "title": d.get("title") or package,
        "developer": {
            "store_dev_id": dev_id or (d.get("developer") or "unknown"),
            "name": d.get("developer") or "Unknown",
            "website": d.get("developerWebsite"),
            "email": d.get("developerEmail"),
            "address": d.get("developerAddress"),
            "privacy_url": d.get("privacyPolicy"),
            "extra": {k: v for k, v in extra.items() if v},
        },
        "is_game": genre_id.startswith("GAME"),
        "genre": d.get("genre"),
        "genre_id": genre_id or None,
        "genres": [d.get("genre")] if d.get("genre") else [],
        "store_tags": [c for c in cats if c != d.get("genre")],
        "price": d.get("price"),
        "currency": d.get("currency"),
        "is_free": d.get("free"),
        "has_iap": d.get("offersIAP"),
        "iap_range": d.get("inAppProductPrice"),
        "has_ads": d.get("containsAds"),
        "content_rating": d.get("contentRating"),
        "released_at": _date(d.get("released")),
        "store_updated_at": datetime.fromtimestamp(updated, tz=timezone.utc) if updated else None,
        "version": version,
        "summary": d.get("summary"),
        "description": d.get("description"),
        "icon_url": d.get("icon"),
        "header_url": d.get("headerImage"),
        "screenshots": (d.get("screenshots") or [])[:12],
        "video_url": d.get("video"),
        "store_url": f"{BASE}/store/apps/details?id={package}",
        "rating": d.get("score"),
        "rating_count": d.get("ratings"),
        "review_count": d.get("reviews"),
        "histogram": [int(x or 0) for x in d["histogram"]] if d.get("histogram") and any(d.get("histogram")) else None,
        "installs_min": d.get("minInstalls"),
        "installs_exact": d.get("realInstalls"),
        "installs_label": d.get("installs"),
        "reviews": d.get("comments") or [],
        "related": packages_in(html, exclude=package),
        "full": True,
        "source": "play_details",
    }


def list_page(path: str, gl: str = "us", hl: str = "en", params: dict | None = None) -> list[str]:
    p = {"hl": hl, "gl": gl}
    p.update(params or {})
    r = fetch(BASE + path, "play_web", params=p)
    return packages_in(r.text)


def category(cat: str, gl: str = "us") -> list[str]:
    return list_page(f"/store/apps/category/{cat}", gl)


def games_home(gl: str = "us") -> list[str]:
    return list_page("/store/games", gl)


def developer(dev_id: str, gl: str = "us") -> list[str]:
    if dev_id.isdigit():
        return list_page("/store/apps/dev", gl, params={"id": dev_id})
    return list_page("/store/apps/developer", gl, params={"id": unquote_plus(dev_id)})  # stored as in the link: The+Pok%C3%A9mon+Company
