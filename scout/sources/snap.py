"""Snapchat Ads Gallery: the ads shown on Snapchat in the EU (and Turkey) in the last 12 months.

Snap keeps the gallery because of the EU Digital Services Act and documents its API as open to third parties without a
token (developers.snap.com/marketing-api/Ads-Gallery-Api/using-the-api). An ad names who paid for it, its first day, its
views per country and its video or picture. App ads also carry the App Store id and the Play package, so ads are linked
to games by store id, never by name.

The search needs a payer name and matches any part of it ("king.com" also finds Booking.com). It answers with 10 ads a
page in no useful order, so a studio's ads are read to the last page. No rate limit is documented; scout/http.py keeps
1.5 seconds between requests.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from typing import Iterable, Iterator
from urllib.parse import urlsplit

from ..http import fetch

SOURCE = "snap_api"
API = "https://adsapi.snapchat.com/v1/ads_library/ads/search"
GALLERY = "https://adsgallery.snap.com/?adId="  # public page of one ad
NAMES_KEPT = 3  # ad names and headlines kept per video
SNAPS_KEPT = 8  # parts of a story ad


# ------------------------------------------------------------------------------------------------ what to search for
_LEGAL = frozenset("""
    inc incorporated llc llp lp gp ltd ltda limited gmbh mbh ug kg kgaa ag se oy oyj ab as aş asa aps sa sac sas sarl srl
    srls spa s l sl slu bv nv co corp corporation company pte pty plc kk jsc ojsc ooo oü ou doo sro sp z oo zoo kft zrt
    eood ood sirketi şirketi anonim sti şti tic ticaret san sanayi pazarlama ve private holding holdings
    """.split())
_BUSINESS = frozenset("""
    technology technologies tech network networks teknoloji teknolojileri teknolojiler bilisim bilişim yazilim yazılım
    dijital oyun""".split())
_GENERIC = frozenset("""
    app apps company digital entertainment game games gaming interactive limited media mobile network publishing software
    studio studios technology""".split())


def _word(w: str) -> str:
    return re.sub(r"\W", "", w).casefold()


def _core(name: str | None) -> str:
    """A company name without brackets, second names and legal forms: "Dream Games, Ltd." -> "Dream Games"."""
    text = re.sub(r"\([^)]*\)", " ", name or "").strip()
    head = re.split(r",|\s[-–—/|]\s", text)[0].strip()
    words = [w for w in (head if sum(c.isalnum() for c in head) >= 4 else text).split() if _word(w)]
    while len(words) > 1 and _word(words[-1]) in _LEGAL:
        words.pop()
    while len(words) > 2 and _word(words[-1]) in _BUSINESS | _LEGAL:
        words.pop()
    return " ".join(words).strip(" .,-")


def _begins(text: str | None, start: str) -> bool:
    return re.match(re.escape(start) + r"(?!\w)", text or "", re.I) is not None


def search_terms(*names: str | None, covered_by: Iterable[str] = ()) -> list[str]:
    """Payer names to search for one company, from its store name, legal name and other account names. Names that begin
    with the same words are searched by these words only: "Circle Games" also finds "Circle Games Teknoloji A.S.". A name
    that begins with one of `covered_by` (names searched anyway) is replaced by it."""
    out: list[str] = []
    for name in names:
        term = _core(name)
        if sum(c.isalnum() for c in term) < (4 if term.isascii() else 2) or _word(term) in _GENERIC:
            continue
        for i, other in enumerate(out):
            shared = []
            for a, b in zip(other.split(), term.split()):
                if _word(a) != _word(b):
                    break
                shared.append(a)
            start = " ".join(shared)
            if start and (len(shared) == len(other.split()) == len(term.split())
                          or len(start) >= 6 and _word(start) not in _GENERIC):
                out[i] = start
                break
        else:
            out.append(term)
    out = [next((c for c in covered_by if len(c) > 5 and _begins(t, c)), t) for t in out]
    return list({t.lower(): t for t in out}.values())


def paid_by(ad: dict, term: str) -> bool:
    """Whether the payer's name begins with the searched words (the search itself matches inside words too)."""
    return _begins(ad.get("paying_advertiser_name"), term)


# ------------------------------------------------------------------------------------------------ search
_KEPT = ("id", "name", "status", "headline", "call_to_action", "languages", "start_date", "end_date", "impressions_total",
         "impressions_map", "paying_advertiser_name", "brand_name", "profile_name", "ad_account_name", "app_install_preview",
         "lens_preview", "top_snap_media_type", "top_snap_media_download_link", "composite_preview", "targeting_v2")


def pages(payer: str, link: str | None = None) -> Iterator[tuple[list[dict], str | None]]:
    """The ads whose payer name contains `payer`, page by page, each with the link to the next page (None after the last
    one). `link` continues an earlier read: one still gave the same page after an hour (2026-12-06)."""
    url: str | None = link or API
    while url:
        d = fetch(url, SOURCE, method="POST", json={"paying_advertiser_name": payer}).json()
        following = (d.get("paging") or {}).get("next_link")
        same_host = following and urlsplit(following).hostname == urlsplit(API).hostname
        url = following if same_host and following != url else None
        yield [{k: p[k] for k in _KEPT if k in p} for x in d.get("ad_previews") or [] if (p := x.get("ad_preview") or {}).get("id")], url


# ------------------------------------------------------------------------------------------------ parsing
def _parts(ad: dict) -> list[dict]:
    """The ad itself, then the parts of a story ad: a story keeps its videos and its app there."""
    return [ad, *((ad.get("composite_preview") or {}).get("ad_snaps") or [])]


def store_ids(ad: dict) -> tuple[str | None, str | None]:
    """(App Store id, Play package) of the advertised app."""
    ios = package = None
    for p in _parts(ad):
        app = p.get("app_install_preview") or {}
        i, a = str(app.get("ios_app_id") or ""), str(app.get("android_app_url") or "")
        ios = ios or (i if re.fullmatch(r"\d{6,12}", i) else None)
        package = package or (a if re.fullmatch(r"[A-Za-z]\w*(\.\w+)+", a) else None)
    return ios, package


def _https(url) -> str | None:
    return url if isinstance(url, str) and url.startswith("https://") else None


def _media(part: dict) -> tuple[str, str, str | None] | None:
    """(format, media link, picture for the card). Snap's CDN serves the same file without the long query."""
    lens = part.get("lens_preview") or {}
    if _https(lens.get("preview_video_url")):
        return "lens", lens["preview_video_url"], _https(lens.get("preview_image_url"))
    kind, link = part.get("top_snap_media_type"), _https(part.get("top_snap_media_download_link"))
    if not link or kind not in ("VIDEO", "IMAGE"):
        return None
    if re.fullmatch(r"https://cf-st\.sc-cdn\.net/d/[\w-]+\.\w+", link.split("?")[0]):
        link = link.split("?")[0]
    return kind.lower(), link, link if kind == "IMAGE" else None


def _day(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _views(ad: dict) -> Counter:
    """Views per country (ISO codes; Snap writes Greece as "el")."""
    per = ad.get("impressions_map") or {}
    return Counter({"GR" if k == "el" else k.upper(): v for k, v in per.items() if isinstance(v, int) and v > 0})


def _parse(ad: dict, today: date) -> dict | None:
    ios, package = store_ids(ad)
    if not (ios or package):
        return None  # a web page, a deep link or a profile: no store listing to link it to
    media = [m for m in map(_media, _parts(ad)) if m]
    start, end = _day(ad.get("start_date")), _day(ad.get("end_date"))
    running = ad.get("status") == "ACTIVE" and not (end and end < today)
    playable = next((u for p in _parts(ad) if (u := _https(((p.get("app_install_preview") or {}).get(
        "playable_media_properties") or {}).get("playable_media_download_link")))), None)
    return {
        "id": ad["id"], "ios": ios, "android": package, "media": media, "playable": playable, "start": start,
        "running": running, "last": end if end and end <= today else None,
        "views": ad.get("impressions_total") if isinstance(ad.get("impressions_total"), int) else 0, "by_country": _views(ad),
        "os": {o.lower() for d in (ad.get("targeting_v2") or {}).get("devices") or []
               if (o := d.get("os_type")) in ("iOS", "ANDROID")},
        "story": bool(ad.get("composite_preview")), "name": (ad.get("name") or "").strip(),
        "headline": (ad.get("headline") or "").strip(), "cta": (ad.get("call_to_action") or "").replace("_", " ").strip(),
        "payer": ad.get("paying_advertiser_name") or ad.get("brand_name") or ad.get("profile_name") or ad.get("ad_account_name"),
        "app_name": next((n for p in _parts(ad) if (n := (p.get("app_install_preview") or {}).get("app_name"))), None),
        "languages": [x for x in ad.get("languages") or [] if isinstance(x, str)],
    }


def _file(media: list[tuple]) -> str | None:
    """Name of the first video or picture: ads with the same one show the same creative."""
    return re.sub(r"\.\w+$", "", urlsplit(media[0][1]).path.rsplit("/", 1)[-1]) if media else None


def creative_file(ad: dict) -> str | None:
    return _file([m for m in map(_media, _parts(ad)) if m])


def creatives(ads: list[dict], today: date | None = None, twins: dict[str, str] | None = None) -> list[dict]:
    """App ads as ad_creatives rows, one per video (or picture) and game: the same video often runs in many ads, for
    several countries and for both stores. Views are summed over its ads; texts come from the most seen one. `twins`
    (Play package -> App Store id) joins the ads of games whose ads name only one store."""
    today = today or datetime.now(timezone.utc).date()
    parsed = [p for p in (_parse(a, today) for a in {a["id"]: a for a in ads}.values()) if p]
    twin = {**(twins or {}), **{p["android"]: p["ios"] for p in parsed if p["ios"] and p["android"]}}
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for p in parsed:
        groups[_file(p["media"]) or p["id"], p["ios"] or twin.get(p["android"]) or p["android"]].append(p)
    out = []
    for (file, game), same in groups.items():
        same.sort(key=lambda p: (-p["views"], p["id"]))
        top = same[0]
        views = sum((p["by_country"] for p in same), Counter())
        fmt, media_url, thumb_url = top["media"][0] if top["media"] else (None, None, None)
        pick = lambda key: next((p[key] for p in same if p[key]), None)  # noqa: E731
        texts = lambda key: list(dict.fromkeys(p[key] for p in same if p[key]))[:NAMES_KEPT]  # noqa: E731
        running = any(p["running"] for p in same)
        starts, lasts = [p["start"] for p in same if p["start"]], [p["last"] for p in same if p["last"] and not running]
        story = next((p for p in same if p["story"] and len(p["media"]) > 1), None)
        out.append({
            "source": SOURCE, "source_ad_id": f"{file}/{game}", "network": "snapchat",
            "advertiser": pick("payer"), "advertiser_id": None, "format": fmt,
            "countries": [c for c, _ in views.most_common()] or None,
            "platforms": sorted(set().union(*(p["os"] for p in same))) or None,
            "first_seen": min(starts, default=None), "last_seen": max(lasts, default=None),
            "media_url": media_url, "thumb_url": thumb_url, "landing_url": None, "view_url": GALLERY + top["id"],
            "title": pick("headline"), "body": None,
            "status": "active" if running else "stopped",
            "impressions": sum(p["views"] for p in same), "ads": len(same), "playable_url": pick("playable"),
            "raw": {"names": texts("name"), "headlines": texts("headline"), "cta": pick("cta"), "app_name": pick("app_name"),
                    "languages": sorted({x for p in same for x in p["languages"]}), "views": dict(views.most_common()),
                    "ios_app_id": pick("ios"), "android_package_id": pick("android"),
                    **({"story": [m[1] for m in story["media"][:SNAPS_KEPT]]} if story else {})},
        })
    return out
