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


def paid_by(payer: str | None, term: str) -> bool:
    """Whether the payer's name begins with the searched words (the search itself matches inside words too)."""
    return _begins(payer, term)


# ------------------------------------------------------------------------------------------------ search
def pages(payer: str, link: str | None = None) -> Iterator[tuple[list[dict], str | None]]:
    """The ads (see parse) whose payer name contains `payer`, page by page, each with the link to the next page (None after
    the last one). `link` continues an earlier read: one still gave the same page after an hour (2026-12-06)."""
    url: str | None = link or API
    while url:
        d = fetch(url, SOURCE, method="POST", json={"paying_advertiser_name": payer}).json()
        following = (d.get("paging") or {}).get("next_link")
        same_host = following and urlsplit(following).hostname == urlsplit(API).hostname
        url = following if same_host and following != url else None
        yield [parse(ad) for x in d.get("ad_previews") or [] if (ad := x.get("ad_preview") or {}).get("id")], url


# ------------------------------------------------------------------------------------------------ parsing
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


def _day(value) -> str | None:
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        return None


def parse(ad: dict) -> dict:
    """What is kept of one ad, small and ready for JSON: a long read waits in the database between two runs. `ios` and
    `android` are the store ids of the advertised app; ads for a web page, a deep link or a profile have none."""
    parts = [ad, *((ad.get("composite_preview") or {}).get("ad_snaps") or [])]  # a story has its videos and its app in parts
    apps = [p.get("app_install_preview") or {} for p in parts]
    first = lambda values: next((v for v in values if v), None)  # noqa: E731
    matching = lambda key, pattern: first(v for a in apps if re.fullmatch(pattern, v := str(a.get(key) or "")))  # noqa: E731
    views = ad.get("impressions_total")
    per = ad.get("impressions_map") or {}
    return {
        "id": ad["id"],
        "payer": first(ad.get(k) for k in ("paying_advertiser_name", "brand_name", "profile_name", "ad_account_name")),
        "ios": matching("ios_app_id", r"\d{6,12}"), "android": matching("android_app_url", r"[A-Za-z]\w*(\.\w+)+"),
        "app_name": first(a.get("app_name") for a in apps),
        "media": [list(m) for m in map(_media, parts) if m],
        "playable": first(_https((a.get("playable_media_properties") or {}).get("playable_media_download_link")) for a in apps),
        "story": len(parts) > 1, "paused": ad.get("status") != "ACTIVE",
        "start": _day(ad.get("start_date")), "end": _day(ad.get("end_date")),
        "views": views if isinstance(views, int) else 0,
        "countries": {"GR" if k == "el" else k.upper(): v for k, v in per.items() if isinstance(v, int) and v > 0},
        "os": sorted({o.lower() for d in (ad.get("targeting_v2") or {}).get("devices") or []
                      if (o := d.get("os_type")) in ("iOS", "ANDROID")}),
        "name": (ad.get("name") or "").strip(), "headline": (ad.get("headline") or "").strip(),
        "cta": (ad.get("call_to_action") or "").replace("_", " ").strip(),
        "languages": [x for x in ad.get("languages") or [] if isinstance(x, str)],
    }


def creative_file(ad: dict) -> str | None:
    """Name of the ad's first video or picture: ads with the same one show the same creative."""
    return re.sub(r"\.\w+$", "", urlsplit(ad["media"][0][1]).path.rsplit("/", 1)[-1]) if ad["media"] else None


def creatives(ads: list[dict], today: date | None = None, twins: dict[str, str] | None = None) -> list[dict]:
    """App ads (from parse) as ad_creatives rows, one per video (or picture) and game: the same video often runs in many
    ads, for several countries and for both stores. Views are summed over its ads; texts come from the most seen one.
    `twins` (Play package -> App Store id) joins the ads of games whose ads name only one store."""
    now = (today or datetime.now(timezone.utc).date()).isoformat()
    ads = [a for a in {a["id"]: a for a in ads}.values() if a["ios"] or a["android"]]
    twin = {**(twins or {}), **{a["android"]: a["ios"] for a in ads if a["ios"] and a["android"]}}
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for a in ads:
        groups[creative_file(a) or a["id"], a["ios"] or twin.get(a["android"]) or a["android"]].append(a)
    out = []
    for (file, game), same in groups.items():
        same.sort(key=lambda a: (-a["views"], a["id"]))
        top = same[0]
        views = sum((Counter(a["countries"]) for a in same), Counter())
        fmt, media_url, thumb_url = top["media"][0] if top["media"] else (None, None, None)
        pick = lambda key: next((a[key] for a in same if a[key]), None)  # noqa: E731
        texts = lambda key: list(dict.fromkeys(a[key] for a in same if a[key]))[:NAMES_KEPT]  # noqa: E731
        running = any(not a["paused"] and not (a["end"] and a["end"] < now) for a in same)
        first = min((a["start"] for a in same if a["start"]), default=None)
        last = None if running else max((a["end"] for a in same if a["end"] and a["end"] <= now), default=None)
        story = next((a for a in same if a["story"] and len(a["media"]) > 1), None)
        out.append({
            "source": SOURCE, "source_ad_id": f"{file}/{game}", "network": "snapchat",
            "advertiser": pick("payer"), "advertiser_id": None, "format": fmt,
            "countries": [c for c, _ in views.most_common()] or None,
            "platforms": sorted({o for a in same for o in a["os"]}) or None,
            "first_seen": first and date.fromisoformat(first), "last_seen": last and date.fromisoformat(last),
            "media_url": media_url, "thumb_url": thumb_url, "landing_url": None, "view_url": GALLERY + top["id"],
            "title": pick("headline"), "body": None, "status": "active" if running else "stopped",
            "impressions": sum(a["views"] for a in same), "ads": len(same), "playable_url": pick("playable"),
            "raw": {"names": texts("name"), "headlines": texts("headline"), "cta": pick("cta"), "app_name": pick("app_name"),
                    "languages": sorted({x for a in same for x in a["languages"]}), "views": dict(views.most_common()),
                    "ios_app_id": pick("ios"), "android_package_id": pick("android"),
                    **({"story": [m[1] for m in story["media"][:SNAPS_KEPT]]} if story else {})},
        })
    return out
