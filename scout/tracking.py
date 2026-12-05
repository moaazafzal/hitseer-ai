"""On-demand tracking: add an app by store URL / id, refresh one app now, live App Store search."""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlsplit

from . import config, db, ingest
from .http import HttpError, NotFound
from .sources import apple, play, steam


def parse_target(text: str) -> tuple[str, str]:
    """Store URL or id -> (platform, store_id). Raises ValueError when it cannot tell."""
    s = text.strip()
    if s.startswith("http"):
        u = urlsplit(s)
        if "apple.com" in u.netloc:
            m = re.search(r"/id(\d+)", u.path)
            if m:
                return "ios", m.group(1)
        if "play.google.com" in u.netloc:
            pkg = parse_qs(u.query).get("id", [None])[0]
            if pkg:
                return "android", pkg
        if "steampowered.com" in u.netloc:
            m = re.search(r"/app/(\d+)", u.path)
            if m:
                return "steam", m.group(1)
        raise ValueError("unknown store URL")
    m = re.match(r"^(ios|android|steam):(.+)$", s, re.I)
    if m:
        return m.group(1).lower(), m.group(2).strip()
    if m := re.fullmatch(r"(?:id)?(\d{6,12})", s, re.I):
        return "ios", m.group(1)
    if re.fullmatch(r"[A-Za-z][\w]*(\.[\w]+)+", s):
        return "android", s
    raise ValueError("give a store URL, ios:<id>, android:<package> or steam:<appid>")


def _apple_full(store_id: str, country: str = "us") -> int | None:
    recs = apple.lookup([store_id], country) if store_id.isdigit() else apple.lookup_bundle([store_id], country)
    if not recs:
        return None
    app_id, _ = ingest.upsert_app(recs[0], "manual")
    try:
        ingest.apply_page(app_id, apple.page(recs[0]["store_id"], country))
    except HttpError:
        pass
    return app_id


def track(text: str) -> dict:
    platform, store_id = parse_target(text)
    if platform == "ios":
        app_id = _apple_full(store_id)
    elif platform == "android":
        try:
            app_id, _ = ingest.upsert_app(play.details(store_id, config.PLAY_COUNTRY, config.PLAY_LANG), "manual")
        except NotFound:
            app_id = None
    else:
        rec = steam.app_details(store_id, config.STEAM_COUNTRY)
        app_id = ingest.upsert_app(rec, "manual")[0] if rec else None
    if not app_id:
        raise LookupError(f"{platform}:{store_id} was not found in the store")
    db.x("UPDATE apps SET priority = least(priority, 1), tracked_reasons = (SELECT array_agg(DISTINCT r) FROM unnest(tracked_reasons || ARRAY['manual']) r) WHERE id=%s", (app_id,))
    return {"app_id": app_id, "platform": platform, "store_id": store_id}


def refresh(app_id: int) -> dict:
    a = db.q1("SELECT id, platform, store_id, coalesce(extra->>'storefront','us') AS cc FROM apps WHERE id=%s", (app_id,))
    if not a:
        raise LookupError("app not found")
    if a["platform"] == "ios":
        _apple_full(a["store_id"], a["cc"])
    elif a["platform"] == "android":
        try:
            ingest.upsert_app(play.details(a["store_id"], config.PLAY_COUNTRY, config.PLAY_LANG), None)
        except NotFound:
            ingest.mark_removed(app_id, "play_web")
    else:
        rec = steam.app_details(a["store_id"], config.STEAM_COUNTRY)
        if rec:
            ingest.upsert_app(rec, None)
    return {"app_id": app_id, "refreshed": True}


def store_search(term: str, limit: int = 25) -> list[dict]:
    """Live App Store search (iTunes Search API). Google Play search is not used: its robots.txt disallows it."""
    out = []
    for r in apple.search(term, "us", limit):
        known = db.val("SELECT id FROM apps WHERE platform='ios' AND store_id=%s", (r["store_id"],))
        out.append({"platform": "ios", "store_id": r["store_id"], "title": r.get("title"), "developer": (r.get("developer") or {}).get("name"),
                    "icon_url": r.get("icon_url"), "genre": r.get("genre"), "is_game": r.get("is_game"), "tracked_id": known})
    return out
