"""Steam sources (PC). No key needed except IStoreService/GetAppList (full catalog, optional)."""
from __future__ import annotations

import json
from datetime import datetime

from .. import config
from ..http import fetch


def featured(cc: str = "us") -> dict[str, list[dict]]:
    """new_releases (~30), top_sellers, coming_soon, specials (10 each)."""
    d = fetch("https://store.steampowered.com/api/featuredcategories", "steam_store", params={"cc": cc, "l": "en"}).json()
    out = {}
    for key in ("new_releases", "top_sellers", "coming_soon", "specials"):
        out[key] = [
            {"appid": str(it["id"]), "name": it.get("name"), "final_price": it.get("final_price"),
             "currency": it.get("currency"), "header": it.get("header_image")}
            for it in (d.get(key) or {}).get("items", []) if it.get("type", 0) == 0
        ]
    return out


GAME_ITEM_TYPE = 0  # StoreItem type in Steam's store services: 0 game, 4 DLC, 10 hardware, ...


def weekly_top_sellers(cc: str = "us", count: int = 100) -> list[dict]:
    """Steam's weekly top sellers by revenue (store.steampowered.com/charts/topsellers), games only, in rank order.

    Same keyless Web API family as GetMostPlayedGames. Hardware (Steam Deck) and DLC are dropped, so `rank` is the
    rank among games and `store_rank` the rank on Steam's own chart."""
    payload = {"country_code": cc.upper(), "context": {"language": "english", "country_code": cc.upper()},
               "data_request": {"include_basic_info": True}, "page_start": 0, "page_count": count}
    d = fetch("https://api.steampowered.com/IStoreTopSellersService/GetWeeklyTopSellers/v1/", "steam_api",
              params={"input_json": json.dumps(payload, separators=(",", ":"))}).json()
    return parse_weekly_top_sellers(d)


def parse_weekly_top_sellers(d: dict) -> list[dict]:
    out = []
    for r in (d.get("response") or {}).get("ranks") or []:
        item = r.get("item") or {}
        if not r.get("appid") or item.get("type", GAME_ITEM_TYPE) != GAME_ITEM_TYPE:
            continue
        out.append({"appid": str(r["appid"]), "rank": len(out) + 1, "store_rank": r.get("rank"), "name": item.get("name")})
    return out


def most_played() -> list[dict]:
    d = fetch("https://api.steampowered.com/ISteamChartsService/GetMostPlayedGames/v1/", "steam_api").json()
    return [{"appid": str(r["appid"]), "rank": r["rank"], "peak": r.get("peak_in_game"),
             "last_week_rank": r.get("last_week_rank")} for r in d.get("response", {}).get("ranks", [])]


def _parse_release(text: str | None):
    if not text:
        return None
    for fmt in ("%d %b, %Y", "%b %d, %Y", "%d %B, %Y", "%B %d, %Y", "%b %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def app_details(appid: str, cc: str = "us") -> dict | None:
    d = fetch("https://store.steampowered.com/api/appdetails", "steam_store", params={"appids": appid, "cc": cc, "l": "en"}).json()
    node = (d or {}).get(str(appid)) or {}
    if not node.get("success"):
        return None
    a = node["data"]
    price = a.get("price_overview") or {}
    devs = a.get("developers") or []
    pubs = a.get("publishers") or []
    genres = [g.get("description") for g in a.get("genres") or [] if g.get("description")]
    cats = [c.get("description") for c in a.get("categories") or [] if c.get("description")]
    rec = (a.get("recommendations") or {}).get("total")
    movies = a.get("movies") or []
    video = None
    if movies:
        mv = movies[0]
        video = (mv.get("mp4") or {}).get("max") or (mv.get("webm") or {}).get("max") or mv.get("hls_h264")
    return {
        "platform": "steam",
        "store_id": str(a.get("steam_appid") or appid),
        "title": a.get("name") or str(appid),
        "developer": {"store_dev_id": (devs[0] if devs else "unknown"), "name": devs[0] if devs else "Unknown",
                      "website": a.get("website"), "extra": {"publishers": pubs}},
        "is_game": a.get("type") == "game",
        "genre": genres[0] if genres else None,
        "genres": genres,
        "store_tags": cats,
        "price": (price.get("final") or 0) / 100 if price else (0 if a.get("is_free") else None),
        "currency": price.get("currency"),
        "is_free": bool(a.get("is_free")),
        "released_at": _parse_release((a.get("release_date") or {}).get("date")),
        "summary": a.get("short_description"),
        "description": a.get("about_the_game"),
        "icon_url": a.get("capsule_imagev5") or a.get("capsule_image"),
        "header_url": a.get("header_image"),
        "screenshots": [s.get("path_full") for s in (a.get("screenshots") or [])[:10] if s.get("path_full")],
        "video_url": video,
        "store_url": f"https://store.steampowered.com/app/{appid}/",
        "rating_count": rec,
        "content_rating": str(a.get("required_age")) if a.get("required_age") else None,
        "extra": {"publishers": pubs, "coming_soon": (a.get("release_date") or {}).get("coming_soon"),
                  "metacritic": (a.get("metacritic") or {}).get("score"),
                  "platforms": a.get("platforms"), "dlc_count": len(a.get("dlc") or [])},
        "full": True,
        "source": "steam_appdetails",
    }


def steamspy(appid: str) -> dict | None:
    d = fetch("https://steamspy.com/api.php", "steamspy", params={"request": "appdetails", "appid": appid}).json()
    if not d or not d.get("name"):
        return None
    return d


def steamspy_top(kind: str = "top100in2weeks") -> list[dict]:
    d = fetch("https://steamspy.com/api.php", "steamspy", params={"request": kind}).json()
    return list(d.values()) if isinstance(d, dict) else []


def owners_range(text: str | None) -> tuple[int | None, int | None]:
    if not text:
        return None, None
    try:
        lo, hi = [int(x.strip().replace(",", "")) for x in text.split("..")]
        return lo, hi
    except ValueError:
        return None, None


def app_list(if_modified_since: int | None = None, last_appid: int | None = None, max_results: int = 50000) -> dict:
    """Full store catalog, incremental. Needs SCOUT_STEAM_API_KEY."""
    if not config.STEAM_API_KEY:
        raise RuntimeError("SCOUT_STEAM_API_KEY not set")
    params = {"key": config.STEAM_API_KEY, "max_results": max_results, "include_games": "true"}
    if if_modified_since:
        params["if_modified_since"] = if_modified_since
    if last_appid:
        params["last_appid"] = last_appid
    return fetch("https://api.steampowered.com/IStoreService/GetAppList/v1/", "steam_api", params=params).json().get("response", {})
