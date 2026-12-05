"""Apple App Store sources.

- iTunes Search / Lookup API (documented, ~20 calls/min): full metadata, batch lookup, developer portfolios.
- Legacy iTunes RSS (itunes.apple.com/{cc}/rss/...): top free / paid / grossing per genre (100 max),
  newest free / paid apps (~100 per storefront; genre filter ignored by Apple, we filter ourselves).
- Customer reviews RSS: 50 newest reviews per page, 10 pages max.
- App Store web page (robots.txt allows /{cc}/app/): IAP price list, rating histogram, preview videos, similar apps,
  "more by developer". Paced at one page per 2 s and only used for apps we care about.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any

from ..http import NotFound, fetch

RSS_FEEDS = {
    "top_free": "topfreeapplications",
    "top_paid": "toppaidapplications",
    "top_grossing": "topgrossingapplications",
    "new_free": "newfreeapplications",
    "new_paid": "newpaidapplications",
}
GAMES_GENRE = "6014"
_ARTIST_ID = re.compile(r"/id(\d+)")


def _d(v: str | None) -> date | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _dt(v: str | None) -> datetime | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None


# ------------------------------------------------------------------------------------------- RSS
def rss(country: str, chart: str, genre: str = GAMES_GENRE, limit: int = 100) -> list[dict]:
    feed = RSS_FEEDS[chart]
    url = f"https://itunes.apple.com/{country}/rss/{feed}/limit={limit}/genre={genre}/json"
    r = fetch(url, "itunes_rss")
    data = r.json().get("feed", {})
    entries = data.get("entry") or []
    if isinstance(entries, dict):
        entries = [entries]
    return [rss_entry(e) for e in entries]


def rss_entry(e: dict) -> dict:
    attrs = e.get("id", {}).get("attributes", {})
    artist = e.get("im:artist", {})
    href = artist.get("attributes", {}).get("href", "")
    m = _ARTIST_ID.search(href or "")
    cat = e.get("category", {}).get("attributes", {})
    price = e.get("im:price", {}).get("attributes", {})
    images = e.get("im:image") or []
    amount = price.get("amount")
    try:
        amount_f = float(amount) if amount is not None else None
    except ValueError:
        amount_f = None
    return {
        "platform": "ios",
        "store_id": attrs.get("im:id"),
        "bundle_id": attrs.get("im:bundleId"),
        "title": e.get("im:name", {}).get("label", ""),
        "developer": {"store_dev_id": m.group(1) if m else None, "name": artist.get("label")},
        "genre": cat.get("label"),
        "genre_id": cat.get("im:id"),
        "is_game": cat.get("im:id") == GAMES_GENRE or (cat.get("im:id") or "").startswith("70"),
        "price": amount_f,
        "currency": price.get("currency"),
        "is_free": amount_f == 0 if amount_f is not None else None,
        "released_at": _d(e.get("im:releaseDate", {}).get("label")),
        "icon_url": images[-1]["label"] if images else None,
        "description": e.get("summary", {}).get("label"),
        "full": False,
        "source": "itunes_rss",
    }


# ------------------------------------------------------------------------------------ Lookup API
def _norm_lookup(r: dict, country: str = "us") -> dict:
    """`market` is the storefront asked: titles, prices and currency are local to it."""
    genre_ids = [str(g) for g in r.get("genreIds") or []]
    shots = (r.get("screenshotUrls") or []) + (r.get("ipadScreenshotUrls") or [])
    return {
        "platform": "ios",
        "store_id": str(r["trackId"]),
        "bundle_id": r.get("bundleId"),
        "title": r.get("trackName") or "",
        "developer": {
            "store_dev_id": str(r.get("artistId")) if r.get("artistId") else None,
            "name": r.get("artistName") or r.get("sellerName") or "Unknown",
            "website": r.get("sellerUrl"),
            "extra": {"seller_name": r.get("sellerName"), "artist_url": r.get("artistViewUrl")},
        },
        "is_game": GAMES_GENRE in genre_ids,
        "genre": r.get("primaryGenreName"),
        "genre_id": str(r.get("primaryGenreId")) if r.get("primaryGenreId") else None,
        "genres": r.get("genres") or [],
        "price": r.get("price"),
        "currency": r.get("currency"),
        "is_free": (r.get("price") == 0) if r.get("price") is not None else None,
        "released_at": _d(r.get("releaseDate")),
        "store_updated_at": _dt(r.get("currentVersionReleaseDate")),
        "version": r.get("version"),
        "min_os": r.get("minimumOsVersion"),
        "size_bytes": int(r["fileSizeBytes"]) if str(r.get("fileSizeBytes", "")).isdigit() else None,
        "description": r.get("description"),
        "release_notes": r.get("releaseNotes"),
        "icon_url": r.get("artworkUrl512") or r.get("artworkUrl100"),
        "screenshots": shots[:12],
        "store_url": (r.get("trackViewUrl") or "").split("?")[0] or None,
        "languages": r.get("languageCodesISO2A") or None,
        "rating": r.get("averageUserRating"),
        "rating_count": r.get("userRatingCount"),
        "content_rating": r.get("contentAdvisoryRating") or r.get("trackContentRating"),
        "market": country.lower(),
        "full": True,
        "source": "itunes_lookup",
    }


def lookup(ids: list[str], country: str = "us") -> list[dict]:
    """Batch lookup (Apple accepts many comma-separated ids per call)."""
    out: list[dict] = []
    for i in range(0, len(ids), 150):
        chunk = ids[i:i + 150]
        r = fetch("https://itunes.apple.com/lookup", "itunes_api", params={"id": ",".join(chunk), "country": country})
        for item in r.json().get("results", []):
            if item.get("wrapperType") == "software" and item.get("kind") == "software":
                out.append(_norm_lookup(item, country))
    return out


def lookup_bundle(bundle_ids: list[str], country: str = "us") -> list[dict]:
    out: list[dict] = []
    for i in range(0, len(bundle_ids), 150):
        chunk = bundle_ids[i:i + 150]
        r = fetch("https://itunes.apple.com/lookup", "itunes_api", params={"bundleId": ",".join(chunk), "country": country})
        out += [_norm_lookup(x, country) for x in r.json().get("results", []) if x.get("kind") == "software"]
    return out


def developer_apps(artist_id: str, country: str = "us") -> tuple[dict | None, list[dict]]:
    r = fetch("https://itunes.apple.com/lookup", "itunes_api",
              params={"id": artist_id, "entity": "software", "limit": 200, "country": country})
    results = r.json().get("results", [])
    artist = next((x for x in results if x.get("wrapperType") == "artist"), None)
    apps = [_norm_lookup(x, country) for x in results if x.get("wrapperType") == "software" and x.get("kind") == "software"]
    return artist, apps


def search(term: str, country: str = "us", limit: int = 50) -> list[dict]:
    r = fetch("https://itunes.apple.com/search", "itunes_api",
              params={"term": term, "entity": "software", "country": country, "limit": min(limit, 200)})
    return [_norm_lookup(x, country) for x in r.json().get("results", []) if x.get("kind") == "software"]


# ---------------------------------------------------------------------------------------- reviews
def reviews(store_id: str, country: str = "us", page: int = 1) -> list[dict]:
    url = f"https://itunes.apple.com/{country}/rss/customerreviews/page={page}/id={store_id}/sortby=mostrecent/json"
    try:
        r = fetch(url, "itunes_rss")
    except NotFound:
        return []
    entries = r.json().get("feed", {}).get("entry") or []
    if isinstance(entries, dict):
        entries = [entries]
    out = []
    for e in entries:
        if "im:rating" not in e:
            continue
        out.append({
            "source_review_id": e.get("id", {}).get("label"),
            "country": country,
            "author": e.get("author", {}).get("name", {}).get("label"),
            "rating": int(e["im:rating"]["label"]),
            "title": e.get("title", {}).get("label"),
            "body": e.get("content", {}).get("label"),
            "version": e.get("im:version", {}).get("label"),
            "created_at": _dt(e.get("updated", {}).get("label")),
        })
    return out


# ------------------------------------------------------------------------------------- web page
PAGE_PARSER_VERSION = 2  # 2: preview videos. Pages read by an older parser are fetched again (apple_pages job).
_SERVER_DATA = re.compile(r'<script type="application/json" id="serialized-server-data">(.*?)</script>', re.S)
_PRICE = re.compile(r"[\d.,]+")


def _texts(items: Any) -> list[str]:
    out: list[str] = []
    if isinstance(items, str):
        return [items]
    for it in items or []:
        if isinstance(it, dict):
            raw = (it.get("linkableText") or {}).get("styledText", {}).get("rawText") or it.get("text")
            if raw:
                out.append(raw)
    return out


def _artwork(a: dict | None, width: int = 400) -> str | None:
    """Fill an App Store artwork template (https://.../{w}x{h}{c}.{f}) for one width, keeping the aspect ratio."""
    a = a or {}
    t, w, h = a.get("template"), a.get("width"), a.get("height")
    if not (isinstance(t, str) and t.startswith("https://") and w and h):
        return None
    return (t.replace("{w}", str(width)).replace("{h}", str(round(width * h / w)))
             .replace("{c}", a.get("crop") or "bb").replace("{f}", "jpg"))


def _videos(sm: dict) -> list[dict] | None:
    """App previews (HLS streams) from the phone / iPad media shelves. None when the page has no media shelf at all
    (unknown), [] when it has screenshots but no preview video."""
    shelves = [(k, sm[k]) for k in ("product_media_phone_", "product_media_pad_") if isinstance(sm.get(k), dict)]
    if not shelves:
        return None
    out: list[dict] = []
    seen: set[str] = set()
    for key, shelf in shelves:
        for it in shelf.get("items") or []:
            v = it.get("video") if isinstance(it, dict) else None
            url = v.get("videoUrl") if isinstance(v, dict) else None
            if isinstance(url, str) and url.startswith("https://") and url not in seen:
                seen.add(url)
                out.append({"url": url, "poster": _artwork(v.get("preview")),
                            "device": "phone" if key == "product_media_phone_" else "ipad"})
    return out[:6]


def page(store_id: str, country: str = "us") -> dict:
    """Parse the public App Store product page. Raises NotFound when the app is gone."""
    r = fetch(f"https://apps.apple.com/{country}/app/id{store_id}", "apple_web")
    m = _SERVER_DATA.search(r.text)
    if not m:
        raise NotFound(f"no server data for {store_id}")
    data = json.loads(m.group(1))
    sm = data["data"][0]["data"].get("shelfMapping", {})
    res: dict[str, Any] = {"store_id": store_id, "country": country}
    info: dict[str, Any] = {}
    for it in sm.get("information", {}).get("items", []):
        title = it.get("title")
        items = it.get("items")
        if title == "In-App Purchases" and isinstance(items, list):
            res["iap_items"] = [
                {"name": x.get("leadingText"), "price": x.get("trailingText")}
                for x in items if isinstance(x, dict) and x.get("leadingText")
            ]
        elif title:
            info[title] = " / ".join(_texts(items)) if isinstance(items, list) else items
    res["info"] = info
    ratings = (sm.get("productRatings", {}).get("items") or [{}])[0]
    counts = ratings.get("ratingCounts")
    if counts and len(counts) == 5:
        res["histogram"] = [int(round(float(x or 0))) for x in reversed(counts)]  # 1..5 stars, like Play
    res["rating"] = ratings.get("ratingAverage")
    res["rating_count"] = ratings.get("totalNumberOfRatings")
    for key, name in (("similarItems", "similar"), ("moreByDeveloper", "more_by_developer")):
        res[name] = [
            {"store_id": x.get("adamId"), "bundle_id": x.get("bundleId"), "title": x.get("title")}
            for x in sm.get(key, {}).get("items", []) if isinstance(x, dict) and x.get("adamId")
        ]
    res["videos"] = _videos(sm)
    recent = (sm.get("mostRecentVersion", {}).get("items") or [{}])[0]
    res["recent_version_notes"] = recent.get("text")
    res["has_iap"] = bool(res.get("iap_items")) or None
    return res


def iap_range(items: list[dict]) -> str | None:
    prices = []
    for it in items or []:
        m = _PRICE.search((it.get("price") or "").replace(",", ""))
        if m:
            try:
                prices.append(float(m.group(0)))
            except ValueError:
                pass
    if not prices:
        return None
    lo, hi = min(prices), max(prices)
    return f"{lo:.2f} - {hi:.2f}" if lo != hi else f"{lo:.2f}"
