"""Read queries shared by the REST API, the MCP server and alerts (one source of truth)."""
from __future__ import annotations

import shutil
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from . import config, db

APP_COLS = """a.id, a.platform, a.store_id, a.bundle_id, a.title, a.icon_url, a.genre, a.genre_id, a.tags, a.offer_tags,
  a.store_tags, a.released_at, a.store_updated_at, a.version, a.rating, a.rating_count, a.review_count, a.installs_min,
  a.installs_exact, a.installs_label, a.price, a.currency, a.is_free, a.has_iap, a.has_ads, a.iap_range, a.best_rank,
  a.status, a.first_seen_at, a.counterpart_id, a.is_game, a.store_url, a.video_url, a.tracked_reasons, a.last_chart_at,
  a.detail_fetched_at, d.id AS developer_id, d.name AS developer, d.country AS developer_country, d.starred AS developer_starred,
  d.store_dev_id, p.id AS publisher_id, p.name AS publisher, p.slug AS publisher_slug"""
APP_FROM = "apps a LEFT JOIN developers d ON d.id = a.developer_id LEFT JOIN publishers p ON p.id = d.publisher_id"

SORTS = {
    "released": "(a.released_at > current_date) NULLS LAST, a.released_at DESC NULLS LAST, a.id DESC",  # upcoming last
    "release_soon": "a.released_at ASC NULLS LAST, a.id",  # upcoming pre-orders: soonest first
    "updated": "a.store_updated_at DESC NULLS LAST",
    "first_seen": "a.first_seen_at DESC",
    "installs": "a.installs_exact DESC NULLS LAST, a.installs_min DESC NULLS LAST",
    "ratings": "a.rating_count DESC NULLS LAST",
    "rating": "a.rating DESC NULLS LAST",
    "rank": "a.best_rank ASC NULLS LAST",
    "title": "a.title ASC",
    "gain_7d": "gain_7d DESC NULLS LAST",
}


def _arr(v: Any) -> list | None:
    if v is None or v == "" or v == []:
        return None
    if isinstance(v, str):
        return [x.strip() for x in v.split(",") if x.strip()]
    return list(v)


def _where(p: dict) -> tuple[list[str], list[Any]]:
    w: list[str] = []
    a: list[Any] = []
    q = (p.get("q") or "").strip()
    if q:
        w.append("(a.search @@ websearch_to_tsquery('simple', %s) OR a.title ILIKE %s OR a.store_id = %s OR a.bundle_id = %s OR d.name ILIKE %s)")
        a += [q, f"%{q}%", q, q, f"%{q}%"]
    if plats := _arr(p.get("platform")):
        w.append("a.platform = ANY(%s)")
        a.append(plats)
    t = p.get("type") or "games"
    if t == "games":
        w.append("a.is_game")
    elif t == "apps":
        w.append("a.is_game = false")
    if genres := _arr(p.get("genre")):
        w.append("(a.genre = ANY(%s) OR a.genre_id = ANY(%s))")
        a += [genres, genres]
    if tags := _arr(p.get("tags")):
        w.append("a.tags @> %s")
        a.append(tags)
    if any_tags := _arr(p.get("any_tags")):
        w.append("a.tags && %s")
        a.append(any_tags)
    if not_tags := _arr(p.get("not_tags")):
        w.append("NOT (a.tags && %s)")
        a.append(not_tags)
    if offers := _arr(p.get("offer_tags")):
        w.append("a.offer_tags @> %s")
        a.append(offers)
    if store_tags := _arr(p.get("store_tags")):
        w.append("a.store_tags && %s")
        a.append(store_tags)
    if cc := _arr(p.get("dev_country")):
        w.append("d.country = ANY(%s)")
        a.append([c.upper() for c in cc])
    for key, col in (("developer_id", "d.id"), ("publisher_id", "p.id")):
        if p.get(key):
            w.append(f"{col} = %s")
            a.append(int(p[key]))
    if p.get("publisher"):
        w.append("p.slug = %s")
        a.append(p["publisher"])
    if p.get("linked_publisher") in (True, "true", "1"):
        w.append("d.publisher_id IS NOT NULL")
    if p.get("starred_studios") in (True, "true", "1"):
        w.append("(d.starred OR d.publisher_id IS NOT NULL)")
    if p.get("released_from"):
        w.append("a.released_at >= %s")
        a.append(p["released_from"])
    if p.get("released_to"):
        w.append("a.released_at <= %s")
        a.append(p["released_to"])
    if p.get("released_within_days"):
        # App Store pre-orders carry their future release date: they are not released yet, see `upcoming`.
        w.append("a.released_at >= current_date - %s::int AND a.released_at <= current_date")
        a.append(int(p["released_within_days"]))
    if p.get("upcoming") in (True, "true", "1"):
        w.append("a.released_at > current_date")
    if p.get("updated_within_days"):
        w.append("a.store_updated_at >= now() - (%s || ' days')::interval")
        a.append(str(int(p["updated_within_days"])))
    if p.get("inactive_days"):
        w.append("a.store_updated_at < now() - (%s || ' days')::interval")
        a.append(str(int(p["inactive_days"])))
    for key, col, op in (("min_installs", "coalesce(a.installs_exact, a.installs_min)", ">="),
                         ("max_installs", "coalesce(a.installs_exact, a.installs_min)", "<="),
                         ("min_ratings", "a.rating_count", ">="), ("max_ratings", "a.rating_count", "<="),
                         ("min_rating", "a.rating", ">="), ("max_rating", "a.rating", "<="),
                         ("min_price", "a.price", ">="), ("max_price", "a.price", "<="),
                         ("max_rank", "a.best_rank", "<=")):
        if p.get(key) not in (None, ""):
            w.append(f"{col} {op} %s")
            a.append(float(p[key]))
    if p.get("has_video") in (True, "true", "1"):
        w.append("a.video_url IS NOT NULL")
    if p.get("status"):
        w.append("a.status = %s")
        a.append(p["status"])
    if sdks := _arr(p.get("sdk")):
        w.append("""a.id IN (SELECT r.app_id FROM xray_reports r JOIN xray_sdks s ON s.report_id=r.id WHERE s.sdk = ANY(%s))""")
        a.append(sdks)
    if p.get("engine"):
        w.append("a.id IN (SELECT app_id FROM xray_reports WHERE engine ILIKE %s)")
        a.append(f"%{p['engine']}%")
    cp = p.get("counterpart")
    if cp == "both":
        w.append("a.counterpart_id IS NOT NULL")
    elif cp == "single":
        w.append("a.counterpart_id IS NULL")
    if p.get("charting") in (True, "true", "1"):
        w.append("a.last_chart_at > now() - interval '3 days'")
    if ids := _arr(p.get("app_ids")):
        w.append("a.id = ANY(%s)")
        a.append([int(x) for x in ids])
    if p.get("list_id"):
        w.append("a.id IN (SELECT app_id FROM list_items WHERE list_id = %s)")
        a.append(int(p["list_id"]))
    return w, a


def search_apps(p: dict, limit: int = 50, offset: int = 0, max_limit: int = 500) -> dict:
    w, a = _where(p)
    where = ("WHERE " + " AND ".join(w)) if w else ""
    sort = p.get("sort") or ("relevance" if p.get("q") else "released")
    gain = """, (SELECT s1.installs_exact - s0.installs_exact FROM app_snapshots s1, app_snapshots s0
                WHERE s1.app_id = a.id AND s0.app_id = a.id AND s1.day = (SELECT max(day) FROM app_snapshots WHERE app_id=a.id)
                  AND s0.day = (SELECT min(day) FROM app_snapshots WHERE app_id=a.id AND day >= current_date - 7)) AS gain_7d"""
    if sort == "relevance" and p.get("q"):
        order = "ts_rank(a.search, websearch_to_tsquery('simple', %s)) DESC, a.rating_count DESC NULLS LAST"
        order_args = [p["q"]]
    else:
        order = SORTS.get(sort, SORTS["released"])
        order_args = []
    limit = max(1, min(int(limit), max_limit))
    total = db.val(f"SELECT count(*) FROM {APP_FROM} {where}", a)
    items = db.q(f"SELECT {APP_COLS}{gain} FROM {APP_FROM} {where} ORDER BY {order} LIMIT %s OFFSET %s",
                 [*a, *order_args, limit, int(offset)])
    return {"total": total, "items": items, "limit": limit, "offset": int(offset)}


def match_app_ids(p: dict, app_ids: list[int]) -> list[int]:
    w, a = _where({**p, "app_ids": app_ids})
    return [r["id"] for r in db.q(f"SELECT a.id FROM {APP_FROM} WHERE {' AND '.join(w)}", a)]


def app_by_key(platform: str, store_id: str) -> dict | None:
    return db.q1("SELECT id FROM apps WHERE platform=%s AND (store_id=%s OR bundle_id=%s) ORDER BY store_id=%s DESC LIMIT 1",
                 (platform, store_id, store_id, store_id))


def get_app(app_id: int) -> dict | None:
    app = db.q1(f"SELECT a.*, {APP_COLS.replace('a.id, ', '', 1)} FROM {APP_FROM} WHERE a.id=%s", (app_id,))
    if not app:
        return None
    app.pop("search", None)
    app["developer_info"] = db.q1("SELECT id, name, store_dev_id, website, email, address, country, privacy_url, publisher_id, publisher_score, starred, watched, app_count, game_count FROM developers WHERE id=%s", (app["developer_id"],)) if app.get("developer_id") else None
    app["counterpart"] = db.q1("SELECT id, platform, store_id, title FROM apps WHERE id=%s", (app["counterpart_id"],)) if app.get("counterpart_id") else None
    app["tag_sources"] = db.q("SELECT tag, source, confidence FROM app_tag_sources WHERE app_id=%s ORDER BY tag", (app_id,))
    app["latest_ranks"] = latest_ranks(app_id)
    xray_sql = """SELECT id, status, engine, engine_version, sdk_count, created_at, version_name FROM xray_reports
                  WHERE app_id=%s ORDER BY created_at DESC LIMIT 1"""
    app["xray"] = db.q1(xray_sql, (app_id,))
    if not app["xray"] and app.get("counterpart_id"):
        # X-Ray reads Android builds; the iOS listing of the same game shows its counterpart's report, labelled.
        other = db.q1(xray_sql, (app["counterpart_id"],))
        app["xray"] = {**other, "from_counterpart": True} if other else None
    ads = db.q1("SELECT count(*) AS n, sum(impressions)::bigint AS views FROM ad_creatives WHERE app_id = ANY(%s)",
                ([app_id, app.get("counterpart_id")],))
    app["ads_count"], app["ads_views"] = ads["n"], ads["views"]
    app["ad_check"] = ad_checks([app["developer_id"]]).get(app["developer_id"]) if app.get("developer_id") and app["platform"] != "steam" else None
    app["google_ads"] = google_of([app["developer_id"]]).get(app["developer_id"], []) if app.get("developer_id") else []
    app["google_day"] = (google_about() or {}).get("day")
    app["lists"] = db.q("SELECT l.id, l.name, l.kind FROM list_items li JOIN lists l ON l.id=li.list_id WHERE li.app_id=%s", (app_id,))
    app["provenance"] = {
        "detail_fetched_at": app.get("detail_fetched_at"), "page_fetched_at": app.get("page_fetched_at"),
        "first_seen_at": app.get("first_seen_at"),
        "installs": "exact Google Play counter (store page)" if app.get("installs_exact") else (
            "SteamSpy owner range (estimate)" if app["platform"] == "steam" and app.get("installs_min") else "not published by the store"),
        "revenue": "not available from free sources",
    }
    return app


def latest_ranks(app_id: int) -> list[dict]:
    return db.q(
        """SELECT DISTINCT ON (r.country, r.chart, r.category) r.country, r.chart, r.category, r.captured_at,
                  array_position(r.app_ids, %s) AS rank
           FROM chart_runs r WHERE r.app_ids @> ARRAY[%s]::bigint[] AND r.captured_at > now() - interval '3 days'
           ORDER BY r.country, r.chart, r.category, r.captured_at DESC""", (app_id, app_id))


def app_history(app_id: int, days: int = 365) -> list[dict]:
    return db.q("""SELECT day, rating, rating_count, review_count, installs_min, installs_exact, price, version, metrics
                   FROM app_snapshots WHERE app_id=%s AND day >= current_date - %s::int ORDER BY day""", (app_id, days))


def app_ranks(app_id: int, days: int = 90, country: str | None = None) -> list[dict]:
    return db.q(
        """SELECT r.country, r.chart, r.category, date_trunc('hour', r.captured_at) AS t, min(array_position(r.app_ids, %s)) AS rank
           FROM chart_runs r WHERE r.app_ids @> ARRAY[%s]::bigint[] AND r.captured_at > now() - (%s || ' days')::interval
             AND (%s::text IS NULL OR r.country = %s) AND r.chart LIKE 'top_%%'
           GROUP BY 1, 2, 3, 4 ORDER BY 4""", (app_id, app_id, str(days), country, country))


def app_timeline(app_id: int, limit: int = 300) -> dict:
    return {
        "events": db.q("""SELECT id, kind, occurred_at, detected_at, old, new, source FROM app_events WHERE app_id=%s
                          ORDER BY occurred_at DESC LIMIT %s""", (app_id, limit)),
        "versions": db.q("SELECT version, released_at, notes, min_os, size_bytes, source FROM app_versions WHERE app_id=%s ORDER BY released_at DESC NULLS LAST", (app_id,)),
    }


def app_reviews(app_id: int, limit: int = 100, rating: int | None = None) -> dict:
    rows = db.q("""SELECT author, rating, title, body, version, country, created_at FROM reviews WHERE app_id=%s
                   AND (%s::int IS NULL OR rating=%s) ORDER BY created_at DESC NULLS LAST LIMIT %s""", (app_id, rating, rating, limit))
    dist = db.q("SELECT rating, count(*) AS n FROM reviews WHERE app_id=%s GROUP BY 1 ORDER BY 1", (app_id,))
    return {"items": rows, "distribution": dist}


def similar_apps(app_id: int, limit: int = 20) -> list[dict]:
    app = db.q1("SELECT tags, platform, extra FROM apps WHERE id=%s", (app_id,))
    if not app:
        return []
    store_similar = [x.get("store_id") for x in (app["extra"] or {}).get("similar", []) if x.get("store_id")]
    mech = [t for t in app["tags"] or [] if not t.startswith("theme_") and t not in ("puzzle", "hybrid_casual", "hyper_casual", "midcore")]
    return db.q(
        f"""SELECT {APP_COLS}, cardinality(ARRAY(SELECT unnest(a.tags) INTERSECT SELECT unnest(%s::text[]))) AS overlap,
                   (a.store_id = ANY(%s)) AS store_says_similar
            FROM {APP_FROM} WHERE a.id <> %s AND a.is_game AND (a.tags && %s OR a.store_id = ANY(%s))
            ORDER BY store_says_similar DESC, overlap DESC, a.rating_count DESC NULLS LAST LIMIT %s""",
        (mech or ["-"], store_similar, app_id, mech or ["-"], store_similar, limit))


# ---------------------------------------------------------------------------------- developers
def search_developers(p: dict, limit: int = 50, offset: int = 0) -> dict:
    w, a = [], []
    if q := (p.get("q") or "").strip():
        w.append("(d.name ILIKE %s OR d.store_dev_id = %s OR d.website ILIKE %s)")
        a += [f"%{q}%", q, f"%{q}%"]
    if plats := _arr(p.get("platform")):
        w.append("d.platform = ANY(%s)")
        a.append(plats)
    if cc := _arr(p.get("country")):
        w.append("d.country = ANY(%s)")
        a.append([c.upper() for c in cc])
    if p.get("starred") in (True, "true", "1"):
        w.append("d.starred")
    if p.get("watched") in (True, "true", "1"):
        w.append("d.watched")
    if p.get("publisher_id"):
        w.append("d.publisher_id = %s")
        a.append(int(p["publisher_id"]))
    if p.get("linked") in (True, "true", "1"):
        w.append("d.publisher_id IS NOT NULL")
    if p.get("games_only", True) not in (False, "false", "0"):
        w.append("d.is_game_dev")
    where = ("WHERE " + " AND ".join(w)) if w else ""
    sort = {"games": "d.game_count DESC", "name": "d.name", "recent": "last_release DESC NULLS LAST"}.get(p.get("sort") or "games", "d.game_count DESC")
    total = db.val(f"SELECT count(*) FROM developers d {where}", a)
    items = db.q(f"""SELECT d.id, d.platform, d.store_dev_id, d.name, d.website, d.email, d.country, d.starred, d.watched,
                            d.app_count, d.game_count, d.publisher_score, p.name AS publisher, p.slug AS publisher_slug,
                            (SELECT max(released_at) FROM apps WHERE developer_id=d.id) AS last_release,
                            (SELECT max(store_updated_at) FROM apps WHERE developer_id=d.id) AS last_update
                     FROM developers d LEFT JOIN publishers p ON p.id=d.publisher_id {where}
                     ORDER BY {sort} LIMIT %s OFFSET %s""", [*a, min(int(limit), 500), int(offset)])
    return {"total": total, "items": items}


def get_developer(dev_id: int) -> dict | None:
    d = db.q1("""SELECT d.*, p.name AS publisher, p.slug AS publisher_slug FROM developers d
                 LEFT JOIN publishers p ON p.id=d.publisher_id WHERE d.id=%s""", (dev_id,))
    if not d:
        return None
    d["apps"] = db.q(f"SELECT {APP_COLS} FROM {APP_FROM} WHERE a.developer_id=%s ORDER BY a.released_at DESC NULLS LAST", (dev_id,))
    d["evidence"] = db.q("""SELECT e.kind, e.weight, e.detail, e.detected_at, p.name AS publisher, p.slug FROM publisher_evidence e
                            JOIN publishers p ON p.id=e.publisher_id WHERE e.developer_id=%s ORDER BY e.weight DESC""", (dev_id,))
    d["transfers"] = db.q("""SELECT e.occurred_at, e.old, e.new, a.title, a.platform, a.store_id FROM app_events e JOIN apps a ON a.id=e.app_id
                             WHERE e.kind='developer_change' AND ((e.old->>'id')::bigint=%s OR (e.new->>'id')::bigint=%s)
                             ORDER BY e.occurred_at DESC""", (dev_id, dev_id))
    dom = None
    if d.get("website"):
        from .sources.appads import domain_of
        dom = domain_of(d["website"])
    d["app_ads_txt"] = db.q1("SELECT domain, fetched_at, http_status, jsonb_array_length(lines) AS line_count, variables, error FROM app_ads_txt WHERE domain=%s", (dom,)) if dom else None
    d["google_ads"] = google_of([dev_id]).get(dev_id, [])
    d["google_day"] = (google_about() or {}).get("day")
    return d


# ---------------------------------------------------------------------------------- publishers
def list_publishers() -> list[dict]:
    return db.q("""SELECT p.id, p.slug, p.name, p.domains, p.sdk_markers, p.starred, p.kind,
                          (SELECT count(*) FROM developers d WHERE d.publisher_id=p.id) AS studios,
                          (SELECT count(*) FROM apps a JOIN developers d ON d.id=a.developer_id WHERE d.publisher_id=p.id AND a.is_game) AS games,
                          (SELECT count(*) FROM apps a JOIN developers d ON d.id=a.developer_id WHERE d.publisher_id=p.id AND a.is_game
                             AND a.released_at >= current_date - 30 AND a.released_at <= current_date) AS launches_30d,
                          (SELECT count(*) FROM publisher_evidence e WHERE e.publisher_id=p.id) AS evidence
                   FROM publishers p ORDER BY launches_30d DESC, games DESC, p.name""")


def get_publisher(slug: str) -> dict | None:
    p = db.q1("SELECT * FROM publishers WHERE slug=%s", (slug,))
    if not p:
        return None
    p["studios"] = db.q("""SELECT d.id, d.platform, d.name, d.country, d.game_count, d.publisher_score,
                                  (SELECT max(released_at) FROM apps WHERE developer_id=d.id) AS last_release,
                                  (SELECT json_agg(json_build_object('kind', e.kind, 'weight', e.weight, 'detail', e.detail))
                                   FROM publisher_evidence e WHERE e.developer_id=d.id AND e.publisher_id=%s) AS evidence
                           FROM developers d WHERE d.publisher_id=%s ORDER BY last_release DESC NULLS LAST""", (p["id"], p["id"]))
    p["candidates"] = db.q("""SELECT d.id, d.platform, d.name, d.publisher_score, json_agg(json_build_object('kind', e.kind, 'weight', e.weight, 'detail', e.detail)) AS evidence
                              FROM publisher_evidence e JOIN developers d ON d.id=e.developer_id
                              WHERE e.publisher_id=%s AND d.publisher_id IS NULL GROUP BY d.id ORDER BY max(e.weight) DESC LIMIT 50""", (p["id"],))
    p["recent_launches"] = db.q(f"""SELECT {APP_COLS} FROM {APP_FROM} WHERE d.publisher_id=%s AND a.is_game
                                    ORDER BY a.released_at DESC NULLS LAST LIMIT 60""", (p["id"],))
    p["recent_updates"] = db.q("""SELECT e.occurred_at, e.old, e.new, a.id AS app_id, a.title, a.platform, a.store_id, a.icon_url
                                  FROM app_events e JOIN apps a ON a.id=e.app_id JOIN developers d ON d.id=a.developer_id
                                  WHERE d.publisher_id=%s AND e.kind='version_update' ORDER BY e.occurred_at DESC LIMIT 60""", (p["id"],))
    p["tag_mix"] = db.q("""SELECT t AS tag, count(*) AS n FROM apps a JOIN developers d ON d.id=a.developer_id, unnest(a.tags) t
                           WHERE d.publisher_id=%s AND a.is_game GROUP BY 1 ORDER BY 2 DESC LIMIT 20""", (p["id"],))
    return p


# ---------------------------------------------------------------------------------- charts
def chart_options() -> list[dict]:
    return db.q("""SELECT platform, country, chart, category, max(captured_at) AS last, count(*) AS runs
                   FROM chart_runs GROUP BY 1,2,3,4 ORDER BY 1,2,3,4""")


def top_chart(platform: str, country: str, chart: str, category: str, at: datetime | None = None, limit: int = 200) -> dict:
    run = db.q1("""SELECT * FROM chart_runs WHERE platform=%s AND country=%s AND chart=%s AND category=%s
                   AND (%s::timestamptz IS NULL OR captured_at <= %s) ORDER BY captured_at DESC LIMIT 1""",
                (platform, country, chart, category, at, at))
    if not run:
        return {"run": None, "items": []}
    prev = db.q1("""SELECT app_ids, captured_at FROM chart_runs WHERE platform=%s AND country=%s AND chart=%s AND category=%s
                    AND captured_at <= %s - interval '20 hours' ORDER BY captured_at DESC LIMIT 1""",
                 (platform, country, chart, category, run["captured_at"]))
    prev_rank = {aid: i + 1 for i, aid in enumerate(prev["app_ids"])} if prev else {}
    ids = run["app_ids"][:limit]
    apps = {r["id"]: r for r in db.q(f"SELECT {APP_COLS} FROM {APP_FROM} WHERE a.id = ANY(%s)", (ids,))}
    items = []
    for i, aid in enumerate(ids):
        a = apps.get(aid)
        if not a:
            continue
        pr = prev_rank.get(aid)
        items.append({"rank": i + 1, "prev_rank": pr, "delta": (pr - (i + 1)) if pr else None, "is_new": bool(prev) and pr is None, **a})
    return {"run": {k: run[k] for k in ("id", "platform", "country", "chart", "category", "captured_at", "source")},
            "previous_at": prev["captured_at"] if prev else None, "items": items}


def top_movers(platform: str = "ios", country: str = "us", chart: str = "top_free", category: str = "6014", days: int = 1,
               limit: int = 30, hours: int | None = None) -> dict:
    """Rank changes between the newest chart run and the newest run at least `days` (or `hours`) older.

    Young databases do not have that much history yet: then the oldest run at least an hour older is used and the
    result says so (`partial`, `full_from`), instead of showing nothing."""
    now = db.q1("""SELECT app_ids, captured_at FROM chart_runs WHERE platform=%s AND country=%s AND chart=%s AND category=%s
                   ORDER BY captured_at DESC LIMIT 1""", (platform, country, chart, category))
    if not now:
        return {"climbers": [], "fallers": [], "new": [], "dropped": [], "note": "no chart data yet"}
    window = timedelta(hours=hours) if hours else timedelta(days=days)
    slack = timedelta(hours=4) if window >= timedelta(days=1) else timedelta(minutes=10)  # runs drift a little
    label = f"{hours} hour" if hours else f"{days} day"
    label += "" if (hours or days) == 1 else "s"
    then = db.q1("""SELECT app_ids, captured_at FROM chart_runs WHERE platform=%s AND country=%s AND chart=%s AND category=%s
                    AND captured_at <= %s ORDER BY captured_at DESC LIMIT 1""",
                 (platform, country, chart, category, now["captured_at"] - (window - slack)))
    partial = None
    if not then:
        then = db.q1("""SELECT app_ids, captured_at FROM chart_runs WHERE platform=%s AND country=%s AND chart=%s AND category=%s
                        AND captured_at <= %s ORDER BY captured_at LIMIT 1""",
                     (platform, country, chart, category, now["captured_at"] - timedelta(minutes=50)))
        if not then:
            return {"climbers": [], "fallers": [], "new": [], "dropped": [], "captured_at": now["captured_at"],
                    "note": "Only one capture of this chart so far: movers need two. US game charts are captured "
                            "hourly, the other markets and genres once a day."}
        partial = {"window": label, "full_from": then["captured_at"] + window - slack}
    r_now = {a: i + 1 for i, a in enumerate(now["app_ids"])}
    r_then = {a: i + 1 for i, a in enumerate(then["app_ids"])}
    ids = list(set(r_now) | set(r_then))
    apps = {r["id"]: r for r in db.q(f"SELECT {APP_COLS} FROM {APP_FROM} WHERE a.id = ANY(%s)", (ids,))}
    moves = [{"rank": r_now[a], "prev_rank": r_then[a], "delta": r_then[a] - r_now[a], **apps[a]} for a in r_now if a in r_then and a in apps]
    return {
        "captured_at": now["captured_at"], "compared_to": then["captured_at"], "partial": partial,
        "climbers": sorted([m for m in moves if m["delta"] > 0], key=lambda m: -m["delta"])[:limit],
        "fallers": sorted([m for m in moves if m["delta"] < 0], key=lambda m: m["delta"])[:limit],
        "new": [{"rank": r_now[a], **apps[a]} for a in now["app_ids"] if a not in r_then and a in apps][:limit],
        "dropped": [{"prev_rank": r_then[a], **apps[a]} for a in then["app_ids"] if a not in r_now and a in apps][:limit],
    }


def install_movers(days: int = 7, limit: int = 100, p: dict | None = None) -> list[dict]:
    from .analysis.opportunity import rising_apps
    rows = [r for r in rising_apps(days, 500) if r["platform"] == "android"]
    ids = [r["app_id"] for r in rows]
    apps = {r["id"]: r for r in db.q(f"SELECT {APP_COLS} FROM {APP_FROM} WHERE a.id = ANY(%s)", (ids,))}
    out = []
    for r in rows:
        if r["app_id"] in apps:
            out.append({**apps[r["app_id"]], **r["evidence"], "score": r["score"]})
    return out[:limit]


# ---------------------------------------------------------------------------------- feeds
def release_days(p: dict, days: int = 14) -> list[dict]:
    w, a = _where({**p, "released_within_days": days})
    return db.q(f"""SELECT a.released_at AS day, a.platform, count(*) AS n FROM {APP_FROM} WHERE {' AND '.join(w)}
                    GROUP BY 1, 2 ORDER BY 1 DESC""", a)


def upcoming_days(p: dict) -> list[dict]:
    w, a = _where({**p, "upcoming": "true"})
    return db.q(f"""SELECT a.released_at AS day, a.platform, count(*) AS n FROM {APP_FROM} WHERE {' AND '.join(w)}
                    GROUP BY 1, 2 ORDER BY 1 LIMIT 300""", a)


def upcoming_count() -> int:
    return db.val("SELECT count(*) FROM apps WHERE is_game AND released_at > current_date") or 0


def events_feed(kinds: list[str], p: dict, limit: int = 100, offset: int = 0) -> dict:
    w, a = _where({**p, "type": p.get("type") or "games"})
    w = ["e.kind = ANY(%s)", *w]
    a = [kinds, *a]
    if p.get("since_days"):
        w.append("e.occurred_at > now() - (%s || ' days')::interval")
        a.append(str(int(p["since_days"])))
    where = " AND ".join(w)
    total = db.val(f"SELECT count(*) FROM app_events e JOIN {APP_FROM} ON a.id=e.app_id WHERE {where}", a)
    items = db.q(f"""SELECT e.id AS event_id, e.kind, e.occurred_at, e.detected_at, e.old, e.new, {APP_COLS}
                     FROM app_events e JOIN {APP_FROM} ON a.id=e.app_id WHERE {where}
                     ORDER BY e.occurred_at DESC, e.id DESC LIMIT %s OFFSET %s""", [*a, min(int(limit), 500), int(offset)])
    return {"total": total, "items": items}


def transfers(p: dict, limit: int = 100, offset: int = 0) -> dict:
    return events_feed(["developer_change"], {**p, "type": p.get("type") or "all"}, limit, offset)


# ---------------------------------------------------------------------------------- catalog
def tag_list() -> list[dict]:
    return db.q("""SELECT t.slug, t.name, t.kind, coalesce(c.n, 0) AS games, coalesce(c.recent, 0) AS launches_30d
                   FROM tags t LEFT JOIN (SELECT tag, count(*) AS n, count(*) FILTER (WHERE a.released_at >= current_date - 30 AND a.released_at <= current_date) AS recent
                                          FROM apps a, unnest(a.tags) tag WHERE a.is_game GROUP BY tag) c ON c.tag=t.slug
                   ORDER BY t.kind, games DESC""")


def categories() -> list[dict]:
    return db.q("""SELECT platform, genre, genre_id, count(*) AS n FROM apps WHERE is_game AND genre IS NOT NULL
                   GROUP BY 1,2,3 ORDER BY 1, n DESC""")


def store_tag_list(limit: int = 200) -> list[dict]:
    return db.q("""SELECT t AS tag, count(*) AS n FROM apps a, unnest(a.store_tags) t WHERE a.is_game GROUP BY 1 ORDER BY 2 DESC LIMIT %s""", (limit,))


# ---------------------------------------------------------------------------------- pulse
def pulse(days: int = 30) -> dict:
    return {
        "releases": db.q("""SELECT released_at AS day, platform, count(*) AS n FROM apps WHERE is_game AND released_at >= current_date - %s::int
                            AND released_at <= current_date GROUP BY 1,2 ORDER BY 1""", (days,)),
        "updates": db.q("""SELECT e.occurred_at::date AS day, a.platform, count(*) AS n FROM app_events e JOIN apps a ON a.id=e.app_id
                           WHERE e.kind='version_update' AND a.is_game AND e.occurred_at >= current_date - %s::int GROUP BY 1,2 ORDER BY 1""", (days,)),
        "transfers": db.q("""SELECT detected_at::date AS day, count(*) AS n FROM app_events WHERE kind='developer_change'
                             AND detected_at >= current_date - %s::int GROUP BY 1 ORDER BY 1""", (days,)),
        "tag_trend": db.q("""SELECT date_trunc('week', released_at)::date AS week, t AS tag, count(*) AS n
                             FROM apps a, unnest(a.tags) t WHERE a.is_game AND released_at >= current_date - %s::int
                             AND released_at <= current_date AND t NOT IN ('puzzle', 'hybrid_casual', 'hyper_casual', 'midcore') AND t NOT LIKE 'theme_%%'
                             GROUP BY 1,2 ORDER BY 1""", (max(days, 56),)),
        "top_tags_recent": db.q("""SELECT t AS tag, count(*) AS n FROM apps a, unnest(a.tags) t WHERE a.is_game
                                   AND released_at >= current_date - 14 AND released_at <= current_date AND t NOT IN ('puzzle', 'hybrid_casual', 'hyper_casual', 'midcore')
                                   AND t NOT LIKE 'theme_%%' GROUP BY 1 ORDER BY 2 DESC LIMIT 20"""),
        "collection_started": db.val("SELECT min(first_seen_at)::date FROM apps"),
        "current_week": db.val("SELECT date_trunc('week', current_date)::date"),  # tag_trend's last week is partial
        "publisher_launches": db.q("""SELECT p.name, p.slug, count(*) AS n FROM apps a JOIN developers d ON d.id=a.developer_id
                                      JOIN publishers p ON p.id=d.publisher_id WHERE a.is_game AND a.released_at >= current_date - %s::int
                                      AND a.released_at <= current_date GROUP BY 1,2 ORDER BY 3 DESC LIMIT 20""", (days,)),
        "dev_countries": db.q("""SELECT d.country, count(*) AS n FROM apps a JOIN developers d ON d.id=a.developer_id
                                 WHERE a.is_game AND a.released_at >= current_date - %s::int AND a.released_at <= current_date
                                 AND d.country IS NOT NULL
                                 GROUP BY 1 ORDER BY 2 DESC LIMIT 20""", (days,)),
        "chart_churn": db.q("""WITH r AS (SELECT captured_at::date AS day, app_ids, row_number() OVER (PARTITION BY captured_at::date ORDER BY captured_at DESC) AS rn
                                          FROM chart_runs WHERE platform='ios' AND country='us' AND chart='top_free' AND category='6014'
                                          AND captured_at >= current_date - %s::int)
                               SELECT a.day, cardinality(ARRAY(SELECT unnest(a.app_ids) EXCEPT SELECT unnest(b.app_ids))) AS new_entries
                               FROM r a JOIN r b ON b.day = a.day - 1 AND b.rn = 1 WHERE a.rn = 1 ORDER BY a.day""", (days,)),
    }


# ---------------------------------------------------------------------------------- ads / xray
AD_COLS = """c.id, c.source, c.network, c.advertiser, c.format, c.countries, c.platforms, c.first_seen, c.last_seen, c.status,
  c.impressions, c.impressions_gain, c.gain_since, c.ads, c.playable_url, c.media_url, c.thumb_url, c.landing_url, c.view_url,
  c.title, c.body, c.app_id, c.fetched_at"""
AD_SORTS = {
    "views": "c.impressions DESC NULLS LAST, c.last_seen DESC NULLS LAST, c.id DESC",
    # views added per day: the time between two checks differs from studio to studio
    "growth": "c.impressions_gain::float / greatest(1, (c.fetched_at AT TIME ZONE 'UTC')::date - c.gain_since) DESC NULLS LAST, "
              "c.impressions DESC NULLS LAST, c.id DESC",
    "newest": "c.first_seen DESC NULLS LAST, c.impressions DESC NULLS LAST, c.id DESC",
}


def ads(p: dict, limit: int = 60, offset: int = 0) -> dict:
    """Ad creatives. app_id also finds the ads of the game's version on the other store."""
    w, a = ["true"], []
    if p.get("app_id"):
        w.append("c.app_id IN (SELECT unnest(ARRAY[id, counterpart_id]) FROM apps WHERE id = %s)")
        a.append(int(p["app_id"]))
    for key in ("network", "format", "source", "status"):
        if p.get(key):
            w.append(f"c.{key} = %s")
            a.append(p[key])
    if q := (p.get("q") or "").strip():
        w.append("(c.advertiser ILIKE %s OR c.title ILIKE %s OR c.body ILIKE %s OR ap.title ILIKE %s)")
        a += [f"%{q}%"] * 4
    if p.get("country"):
        w.append("%s = ANY(c.countries)")
        a.append(p["country"])
    if p.get("days"):
        w.append("c.first_seen >= current_date - %s::int")
        a.append(int(p["days"]))
    if p.get("playable") in (True, "true", "1"):
        w.append("c.playable_url IS NOT NULL")
    if p.get("linked") in (True, "true", "1"):
        w.append("c.app_id IS NOT NULL")
    source = "ad_creatives c LEFT JOIN apps ap ON ap.id = c.app_id WHERE " + " AND ".join(w)
    total = db.val(f"SELECT count(*) FROM {source}", a)
    items = db.q(f"""SELECT {AD_COLS}, ap.title AS app_title, ap.platform AS app_platform, ap.store_id AS app_store_id,
                            ap.icon_url AS app_icon FROM {source}
                     ORDER BY {AD_SORTS.get(p.get("sort") or "views", AD_SORTS["views"])} LIMIT %s OFFSET %s""",
                 [*a, min(int(limit), 200), int(offset)])
    from .sources.ads import with_media_status
    return {"total": total, "items": [with_media_status(x) for x in items], "coverage": ad_coverage()}


def ad_coverage() -> list[dict]:
    """Creatives per source and network; `linked`: those of tracked games."""
    return db.q("""SELECT source, network, count(*) AS n, count(app_id) AS linked, count(DISTINCT app_id) AS games,
                          max(last_seen) AS newest, max(fetched_at) AS checked_at FROM ad_creatives GROUP BY 1, 2 ORDER BY 3 DESC""")


def publisher_ad_names() -> list[str]:
    """Names under which the known publishers are searched in ad libraries."""
    from .sources import snap
    rows = db.q("SELECT name, account_names FROM publishers ORDER BY name")
    return [t for p in rows for t in snap.search_terms(p["name"], *(p["account_names"] or []))]


def ad_checks(developer_ids: list[int] | None = None) -> dict[int, dict]:
    """What the search of Snapchat's Ads Gallery covers, per studio (None = all): the names searched for the studio and
    its publisher, the time of the oldest search (None while a name waits for its first one), the ads these companies
    have there and whether every one was read."""
    from .sources import snap
    studios = db.q("""SELECT d.id, d.name, coalesce(d.extra->>'seller_name', d.extra->>'legal_name') AS legal, p.name AS publisher, p.account_names
                      FROM developers d LEFT JOIN publishers p ON p.id = d.publisher_id
                      WHERE %s::bigint[] IS NULL OR d.id = ANY(%s)""", (developer_ids, developer_ids))
    known = publisher_ad_names()
    names = {s["id"]: list({t.lower(): t for t in snap.search_terms(s["name"], s["legal"], covered_by=known)
                            + snap.search_terms(s["publisher"], *(s["account_names"] or []))}.values()) for s in studios}
    done = {r["term"]: r for r in db.q(
        "SELECT term, checked_at, found, complete FROM ad_searches WHERE source=%s AND error IS NULL AND term = ANY(%s)",
        (snap.SOURCE, list({t.lower() for terms in names.values() for t in terms})))}
    out = {}
    for dev_id, terms in names.items():
        rows = [done.get(t.lower()) for t in terms]
        out[dev_id] = {"names": terms, "checked_at": min(r["checked_at"] for r in rows) if rows and all(rows) else None,
                       "found": sum(r["found"] for r in rows if r), "complete": all(r["complete"] for r in rows if r)}
    return out


def get_ad(ad_id: int) -> dict | None:
    from .sources.ads import with_media_status
    ad = db.q1("""SELECT c.*, ap.title AS app_title, ap.platform AS app_platform, ap.store_id AS app_store_id, ap.icon_url AS app_icon
                  FROM ad_creatives c LEFT JOIN apps ap ON ap.id=c.app_id WHERE c.id=%s""", (ad_id,))
    return with_media_status(ad) if ad else None


# ---------------------------------------------------------------------------------- ads on Google
# Companies with ads about games on Google (job google_ads). Google does not say which game an ad is for.
GOOGLE_COLS = """g.id, g.name, g.legal_name, g.country, g.ads, g.running, g.new, g.new_before, g.views_min, g.views_max, g.play_views,
  g.first_day, g.last_day, g.formats, ARRAY(SELECT key FROM jsonb_each_text(g.countries) ORDER BY value::int DESC, key) AS countries"""
GOOGLE_SORTS = {
    "running": "g.running DESC, g.views_min DESC, g.id",
    "new": "g.new DESC, g.running DESC, g.id",
    "growth": "g.new - g.new_before DESC, g.new DESC, g.id",
    "play": "g.play_views DESC, g.running DESC, g.id",
    "started": "g.first_day DESC, g.running DESC, g.id",
}
GOOGLE_GAMES = 4  # games shown per company
# The studio accounts and the biggest games of each company; the iOS and the Android version of a game count as one.
GOOGLE_LINKS = f"""
    SELECT g.id AS advertiser_id, st.studios, gm.games FROM google_advertisers g
    LEFT JOIN LATERAL (SELECT array_agg(d.id ORDER BY d.game_count DESC, d.id) AS studios FROM google_advertiser_studios s
                       JOIN developers d ON d.id = s.developer_id WHERE s.advertiser_id = g.id) st ON true
    LEFT JOIN LATERAL (SELECT array_agg(id ORDER BY rating_count DESC NULLS LAST, id) AS games FROM (
                         SELECT id, rating_count FROM (
                           SELECT DISTINCT ON (least(a.id, coalesce(a.counterpart_id, a.id))) a.id, a.rating_count
                           FROM google_advertiser_studios s JOIN apps a ON a.developer_id = s.developer_id
                           WHERE s.advertiser_id = g.id AND a.is_game AND a.status = 'active'
                           ORDER BY least(a.id, coalesce(a.counterpart_id, a.id)), a.rating_count DESC NULLS LAST) one
                         ORDER BY rating_count DESC NULLS LAST, id LIMIT {GOOGLE_GAMES}) top) gm ON true"""


def google_about() -> dict | None:
    """The read of Google's files that the numbers come from: `day` of the data, ads and advertisers in it."""
    return db.val("SELECT value FROM kv WHERE key = 'google_ads'")


def _google_links(rows: list[dict]) -> list[dict]:
    """Adds `studios` (our studio accounts of the company) and `games` (its biggest ones) to rows of google_advertisers."""
    links = {r["advertiser_id"]: r for r in db.q(f"{GOOGLE_LINKS} WHERE g.id = ANY(%s)", ([r["id"] for r in rows],))}
    studios = {d["id"]: d for d in db.q("SELECT id, name, platform, game_count FROM developers WHERE id = ANY(%s)",
                                        ([i for x in links.values() for i in x["studios"] or []],))}
    games = {a["id"]: a for a in db.q("SELECT id, title, platform, icon_url FROM apps WHERE id = ANY(%s)",
                                      ([i for x in links.values() for i in x["games"] or []],))}
    for r in rows:
        x = links[r["id"]]
        r["studios"], r["games"] = [studios[i] for i in x["studios"] or []], [games[i] for i in x["games"] or []]
    return rows


def google_companies(p: dict, limit: int | None = 50, offset: int = 0) -> dict:
    """Companies whose ads about games Google showed in the last 30 days (limit None = all of them). q also finds the names
    of their studios and games. `countries` are the codes of the countries where ads run, most ads first."""
    w, a = ["g.month > 0"], []
    if q := (p.get("q") or "").strip():
        w.append("""(g.name ILIKE %s OR g.legal_name ILIKE %s OR g.id IN (
                       SELECT s.advertiser_id FROM google_advertiser_studios s JOIN developers d ON d.id = s.developer_id
                       LEFT JOIN apps ap ON ap.developer_id = d.id AND ap.is_game WHERE d.name ILIKE %s OR ap.title ILIKE %s))""")
        a += [f"%{q}%"] * 4
    if p.get("country"):
        w.append("g.countries ? %s")
        a.append(p["country"].upper())
    if p.get("days"):
        w.append("g.first_day > g.day - %s::int")
        a.append(int(p["days"]))
    if p.get("linked") in (True, "true", "1"):
        w.append("EXISTS (SELECT 1 FROM google_advertiser_studios s WHERE s.advertiser_id = g.id)")
    where = " AND ".join(w)
    items = db.q(f"""SELECT {GOOGLE_COLS} FROM google_advertisers g WHERE {where}
                     ORDER BY {GOOGLE_SORTS.get(p.get("sort") or "running", GOOGLE_SORTS["running"])} LIMIT %s OFFSET %s""",
                 [*a, None if limit is None else min(int(limit), 200), int(offset)])
    return {"total": db.val(f"SELECT count(*) FROM google_advertisers g WHERE {where}", a), "items": _google_links(items),
            "about": google_about()}


def google_all(company_ids: list[str] | None = None) -> list[dict]:
    """Companies (None = all) with everything kept of them: also their months, places, accounts at Google and top ads.
    Here `countries` counts the running ads per country."""
    return _google_links(db.q("SELECT * FROM google_advertisers WHERE %(ids)s::text[] IS NULL OR id = ANY(%(ids)s) ORDER BY id",
                              {"ids": company_ids}))


def google_company(company_id: str) -> dict | None:
    return next(iter(google_all([company_id])), None)


def google_of(developer_ids: list[int] | None = None) -> dict[int, list[dict]]:
    """Companies with ads on Google per studio (None = all): first the studio's own, then those of its publisher's own
    accounts, with the publisher's name in `via`."""
    out: dict[int, dict[str, dict]] = defaultdict(dict)
    for r in db.q("""
            SELECT s.developer_id AS studio, g.id, g.name, g.running, g.ads, NULL AS via
            FROM google_advertiser_studios s JOIN google_advertisers g ON g.id = s.advertiser_id
            WHERE %(ids)s::bigint[] IS NULL OR s.developer_id = ANY(%(ids)s)
            UNION ALL
            SELECT DISTINCT d.id, g.id, g.name, g.running, g.ads, p.name
            FROM developers d JOIN publishers p ON p.id = d.publisher_id
            JOIN publisher_evidence e ON e.publisher_id = p.id AND e.kind = 'account_name'
            JOIN google_advertiser_studios s ON s.developer_id = e.developer_id JOIN google_advertisers g ON g.id = s.advertiser_id
            WHERE %(ids)s::bigint[] IS NULL OR d.id = ANY(%(ids)s)
            ORDER BY via NULLS FIRST, running DESC, id""", {"ids": developer_ids}):
        out[r.pop("studio")].setdefault(r["id"], r)
    return {i: list(x.values()) for i, x in out.items()}


def xray_reports(p: dict, limit: int = 50, offset: int = 0) -> dict:
    w, a = ["true"], []
    if sdks := _arr(p.get("sdk")):
        w.append("r.id IN (SELECT report_id FROM xray_sdks WHERE sdk = ANY(%s))")
        a.append(sdks)
    if p.get("engine"):
        w.append("r.engine ILIKE %s")
        a.append(f"%{p['engine']}%")
    if p.get("app_id"):
        w.append("r.app_id = %s")
        a.append(int(p["app_id"]))
    if p.get("status"):
        w.append("r.status = %s")
        a.append(p["status"])
    if q := (p.get("q") or "").strip():
        w.append("(r.package ILIKE %s OR ap.title ILIKE %s)")
        a += [f"%{q}%", f"%{q}%"]
    where = " AND ".join(w)
    total = db.val(f"SELECT count(*) FROM xray_reports r LEFT JOIN apps ap ON ap.id=r.app_id WHERE {where}", a)
    items = db.q(f"""SELECT r.id, r.app_id, r.package, r.version_name, r.status, r.mode, r.engine, r.engine_version, r.scripting_backend,
                            r.sdk_count, r.created_at, r.finished_at, r.error, ap.title, ap.icon_url, ap.platform, ap.store_id,
                            (SELECT array_agg(sdk ORDER BY sdk) FROM xray_sdks WHERE report_id=r.id) AS sdks
                     FROM xray_reports r LEFT JOIN apps ap ON ap.id=r.app_id WHERE {where}
                     ORDER BY r.created_at DESC LIMIT %s OFFSET %s""", [*a, min(int(limit), 200), int(offset)])
    return {"total": total, "items": items}


def xray_report(report_id: int) -> dict | None:
    r = db.q1("""SELECT r.*, ap.title, ap.icon_url, ap.platform, ap.store_id FROM xray_reports r LEFT JOIN apps ap ON ap.id=r.app_id
                 WHERE r.id=%s""", (report_id,))
    if r:
        r["sdks"] = db.q("SELECT sdk, category, evidence FROM xray_sdks WHERE report_id=%s ORDER BY category, sdk", (report_id,))
        r["previous"] = db.q1("""SELECT id, version_name, (SELECT array_agg(sdk) FROM xray_sdks WHERE report_id=x.id) AS sdks
                                 FROM xray_reports x WHERE x.app_id=%s AND x.id < %s AND x.status='done' ORDER BY x.id DESC LIMIT 1""",
                              (r["app_id"], report_id)) if r.get("app_id") else None
    return r


def xray_integrations() -> list[dict]:
    return db.q("""SELECT s.sdk, s.category, count(DISTINCT r.id) AS reports, count(DISTINCT r.app_id) AS apps
                   FROM xray_sdks s JOIN xray_reports r ON r.id=s.report_id WHERE r.status='done'
                   GROUP BY 1,2 ORDER BY apps DESC, s.sdk""")


# ---------------------------------------------------------------------------------- overview
def overview() -> dict:
    counts = db.q1("""SELECT
        count(*) FILTER (WHERE platform='ios') AS ios, count(*) FILTER (WHERE platform='android') AS android,
        count(*) FILTER (WHERE platform='steam') AS steam, count(*) FILTER (WHERE is_game) AS games,
        count(*) FILTER (WHERE is_game AND released_at = current_date) AS new_today,
        count(*) FILTER (WHERE is_game AND released_at >= current_date - 7 AND released_at <= current_date) AS new_7d,
        count(*) FILTER (WHERE is_game AND released_at > current_date) AS upcoming,
        count(*) FILTER (WHERE is_game AND released_at = current_date - 1) AS new_yesterday,
        count(*) FILTER (WHERE detail_fetched_at IS NOT NULL) AS enriched,
        count(*) FILTER (WHERE status='removed') AS removed
        FROM apps""")
    counts["developers"] = db.val("SELECT count(*) FROM developers")
    counts["linked_studios"] = db.val("SELECT count(*) FROM developers WHERE publisher_id IS NOT NULL")
    counts["updates_today"] = db.val("SELECT count(*) FROM app_events WHERE kind='version_update' AND occurred_at >= current_date")
    counts["transfers_7d"] = db.val("SELECT count(*) FROM app_events WHERE kind='developer_change' AND detected_at >= current_date - 7")
    counts["ads"] = db.val("SELECT count(*) FROM ad_creatives")
    counts["xray_reports"] = db.val("SELECT count(*) FROM xray_reports WHERE status='done'")
    counts["chart_runs_24h"] = db.val("SELECT count(*) FROM chart_runs WHERE captured_at > now() - interval '24 hours'")
    counts["snapshot_days"] = db.val("SELECT count(DISTINCT day) FROM app_snapshots")
    counts["queue_pending"] = db.val("SELECT count(*) FROM discovery_queue WHERE outcome IS NULL")
    return counts


def admin_health() -> dict:
    from .jobs import JOBS
    last = {r["job"]: r for r in db.q("""SELECT DISTINCT ON (job) job, status, started_at, finished_at, stats, error, trigger
                                         FROM job_runs ORDER BY job, started_at DESC""")}
    last_ok = {r["job"]: r["t"] for r in db.q("SELECT job, max(finished_at) AS t FROM job_runs WHERE status IN ('ok','partial') GROUP BY 1")}
    jobs = [{"name": n, "desc": j.desc, "group": j.group, "schedule": j.schedule, "last": last.get(n), "last_ok_at": last_ok.get(n)}
            for n, j in JOBS.items()]
    du = shutil.disk_usage(config.DATA_DIR)
    return {
        "jobs": jobs,
        "sources": db.q("SELECT * FROM source_health ORDER BY source"),
        "db_size_mb": round((db.val("SELECT pg_database_size(current_database())") or 0) / 1e6, 1),
        "tables": db.q("""SELECT relname AS table, n_live_tup AS rows, pg_total_relation_size(relid) / 1000000 AS mb
                          FROM pg_stat_user_tables ORDER BY pg_total_relation_size(relid) DESC LIMIT 25"""),
        "disk_free_gb": round(du.free / 1e9, 1),
        "disk_guard_gb": config.DISK_MIN_FREE_GB,
        "backups": sorted([{"file": f.name, "mb": round(f.stat().st_size / 1e6, 1),
                            "at": datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc)} for f in config.BACKUP_DIR.glob("*.dump")],
                          key=lambda x: x["at"], reverse=True),
        "queue": db.q("SELECT platform, source, coalesce(outcome, 'pending') AS outcome, count(*) AS n FROM discovery_queue GROUP BY 1,2,3 ORDER BY 1,2,3"),
        "integrations": {
            "meta_ad_library": bool(config.META_ACCESS_TOKEN), "exodus": bool(config.EXODUS_TOKEN),
            "steam_catalog_key": bool(config.STEAM_API_KEY), "ai_provider": config.AI_PROVIDER,
            "extractor": (config.EXTRACTOR_DIR / "extract.sh").exists(), "google_ads": (google_about() or {}).get("day"),
        },
    }


def steam_overview() -> dict:
    lists = {}
    for chart in ("steam_weekly_top_sellers", "steam_new_releases", "steam_top_sellers", "steam_coming_soon", "steam_specials",
                  "steam_most_played", "steam_top_2weeks_players"):
        lists[chart] = top_chart("steam", config.STEAM_COUNTRY, chart, "games", limit=100)
    lists["by_owners"] = db.q(f"""SELECT {APP_COLS}, (s.metrics->>'owners_high')::bigint AS owners_high, (s.metrics->>'ccu')::bigint AS ccu
                                  FROM {APP_FROM} JOIN LATERAL (SELECT metrics FROM app_snapshots WHERE app_id=a.id ORDER BY day DESC LIMIT 1) s ON true
                                  WHERE a.platform='steam' AND s.metrics ? 'ccu' ORDER BY ccu DESC NULLS LAST LIMIT 50""")
    return lists


def showcase(p: dict, limit: int = 60, offset: int = 0) -> dict:
    res = search_apps({**p, "sort": p.get("sort") or "rank"}, limit, offset)
    ids = [r["id"] for r in res["items"]]
    shots = {r["id"]: r for r in db.q("SELECT id, screenshots, video_url, header_url FROM apps WHERE id = ANY(%s)", (ids,))}
    for it in res["items"]:
        s = shots.get(it["id"]) or {}
        it["screenshots"] = (s.get("screenshots") or [])[:6]
        it["header_url"] = s.get("header_url")
    res["ideas"] = db.q("SELECT id, title, pitch, tags, created_at FROM ideas WHERE in_showcase ORDER BY created_at DESC LIMIT 50")
    return res


def compare(app_ids: list[int]) -> list[dict]:
    out = []
    for aid in app_ids[:4]:
        a = get_app(aid)
        if a:
            a["history"] = app_history(aid, 180)
            a["ranks"] = app_ranks(aid, 90, "us")
            out.append(a)
    return out


def recent_days(n: int = 14) -> list[date]:
    return [date.today() - timedelta(days=i) for i in range(n)]
