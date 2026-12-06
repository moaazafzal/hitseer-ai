"""Ad creative sources besides Snapchat's Ads Gallery (snap.py, the live one).

- Meta Ad Library API (official, graph.facebook.com/ads_archive): needs SCOUT_META_ACCESS_TOKEN from a
  Meta developer account with confirmed identity. Commercial ads only where delivered to the EU/UK.
  The facebook.com web library is NOT scraped: facebook.com/robots.txt disallows it.
- AdScope (Aqua-Games/ads-scraper): the studio's own ad collector. If its database exists we read it
  read-only and keep its provenance; its collection methods are AdScope's responsibility.
- Store videos: App Store / Play promo videos are listed as "store creatives", never as ads.
- Not read: TikTok (the library's robots.txt disallows automation; its Commercial Content API needs an approved key),
  Google (its public dataset needs a Google Cloud login), Apple (robots.txt disallows the Ad Repository's API host).
  Game pages link to their search pages instead. AppLovin, Mintegral, Unity, ironSource, Moloco publish no library.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row

from .. import config
from ..http import fetch

META_FIELDS = ",".join([
    "id", "ad_creation_time", "ad_creative_bodies", "ad_creative_link_titles", "ad_creative_link_captions",
    "ad_delivery_start_time", "ad_delivery_stop_time", "ad_snapshot_url", "page_id", "page_name",
    "publisher_platforms", "languages", "eu_total_reach", "target_locations",
])


def meta_search(search_terms: str | None = None, page_ids: list[str] | None = None,
                countries: list[str] | None = None, limit: int = 100) -> list[dict]:
    if not config.META_ACCESS_TOKEN:
        raise RuntimeError("SCOUT_META_ACCESS_TOKEN not set (needs Meta developer account + ID confirmation)")
    params = {
        "access_token": config.META_ACCESS_TOKEN,
        "ad_type": "ALL",
        "ad_reached_countries": "[" + ",".join(f'"{c.upper()}"' for c in (countries or config.META_AD_COUNTRIES)) + "]",
        "fields": META_FIELDS,
        "limit": min(limit, 250),
    }
    if search_terms:
        params["search_terms"] = search_terms
    if page_ids:
        params["search_page_ids"] = "[" + ",".join(page_ids) + "]"
    url = f"https://graph.facebook.com/{config.META_API_VERSION}/ads_archive"
    out: list[dict] = []
    while url and len(out) < limit:
        d = fetch(url, "meta_api", params=params).json()
        out += d.get("data", [])
        url = (d.get("paging") or {}).get("next")
        params = None  # the next URL carries the parameters
    return out[:limit]


def meta_to_creative(ad: dict) -> dict:
    bodies = ad.get("ad_creative_bodies") or []
    titles = ad.get("ad_creative_link_titles") or []
    return {
        "source": "meta_api",
        "source_ad_id": ad["id"],
        "network": "meta",
        "advertiser": ad.get("page_name"),
        "advertiser_id": ad.get("page_id"),
        "format": None,
        "countries": [t.get("name") for t in ad.get("target_locations") or [] if isinstance(t, dict)][:30] or None,
        "platforms": ad.get("publisher_platforms"),
        "first_seen": (ad.get("ad_delivery_start_time") or "")[:10] or None,
        "last_seen": (ad.get("ad_delivery_stop_time") or "")[:10] or None,
        "media_url": None,
        "thumb_url": None,
        "landing_url": None,  # ad_snapshot_url carries the access token: never store or show it
        "view_url": f"https://www.facebook.com/ads/library/?id={ad['id']}",
        "title": titles[0] if titles else None,
        "body": bodies[0] if bodies else None,
        "raw": {k: v for k, v in ad.items() if k != "ad_snapshot_url"},  # snapshot URL carries the token
    }


# ------------------------------------------------------------------------------------------ media expiry
_EXPIRY_PARAMS = (re.compile(r"[?&]oe=([0-9A-Fa-f]{8})\b"),           # Facebook CDN: hex unix time
                  re.compile(r"[?&](?:x-expires|expire|expires)=(\d{10})\b"),  # TikTok / Google video CDN
                  re.compile(r"library\.tiktok\.com/api/v1/cdn/(\d{10})/"))     # TikTok Ad Library media proxy


def media_expiry(url: str | None) -> datetime | None:
    """When a signed CDN media link stops working, read from the link itself; None when it carries no expiry."""
    if not url:
        return None
    found = []
    for i, rx in enumerate(_EXPIRY_PARAMS):
        for m in rx.finditer(url):
            found.append(int(m.group(1), 16) if i == 0 else int(m.group(1)))
    return datetime.fromtimestamp(min(found), timezone.utc) if found else None


def with_media_status(ad: dict) -> dict:
    """Adds media_expires_at / media_expired so the UI does not try to load dead links."""
    now = datetime.now(timezone.utc)
    exp = [e for e in (media_expiry(ad.get("media_url")), media_expiry(ad.get("thumb_url"))) if e]
    ad["media_expires_at"] = min(exp).isoformat() if exp else None
    ad["media_expired"] = bool(exp) and min(exp) < now
    return ad


# ------------------------------------------------------------------------------------------ AdScope
ADSCOPE_SQL = """
SELECT a.id::text AS ad_id, a.platform, a.platform_ad_id, a.landing_url, a.source_url, a.ad_copy, a.cta,
       a.country, a.first_seen_at, a.last_seen_at, a.days_observed,
       adv.name AS advertiser, adv.domain AS advertiser_domain,
       g.name AS game_name, g.ios_bundle_id, g.android_package_id,
       ca.type AS media_type, coalesce(ca.download_url, ca.original_url) AS media_url,
       ca.remote_thumbnail_url AS thumb_url
FROM ads a
LEFT JOIN advertisers adv ON adv.id = a.advertiser_id
LEFT JOIN games g ON g.id = a.game_id
LEFT JOIN LATERAL (
    SELECT c.* FROM ad_creatives ac JOIN creative_assets c ON c.id = ac.creative_id
    WHERE ac.ad_id = a.id ORDER BY ac.position LIMIT 1
) ca ON true
WHERE coalesce(a.is_mock, false) = false
ORDER BY a.last_seen_at DESC NULLS LAST
LIMIT %s
"""


def adscope_ads(limit: int = 20000) -> list[dict]:
    """Read real (non-mock) ads from the AdScope database. Empty list when it is not installed."""
    try:
        with psycopg.connect(config.ADSCOPE_DATABASE_URL, row_factory=dict_row, connect_timeout=5) as c:
            c.execute("SET TRANSACTION READ ONLY")
            return c.execute(ADSCOPE_SQL, (limit,)).fetchall()
    except psycopg.OperationalError:
        return []


def adscope_to_creative(r: dict) -> dict:
    media_type = (r.get("media_type") or "").lower()
    fmt = "video" if "video" in media_type else "image" if "image" in media_type else (media_type or None)
    return {
        "source": "adscope",
        "source_ad_id": r["ad_id"],
        "network": r.get("platform"),
        "advertiser": r.get("advertiser"),
        "advertiser_id": r.get("advertiser_domain"),
        "format": fmt,
        "countries": [r["country"]] if r.get("country") else None,
        "platforms": [r.get("platform")] if r.get("platform") else None,
        "first_seen": r["first_seen_at"].date() if r.get("first_seen_at") else None,
        "last_seen": r["last_seen_at"].date() if r.get("last_seen_at") else None,
        "media_url": r.get("media_url"),
        "thumb_url": r.get("thumb_url"),
        "landing_url": r.get("landing_url"),
        "view_url": r.get("source_url"),  # public ad-library page of this ad (permanent)
        "title": r.get("game_name"),
        "body": r.get("ad_copy"),
        "raw": {"cta": r.get("cta"), "days_observed": r.get("days_observed"),
                "ios_bundle_id": r.get("ios_bundle_id"), "android_package_id": r.get("android_package_id")},
    }


EXODUS = "https://reports.exodus-privacy.eu.org/api"


def _exodus_headers() -> dict:
    if not config.EXODUS_TOKEN:
        raise RuntimeError("SCOUT_EXODUS_TOKEN not set")
    return {"Authorization": f"Token {config.EXODUS_TOKEN}"}


def exodus_report(package: str) -> list[dict] | None:
    """εxodus Privacy reports for one Play package (their static analysis of the Play build): a list, newest
    version first after sorting. None when εxodus has never analysed the app. Needs SCOUT_EXODUS_TOKEN."""
    r = fetch(f"{EXODUS}/search/{package}/details", "exodus", headers=_exodus_headers(), allow_404=True)
    if r.status_code == 404:
        return None
    data = r.json()
    if isinstance(data, list):
        reports = data
    elif isinstance(data, dict) and data:
        reports = (data.get(package) or {}).get("reports") or [data]
    else:
        reports = []
    reports = [x for x in reports if isinstance(x, dict)]
    return sorted(reports, key=lambda x: int(str(x.get("version_code") or 0) or 0), reverse=True) or None


def exodus_trackers() -> dict[str, str]:
    """Tracker id -> name, from the εxodus tracker catalogue."""
    data = fetch(f"{EXODUS}/trackers", "exodus", headers=_exodus_headers()).json()
    return {str(k): v.get("name") or str(k) for k, v in (data.get("trackers") or {}).items() if isinstance(v, dict)}
