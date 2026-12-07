"""Read-only website data for the cloud version (Docs/CLOUD.md).

`export(out)` writes the JSON files that the web app reads instead of the REST API when it is built with VITE_STATIC=1
(web/src/static.ts). Market data only: no users, sessions, API keys, watchlists, saved searches, alerts or AI runs,
and no folder paths of the machine that collected the data.

Layout (under `out/`):
  meta.json                   build time, newest collection, counts, shard sizes
  apps.json                   every app, columnar ({"fields": [...], "rows": [[...], ...]}): the list fields
                              (queries.APP_COLS) + gain_7d and X-Ray SDKs / engines. Search, New Releases, Updates,
                              charts, movers, studio and publisher pages join their rows with it in the browser, so
                              every other file carries app ids only.
  app/<id // 64>.json         {app id: {detail, history, ranks, more_ranks, timeline, reviews, ads}}; ads: the game's
                              GAME_ADS most seen creatives with their details
  devs.json, dev/<id // 512>.json   studios (columnar) and studio details (their apps come from apps.json)
  events.json                 app events of the last 30 days (no first_seen; version notes cut to 600 characters)
                              and every studio change, columnar
  charts/<platform>.<country>.<chart>.<category>.json   newest run, the run a day earlier and the runs each Movers
                              window compares with, as id lists (the browser computes ranks, deltas and movers)
  ads.json                    the Ad Library's list (columnar): per tracked game its most seen, fastest growing and new
                              creatives
  google-ads.json             companies with ads on Google in the last 30 days (columnar), google/<the third and fourth digit
                              of the company id>.json: {company id: everything about it}; their games are app ids
  installs/<days>.json, showcase.json, xray.json + xray/<id>.json, publishers.json + publisher/<slug>.json,
  overview.json, catalog.json, charts/options.json, radar/latest.json + radar/<day>.json, pulse/<days>.json,
  opportunities/<kind>.json, steam.json, ideas.json, health.json: the REST API's own answers, trimmed.
Rank history in app bundles is daily (best rank of the day) for the app's three best charts of the last 30 days.
"""
from __future__ import annotations

import json
import re
import shutil
import time
from bisect import bisect_right
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from . import config, db, queries

APP_SHARD = 64  # app ids per app/<id // 64>.json
DEV_SHARD = 512  # studio ids per dev/<id // 512>.json (studio ids are sparse)
HISTORY_DAYS = 365
RANK_DAYS = 30
RANK_SERIES = 3  # the web chart draws three rank lines at most
TIMELINE_EVENTS = 150
REVIEWS = 100
EVENT_DAYS = 30
NOTES_CHARS = 600
SHOWCASE_SIZE = 1500
GAME_ADS = 60  # creatives on a game's page, the most seen ones
LIBRARY_ADS = 12  # creatives per game in the Ad Library, by views and by growth
LIBRARY_NEW_DAYS = 60  # newer creatives are all listed there
AD_TEXT_CHARS = 400  # of an ad's text in that list, about what a card shows; the game's page has the whole text
INSTALL_DAYS = (3, 7, 14, 30)
PULSE_DAYS = (14, 30, 90)
OPPORTUNITY_KINDS = ("tag_combo", "niche_gap", "tag_momentum", "rising_app", "publisher_focus")
# The Movers page windows, keyed like its `days` select; the run choice follows queries.top_movers.
MOVER_WINDOWS = {"6h": timedelta(hours=6), "1": timedelta(days=1), "3": timedelta(days=3), "7": timedelta(days=7)}

APP_FIELDS = [c.strip().split(" AS ")[-1].split(".")[-1] for c in queries.APP_COLS.split(",")]
INDEX_FIELDS = APP_FIELDS + ["gain_7d", "sdks", "engine"]
DEV_FIELDS = ["id", "platform", "store_dev_id", "name", "website", "email", "country", "starred", "watched", "app_count",
              "game_count", "publisher_score", "publisher_id", "publisher", "publisher_slug", "is_game_dev",
              "last_release", "last_update"]
AD_FIELDS = [c.strip().removeprefix("c.") for c in queries.AD_COLS.split(",")] + ["media_expires_at", "media_expired"]
AD_DETAILS = ("names", "headlines", "cta", "languages", "views", "story")  # parts of ad_creatives.raw shown for one ad
EVENT_FIELDS = ["event_id", "kind", "occurred_at", "detected_at", "old", "new", "id"]
GOOGLE_FIELDS = ["id", "name", "legal_name", "country", "ads", "running", "new", "new_before", "views_min", "views_max", "play_views",
                 "first_day", "last_day", "formats", "countries", "studios", "games"]
DEV_INFO = ("id", "name", "store_dev_id", "website", "email", "address", "country", "privacy_url", "publisher_id",
            "publisher_score", "starred", "watched", "app_count", "game_count")
MARKER = ".hitseer-export"
# Folder paths of the collecting machine (X-Ray inputs, job errors) never reach the website. The look-behind keeps
# URL paths such as https://studio.example/home/ intact.
LOCAL_PATH = re.compile(r"(?<![\w.:/~-])(?:/Users|/home|/private|/var/folders|/tmp|/root)/[^\"'\s\\]*")


def _default(o: Any) -> Any:
    if isinstance(o, (datetime, date)):
        return o.isoformat()
    if isinstance(o, Decimal):
        return float(o)
    if isinstance(o, (bytes, memoryview)):
        return bytes(o).hex()
    if isinstance(o, (set, frozenset)):
        return list(o)
    return str(o)


def to_json(obj: Any) -> str:
    """Compact JSON like the API's answers, with local folder paths replaced."""
    text = json.dumps(obj, separators=(",", ":"), ensure_ascii=False, default=_default)
    return LOCAL_PATH.sub("(local path)", text)


class _Writer:
    def __init__(self, root: Path):
        self.root = root
        self.files = 0
        self.bytes = 0

    def __call__(self, rel: str, obj: Any) -> None:
        data = to_json(obj).encode()
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.files += 1
        self.bytes += len(data)


def _columnar(rows: list[dict], fields: list[str]) -> dict:
    return {"fields": fields, "rows": [[r.get(f) for f in fields] for r in rows]}


def _by(rows: list[dict], key: str = "app_id") -> dict[Any, list[dict]]:
    out: dict[Any, list[dict]] = defaultdict(list)
    for r in rows:
        out[r.pop(key)].append(r)
    return out


# ------------------------------------------------------------------------------------------------------- apps
def app_index() -> list[dict]:
    # gain_7d as in queries.search_apps; SDKs and engines of every X-Ray report, as its sdk/engine filters read them.
    return db.q(f"""
        WITH m AS (SELECT app_id, max(day) AS last, min(day) FILTER (WHERE day >= current_date - 7) AS first7
                   FROM app_snapshots GROUP BY 1),
             g AS (SELECT m.app_id, s1.installs_exact - s0.installs_exact AS gain_7d
                   FROM m JOIN app_snapshots s1 ON s1.app_id = m.app_id AND s1.day = m.last
                          JOIN app_snapshots s0 ON s0.app_id = m.app_id AND s0.day = m.first7),
             x AS (SELECT r.app_id, array_agg(DISTINCT s.sdk) FILTER (WHERE s.sdk IS NOT NULL) AS sdks,
                          string_agg(DISTINCT r.engine, ' | ') AS engine
                   FROM xray_reports r LEFT JOIN xray_sdks s ON s.report_id = r.id WHERE r.app_id IS NOT NULL GROUP BY 1)
        SELECT {queries.APP_COLS}, g.gain_7d, x.sdks, x.engine
        FROM {queries.APP_FROM} LEFT JOIN g ON g.app_id = a.id LEFT JOIN x ON x.app_id = a.id
        ORDER BY a.id""")


def _latest_ranks() -> dict[int, list[dict]]:
    """queries.latest_ranks for every app at once."""
    return _by(db.q("""
        SELECT DISTINCT ON (u.app_id, r.country, r.chart, r.category) u.app_id, r.country, r.chart, r.category,
               r.captured_at, u.ord::int AS rank
        FROM chart_runs r CROSS JOIN LATERAL unnest(r.app_ids) WITH ORDINALITY u(app_id, ord)
        WHERE r.captured_at > now() - interval '3 days'
        ORDER BY u.app_id, r.country, r.chart, r.category, r.captured_at DESC, u.ord"""))


def _rank_history() -> tuple[dict[int, list[dict]], dict[int, int]]:
    """Daily best rank in the app's RANK_SERIES best top charts of the last RANK_DAYS days, and how many charts it
    was in."""
    rows = db.q("""
        WITH d AS (SELECT u.app_id, r.country, r.chart, r.category, (r.captured_at AT TIME ZONE 'UTC')::date AS day,
                          min(u.ord)::int AS rank
                   FROM chart_runs r CROSS JOIN LATERAL unnest(r.app_ids) WITH ORDINALITY u(app_id, ord)
                   WHERE r.captured_at > now() - make_interval(days => %s) AND r.chart LIKE 'top\\_%%'
                   GROUP BY 1, 2, 3, 4, 5),
             s AS (SELECT app_id, country, chart, category, count(*) OVER (PARTITION BY app_id) AS charts,
                          row_number() OVER (PARTITION BY app_id ORDER BY min(rank), (country = 'us') DESC, count(*) DESC,
                                             country, chart, category) AS n
                   FROM d GROUP BY 1, 2, 3, 4)
        SELECT d.app_id, d.country, d.chart, d.category, d.day AS t, d.rank, s.charts
        FROM d JOIN s USING (app_id, country, chart, category) WHERE s.n <= %s
        ORDER BY d.app_id, d.day, s.n""", (RANK_DAYS, RANK_SERIES))
    more = {r["app_id"]: max(0, r["charts"] - RANK_SERIES) for r in rows}
    for r in rows:
        del r["charts"]
    return _by(rows), more


def _xray_latest() -> dict[int, dict]:
    rows = db.q("""SELECT DISTINCT ON (app_id) app_id, id, status, engine, engine_version, sdk_count, created_at, version_name
                   FROM xray_reports WHERE app_id IS NOT NULL ORDER BY app_id, created_at DESC""")
    return {r.pop("app_id"): r for r in rows}


def _provenance(a: dict) -> dict:
    return {
        "detail_fetched_at": a.get("detail_fetched_at"), "page_fetched_at": a.get("page_fetched_at"),
        "first_seen_at": a.get("first_seen_at"),
        "installs": "exact Google Play counter (store page)" if a.get("installs_exact") else (
            "SteamSpy owner range (estimate)" if a["platform"] == "steam" and a.get("installs_min") else "not published by the store"),
        "revenue": "not available from free sources",
    }


def _ads(where: str, args: tuple = ()) -> list[dict]:
    """Creatives in the Ad Library's order. Links to media that has expired are left out: they are long and dead."""
    from .sources.ads import with_media_status
    rows = [with_media_status(r) for r in db.q(f"""
        SELECT {queries.AD_COLS}, c.raw FROM (
            SELECT *, row_number() OVER (PARTITION BY app_id ORDER BY impressions DESC NULLS LAST, id DESC) AS by_views,
                   row_number() OVER (PARTITION BY app_id ORDER BY impressions_gain DESC NULLS LAST, id DESC) AS by_growth
            FROM ad_creatives) c
        WHERE {where} ORDER BY {queries.AD_SORTS["views"]}""", args)]
    for r in rows:
        if r["media_expired"]:
            r["media_url"] = r["thumb_url"] = None
    return rows


def ad_library() -> dict:
    """Ads of tracked games only. The AdScope captures that match no game are mostly other products (novel and shopping
    apps), some with texts of 50,000 characters."""
    rows = _ads("""c.app_id IS NOT NULL AND (c.by_views <= %s OR (c.impressions_gain > 0 AND c.by_growth <= %s)
                                             OR c.first_seen >= current_date - %s::int)""", (LIBRARY_ADS, LIBRARY_ADS, LIBRARY_NEW_DAYS))
    for r in rows:
        r["body"] = r["body"] and r["body"][:AD_TEXT_CHARS]
    return {**_columnar(rows, AD_FIELDS), "per_game": LIBRARY_ADS, "new_days": LIBRARY_NEW_DAYS, "coverage": queries.ad_coverage()}


def google_files(write: _Writer) -> int:
    """queries.google_companies and google_company for every company with ads on Google."""
    def ids(rows: list[dict]) -> list[dict]:
        return [{**r, "games": [a["id"] for a in r["games"]]} for r in rows]

    write("google-ads.json", _columnar(ids(queries.google_companies({}, None)["items"]), GOOGLE_FIELDS))
    shards: dict[str, dict] = defaultdict(dict)
    for g in ids(queries.google_all()):
        shards[g["id"][4:6]][g["id"]] = g  # "AR", then 20 digits; the last ones take few values
    for shard, companies in shards.items():
        write(f"google/{shard}.json", companies)
    return sum(map(len, shards.values()))


def app_bundles(write: _Writer, index: list[dict]) -> int:
    """queries.get_app + history + ranks + timeline + reviews + ads for every app, written per range of APP_SHARD ids."""
    cols = [r["column_name"] for r in db.q("""SELECT column_name FROM information_schema.columns
                                              WHERE table_schema = 'public' AND table_name = 'apps' ORDER BY ordinal_position""")]
    detail_cols = ", ".join(f"a.{c}" for c in cols if c != "search")
    extra_cols = queries.APP_COLS.replace("a.id, ", "", 1)
    by_id = {r["id"]: r for r in index}
    devs = {r["id"]: r for r in db.q(f"SELECT {', '.join(DEV_INFO)} FROM developers")}
    latest = _latest_ranks()
    ranks, more_ranks = _rank_history()
    xray = _xray_latest()
    ad_totals = {r["app_id"]: r for r in db.q("""SELECT app_id, count(*) AS n, sum(impressions)::bigint AS views FROM ad_creatives
                                                 WHERE app_id IS NOT NULL GROUP BY 1""")}
    ads: dict[int, list[dict]] = defaultdict(list)
    for r in _ads("c.app_id IS NOT NULL AND c.by_views <= %s", (GAME_ADS,)):
        raw = r.pop("raw") or {}
        ads[r["app_id"]].append({k: v for k, v in r.items() if v is not None} | {"raw": {k: raw[k] for k in AD_DETAILS if raw.get(k)}})
    ad_checks = queries.ad_checks()
    google = queries.google_of()
    top = max(by_id, default=-1)
    written = 0
    for shard in range(top // APP_SHARD + 1):
        lo, hi = shard * APP_SHARD, shard * APP_SHARD + APP_SHARD - 1
        if not any(i in by_id for i in range(lo, hi + 1)):
            continue
        rng = (lo, hi)
        apps = db.q(f"SELECT {detail_cols}, {extra_cols} FROM {queries.APP_FROM} WHERE a.id BETWEEN %s AND %s ORDER BY a.id", rng)
        tags = _by(db.q("SELECT app_id, tag, source, confidence FROM app_tag_sources WHERE app_id BETWEEN %s AND %s ORDER BY app_id, tag", rng))
        hist = _by(db.q("""SELECT app_id, day, rating, rating_count, review_count, installs_min, installs_exact, price, version
                           FROM app_snapshots WHERE app_id BETWEEN %s AND %s AND day >= current_date - %s::int
                           ORDER BY app_id, day""", (*rng, HISTORY_DAYS)))
        events = _by(db.q("""SELECT app_id, id, kind, occurred_at, detected_at, old, new, source FROM (
                                 SELECT e.*, row_number() OVER (PARTITION BY app_id ORDER BY occurred_at DESC) AS n
                                 FROM app_events e WHERE app_id BETWEEN %s AND %s) e
                             WHERE n <= %s ORDER BY app_id, occurred_at DESC""", (*rng, TIMELINE_EVENTS)))
        versions = _by(db.q("""SELECT app_id, version, released_at, notes, min_os, size_bytes, source FROM app_versions
                               WHERE app_id BETWEEN %s AND %s ORDER BY app_id, released_at DESC NULLS LAST""", rng))
        reviews = _by(db.q("""SELECT app_id, author, rating, title, body, version, country, created_at FROM (
                                  SELECT r.*, row_number() OVER (PARTITION BY app_id ORDER BY created_at DESC NULLS LAST) AS n
                                  FROM reviews r WHERE app_id BETWEEN %s AND %s) r
                              WHERE n <= %s ORDER BY app_id, created_at DESC NULLS LAST""", (*rng, REVIEWS)))
        dist = _by(db.q("""SELECT app_id, rating, count(*) AS n FROM reviews WHERE app_id BETWEEN %s AND %s
                           GROUP BY 1, 2 ORDER BY 1, 2""", rng))
        bundle = {}
        for a in apps:
            aid = a["id"]
            extra = a.pop("extra", None) or {}
            a["extra"] = {k: extra[k] for k in ("videos",) if k in extra}
            if extra.get("similar"):
                a["extra"]["similar"] = [{"store_id": x.get("store_id")} for x in extra["similar"] if x.get("store_id")]
            a["developer_info"] = devs.get(a.get("developer_id"))
            cp = by_id.get(a.get("counterpart_id"))
            a["counterpart"] = {k: cp[k] for k in ("id", "platform", "store_id", "title")} if cp else None
            a["tag_sources"] = tags.get(aid, [])
            a["latest_ranks"] = latest.get(aid, [])
            x = xray.get(aid)
            if not x and a.get("counterpart_id") and xray.get(a["counterpart_id"]):
                x = {**xray[a["counterpart_id"]], "from_counterpart": True}
            a["xray"] = x
            both = [t for t in (ad_totals.get(aid), ad_totals.get(a.get("counterpart_id"))) if t]  # iOS and Android version
            a["ads_count"], a["ads_views"] = sum(t["n"] for t in both), sum(t["views"] or 0 for t in both) or None
            a["ad_check"] = ad_checks.get(a.get("developer_id")) if a["platform"] != "steam" else None
            a["google_ads"] = google.get(a.get("developer_id"), [])  # the browser adds google_day from meta.json
            a["lists"] = []
            a["provenance"] = _provenance(a)
            bundle[str(aid)] = {
                "detail": a, "history": hist.get(aid, []), "ranks": ranks.get(aid, []), "more_ranks": more_ranks.get(aid, 0),
                "timeline": {"events": events.get(aid, []), "versions": versions.get(aid, [])},
                "reviews": {"items": reviews.get(aid, []), "distribution": dist.get(aid, [])},
                "ads": ads.get(aid, []),  # the browser adds those of the game's version on the other store
            }
        write(f"app/{shard}.json", bundle)
        written += len(bundle)
    return written


# ---------------------------------------------------------------------------------------------------- studios
def dev_index() -> list[dict]:
    return db.q("""SELECT d.id, d.platform, d.store_dev_id, d.name, d.website, d.email, d.country, d.starred, d.watched,
                          d.app_count, d.game_count, d.publisher_score, d.publisher_id, p.name AS publisher,
                          p.slug AS publisher_slug, d.is_game_dev, a.last_release, a.last_update
                   FROM developers d LEFT JOIN publishers p ON p.id = d.publisher_id
                   LEFT JOIN (SELECT developer_id, max(released_at) AS last_release, max(store_updated_at) AS last_update
                              FROM apps GROUP BY 1) a ON a.developer_id = d.id ORDER BY d.id""")


def dev_bundles(write: _Writer) -> int:
    """queries.get_developer for every studio, without its apps (the browser lists them from apps.json)."""
    from .sources.appads import domain_of
    devs = db.q("""SELECT d.*, p.name AS publisher, p.slug AS publisher_slug FROM developers d
                   LEFT JOIN publishers p ON p.id = d.publisher_id ORDER BY d.id""")
    evidence = _by(db.q("""SELECT e.developer_id, e.kind, e.weight, e.detail, e.detected_at, p.name AS publisher, p.slug
                           FROM publisher_evidence e JOIN publishers p ON p.id = e.publisher_id
                           ORDER BY e.weight DESC"""), "developer_id")
    transfers: dict[int, list[dict]] = defaultdict(list)
    for t in db.q("""SELECT e.occurred_at, e.old, e.new, a.title, a.platform, a.store_id FROM app_events e
                     JOIN apps a ON a.id = e.app_id WHERE e.kind = 'developer_change' ORDER BY e.occurred_at DESC"""):
        for side in ("old", "new"):
            try:
                dev_id = int((t.get(side) or {}).get("id"))
            except (TypeError, ValueError):
                continue
            if t not in transfers[dev_id]:
                transfers[dev_id].append(t)
    ads_txt = {r["domain"]: r for r in db.q("""SELECT domain, fetched_at, http_status, jsonb_array_length(lines) AS line_count,
                                                      variables, error FROM app_ads_txt""")}
    google = queries.google_of()
    shards: dict[int, dict] = defaultdict(dict)
    for d in devs:
        extra = d.pop("extra", None) or {}
        d.pop("phone", None)
        d["extra"] = {"publisher_manual": True} if extra.get("publisher_manual") else {}
        d["apps"] = []
        d["evidence"] = evidence.get(d["id"], [])
        d["transfers"] = transfers.get(d["id"], [])
        dom = domain_of(d["website"]) if d.get("website") else None
        d["app_ads_txt"] = ads_txt.get(dom) if dom else None
        d["google_ads"] = google.get(d["id"], [])
        shards[d["id"] // DEV_SHARD][str(d["id"])] = d
    for shard, bundle in shards.items():
        write(f"dev/{shard}.json", bundle)
    return len(devs)


# ----------------------------------------------------------------------------------------------------- charts
def _window_label(w: timedelta) -> str:
    hours = int(w.total_seconds() // 3600)
    n, unit = (hours, "hour") if hours < 24 else (hours // 24, "day")
    return f"{n} {unit}" + ("" if n == 1 else "s")


def chart_files(write: _Writer) -> int:
    """Per chart: the newest run, the newest run at least 20 hours older (queries.top_chart's rank change) and, for App
    Store top charts, the run each Movers window compares with (queries.top_movers, including its young-database
    fallback). Runs are id lists in `runs`; the browser joins them with apps.json."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in db.q("""SELECT id, platform, country, chart, category, captured_at, source FROM chart_runs
                     ORDER BY platform, country, chart, category, captured_at"""):
        groups[(r["platform"], r["country"], r["chart"], r["category"])].append(r)
    plans = []
    needed: set[int] = set()
    for key, runs in groups.items():
        times = [r["captured_at"] for r in runs]
        now = runs[-1]

        def newest_before(t: datetime) -> dict | None:
            i = bisect_right(times, t)
            return runs[i - 1] if i else None

        prev = newest_before(now["captured_at"] - timedelta(hours=20))
        movers: dict[str, dict | None] = {}
        if key[0] == "ios" and key[2].startswith("top_"):
            for name, w in MOVER_WINDOWS.items():
                slack = timedelta(hours=4) if w >= timedelta(days=1) else timedelta(minutes=10)
                then, partial = newest_before(now["captured_at"] - (w - slack)), None
                if not then:
                    first = runs[0] if runs[0]["captured_at"] <= now["captured_at"] - timedelta(minutes=50) else None
                    if first:
                        then, partial = first, {"window": _window_label(w), "full_from": first["captured_at"] + w - slack}
                movers[name] = {"run": then["id"], "compared_to": then["captured_at"], "partial": partial} if then else None
                if then:
                    needed.add(then["id"])
        needed.add(now["id"])
        if prev:
            needed.add(prev["id"])
        plans.append((key, now, prev, movers))
    ids = {r["id"]: r["app_ids"] for r in db.q("SELECT id, app_ids FROM chart_runs WHERE id = ANY(%s)", (list(needed),))}
    for key, now, prev, movers in plans:
        used = {now["id"], *([prev["id"]] if prev else []), *(m["run"] for m in movers.values() if m)}
        write("charts/{}.{}.{}.{}.json".format(*key), {
            "run": {k: now[k] for k in ("id", "platform", "country", "chart", "category", "captured_at", "source")},
            "previous": prev["id"] if prev else None, "previous_at": prev["captured_at"] if prev else None,
            "movers": movers, "runs": {str(i): ids.get(i, []) for i in used},
        })
    return len(plans)


def install_files(write: _Writer) -> None:
    for days in INSTALL_DAYS:
        rows = queries.install_movers(days, 100)
        write(f"installs/{days}.json", {"days": days, "items": [
            {"id": r["id"], **{k: v for k, v in r.items() if k not in APP_FIELDS}} for r in rows]})


# ------------------------------------------------------------------------------------------------ feeds, misc
def events() -> list[dict]:
    rows = db.q("""SELECT e.id AS event_id, e.kind, e.occurred_at, e.detected_at, e.old, e.new, e.app_id AS id
                   FROM app_events e
                   WHERE (e.kind <> 'first_seen' AND e.occurred_at > now() - make_interval(days => %s))
                      OR e.kind = 'developer_change'
                   ORDER BY e.occurred_at DESC, e.id DESC""", (EVENT_DAYS,))
    for r in rows:
        new = r.get("new")
        if isinstance(new, dict) and isinstance(new.get("notes"), str) and len(new["notes"]) > NOTES_CHARS:
            r["new"] = {**new, "notes": new["notes"][:NOTES_CHARS].rstrip() + "…"}
    return rows


def showcase() -> dict:
    """Screenshots of the best-ranked games (the Showcase page sorts by rank); other games show theirs on their page."""
    rows = db.q("""SELECT id, screenshots, header_url FROM apps
                   WHERE is_game AND jsonb_typeof(screenshots) = 'array' AND jsonb_array_length(screenshots) > 0
                   ORDER BY best_rank ASC NULLS LAST, rating_count DESC NULLS LAST LIMIT %s""", (SHOWCASE_SIZE,))
    return {"items": {str(r["id"]): {"screenshots": (r["screenshots"] or [])[:6], "header_url": r["header_url"]} for r in rows},
            "ideas": db.q("SELECT id, title, pitch, tags, created_at FROM ideas WHERE in_showcase ORDER BY created_at DESC LIMIT 50")}


def _ids(rows: list[dict] | None, keep: tuple[str, ...] = ()) -> list[dict]:
    """App rows reduced to their id (and `keep`, plus anything that is not an app column)."""
    return [{"id": r["id"], **{k: v for k, v in r.items() if k in keep or k not in APP_FIELDS}} for r in rows or []]


def api_answers(write: _Writer) -> None:
    """Pages that show an API answer as it is: called in-process as a read-only viewer."""
    from fastapi.testclient import TestClient

    from .api.main import app, current_user

    app.dependency_overrides[current_user] = lambda: {"id": 0, "username": "static-export", "role": "viewer"}
    c = TestClient(app, base_url="http://127.0.0.1:8710")

    def get(url: str) -> Any:
        r = c.get(url)
        r.raise_for_status()
        return r.json()

    try:
        ov = get("/api/overview")
        for k in ("chart", "grossing"):
            ov[k]["items"] = _ids(ov[k]["items"])
        ov["installs"] = _ids(ov["installs"])
        ov["transfers"] = _ids(ov["transfers"])
        write("overview.json", ov)
        write("catalog.json", get("/api/catalog"))
        pubs = get("/api/publishers")
        write("publishers.json", pubs)
        for p in pubs:
            d = get(f"/api/publishers/{p['slug']}")
            d["recent_launches"] = _ids(d.get("recent_launches"))
            write(f"publisher/{p['slug']}.json", d)
        write("charts/options.json", get("/api/charts/options"))
        radar = get("/api/radar")
        write("radar/latest.json", radar)
        for d in radar.get("days") or []:
            day = str(d["day"])[:10]
            write(f"radar/{day}.json", get(f"/api/radar?day={day}"))
        for days in PULSE_DAYS:
            write(f"pulse/{days}.json", get(f"/api/pulse?days={days}"))
        for kind in OPPORTUNITY_KINDS:
            write(f"opportunities/{kind}.json", get(f"/api/opportunities?kind={kind}"))
        steam = get("/api/steam")
        for k, v in steam.items():
            if isinstance(v, dict) and "items" in v:
                v["items"] = _ids(v["items"])
            elif isinstance(v, list):
                steam[k] = _ids(v)
        write("steam.json", steam)
        write("ideas.json", get("/api/ai/ideas"))
        reports, off, first = [], 0, None
        while True:
            page = get(f"/api/xray?limit=200&offset={off}")
            first = first or page
            reports += page["items"]
            off += 200
            if off >= page["total"]:
                break
        write("xray.json", {"total": len(reports), "items": reports, "integrations": first["integrations"]})
        for r in reports:
            rep = get(f"/api/xray/{r['id']}")
            for k in ("out_dir", "log", "input_ref"):
                rep.pop(k, None)
            write(f"xray/{r['id']}.json", rep)
        write("ads.json", ad_library())
        h = get("/api/admin/health")
        for k in ("disk_free_gb", "disk_guard_gb"):
            h.pop(k, None)
        h["backups"] = []  # the online copy keeps none; the database dump lives in a private GitHub release
        h["ai"] = {"provider": "none", "ready": False, "reason": "AI features run in the full app, not in the online version"}
        write("health.json", h)
    finally:
        app.dependency_overrides.pop(current_user, None)


# ----------------------------------------------------------------------------------------------------- export
def export(out: str | Path) -> dict:
    t0 = time.monotonic()
    root = Path(out)
    if root.exists() and any(root.iterdir()) and not (root / MARKER).exists():
        raise ValueError(f"{root} is not empty and not an earlier export: refusing to replace it")
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    (root / MARKER).write_text("written by python -m scout export-static\n")
    write = _Writer(root)
    timings: dict[str, float] = {}

    def step(name: str, fn) -> Any:
        t = time.monotonic()
        res = fn()
        timings[name] = round(time.monotonic() - t, 1)
        return res

    index = step("apps.json", app_index)
    write("apps.json", _columnar(index, INDEX_FIELDS))
    n_apps = step("app bundles", lambda: app_bundles(write, index))
    write("devs.json", _columnar(step("devs.json", dev_index), DEV_FIELDS))
    n_devs = step("studio bundles", lambda: dev_bundles(write))
    n_google = step("google ads", lambda: google_files(write))
    n_charts = step("charts", lambda: chart_files(write))
    step("installs", lambda: install_files(write))
    write("events.json", _columnar(step("events", events), EVENT_FIELDS))
    write("showcase.json", step("showcase", showcase))
    step("api answers", lambda: api_answers(write))
    meta = {
        "generated_at": datetime.now(timezone.utc),
        "last_collection": db.val("SELECT max(finished_at) FROM job_runs WHERE status IN ('ok', 'partial')"),
        "brand": config.BRAND, "apps": len(index), "app_bundles": n_apps, "studios": n_devs, "charts": n_charts,
        "google_companies": n_google, "google_ads": queries.google_about(),
        "app_shard": APP_SHARD, "dev_shard": DEV_SHARD, "history_days": HISTORY_DAYS, "rank_days": RANK_DAYS,
        "event_days": EVENT_DAYS, "showcase_size": SHOWCASE_SIZE,
    }
    write("meta.json", meta)
    return {**meta, "files": write.files, "mb": round(write.bytes / 1e6, 1), "seconds": round(time.monotonic() - t0, 1),
            "timings": timings}
