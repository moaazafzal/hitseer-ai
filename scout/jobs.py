"""Collection and analysis jobs. Each job returns a stats dict; runs are logged in job_runs.

Schedules live next to each job (Admin -> Jobs shows them). The worker runs them with APScheduler and
catches up on start-up when the Mac was asleep or off.
"""
from __future__ import annotations

import logging
import re
import shutil
import subprocess
import threading
import time
import traceback
import zlib
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from itertools import zip_longest
from pathlib import Path
from typing import Callable

from . import config, db, ingest, queries
from .http import Blocked, HttpError, NotFound
from .sources import ads as ad_sources
from .sources import appads, apple, google_ads, play, snap, steam

log = logging.getLogger("scout.jobs")


@dataclass
class Job:
    name: str
    func: Callable[[], dict]
    schedule: dict            # APScheduler trigger kwargs: {"trigger": "interval", "minutes": 30} or cron fields
    desc: str
    group: str = "collect"
    stale_after_h: float = 26  # worker runs it at start-up when the last ok run is older than this


JOBS: dict[str, Job] = {}


def job(name: str, schedule: dict, desc: str, group: str = "collect", stale_after_h: float = 26):
    def deco(fn: Callable[[], dict]):
        JOBS[name] = Job(name, fn, schedule, desc, group, stale_after_h)
        return fn
    return deco


def run_job(name: str, trigger: str = "manual") -> dict:
    j = JOBS[name]
    lock_key = zlib.crc32(name.encode())
    with db.conn() as c:
        got = c.execute("SELECT pg_try_advisory_lock(%s) AS ok", (lock_key,)).fetchone()["ok"]
        if not got:
            return {"status": "skipped", "reason": "already running"}
        run_id = c.execute("INSERT INTO job_runs(job, trigger) VALUES (%s,%s) RETURNING id", (name, trigger)).fetchone()["id"]
        t0 = time.time()
        try:
            stats = j.func() or {}
            status = "partial" if stats.get("errors") else "ok"
            if stats.get("skipped"):
                status = "skipped"
            stats["seconds"] = round(time.time() - t0, 1)
            c.execute("UPDATE job_runs SET finished_at=now(), status=%s, stats=%s WHERE id=%s",
                      (status, db.j(stats), run_id))
            return {"status": status, **stats}
        except Exception as e:  # noqa: BLE001 - every failure is recorded, the worker keeps going
            log.exception("job %s failed", name)
            c.execute("UPDATE job_runs SET finished_at=now(), status='failed', error=%s WHERE id=%s",
                      (f"{e}\n{traceback.format_exc()[-3000:]}", run_id))
            return {"status": "failed", "error": str(e)}
        finally:
            c.execute("SELECT pg_advisory_unlock(%s)", (lock_key,))


# Cloud runs (scout/cloud.py) give every job a deadline: long loops stop there and the next run continues. On the
# Mac there is no deadline and every job runs to the end as before.
_deadline = threading.local()


def set_deadline(t: float | None) -> None:
    """Deadline (time.monotonic) for jobs run by the calling thread; None = no deadline."""
    _deadline.t = t


def _out_of_time(stats: dict | None = None) -> bool:
    t = getattr(_deadline, "t", None)
    late = t is not None and time.monotonic() >= t
    if late and stats is not None:
        stats["stopped_at_deadline"] = True
    return late


def _kv_put(key: str, value) -> None:
    db.x("""INSERT INTO kv(key, value, updated_at) VALUES (%s, %s, now())
            ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_at=now()""", (key, db.j(value)))


def rotation_cycle(key: str) -> dict:
    """The current cycle of a rotating job: {"left": items still to do (0 = complete), "started_at", "done_at"}."""
    row = db.q1("SELECT value FROM kv WHERE key=%s", (f"cycle:{key}",))
    value = (row or {}).get("value")
    return value if isinstance(value, dict) else {}


def _rotating(key: str, items: list, queue: bool = False):
    """Yield the items of the current cycle, starting where the previous run stopped (cursor in kv). A cycle is one
    pass over all items: a run continues an open cycle or else starts a new one, and ends when the cycle is complete,
    so no run takes an item twice. A run that hits its deadline leaves the cursor at the first item it did not finish
    and the cycle open, so a cycle completes over several short runs. Cloud runs start the next cycle only when the
    job's period has passed since the last one began (scout/cloud.py), so hourly runs keep a daily job daily.
    `queue`: the caller lists only what is still due, so an open cycle goes on at the top of the list."""
    n = len(items)
    if not n:
        return
    row = None if queue else db.q1("SELECT value FROM kv WHERE key=%s", (f"cursor:{key}",))
    start = int((row or {}).get("value") or 0) % n if row else 0
    cycle = rotation_cycle(key)
    if not cycle.get("left"):
        cycle = {"left": n, "started_at": datetime.now(timezone.utc).isoformat()}
    todo = min(int(cycle["left"]), n)  # the list may have shrunk since the cycle began
    for k in range(todo):
        i = (start + k) % n
        yield items[i]
        cycle["left"] = todo - k - 1
        if not cycle["left"]:
            cycle["done_at"] = datetime.now(timezone.utc).isoformat()
        if not queue:
            _kv_put(f"cursor:{key}", (i + 1) % n)
        _kv_put(f"cycle:{key}", cycle)


def _errors(stats: dict, msg: str) -> None:
    stats["errors"] = stats.get("errors", 0) + 1
    stats.setdefault("error_samples", [])
    if len(stats["error_samples"]) < 5:
        stats["error_samples"].append(msg[:300])


def _enqueue(platform: str, store_ids: list[str], source: str, priority: int = 5) -> int:
    if not store_ids:
        return 0
    with db.conn() as c:
        known = {r["store_id"] for r in c.execute(
            "SELECT store_id FROM apps WHERE platform=%s AND store_id = ANY(%s)", (platform, store_ids)).fetchall()}
        n = 0
        for sid in store_ids:
            if sid in known:
                continue
            n += c.execute(
                """INSERT INTO discovery_queue(platform, store_id, source, priority) VALUES (%s,%s,%s,%s)
                   ON CONFLICT (platform, store_id) DO UPDATE SET priority = LEAST(discovery_queue.priority, EXCLUDED.priority)
                   WHERE discovery_queue.outcome IS NULL""",
                (platform, sid, source, priority)).rowcount
    return n


# =================================================================================== Apple charts
def _apple_chart(country: str, chart: str, genre: str, stats: dict) -> None:
    try:
        rows = apple.rss(country, chart, genre)
    except (HttpError, ValueError) as e:
        _errors(stats, f"{country}/{chart}/{genre}: {e}")
        return
    ids = []
    for r in rows:
        if not r.get("store_id"):
            continue
        r["extra"] = {"storefront": country}
        app_id, ev = ingest.upsert_app(r, "chart")
        ids.append(app_id)
        stats["new_apps"] = stats.get("new_apps", 0) + ("first_seen" in ev)
    ingest.record_chart("ios", country, chart, genre, ids, "itunes_rss")
    stats["charts"] = stats.get("charts", 0) + 1


@job("apple_charts_hourly", {"trigger": "interval", "minutes": 60},
     "App Store top free / paid / grossing (all games) for the hourly markets (default US).", stale_after_h=2)
def apple_charts_hourly() -> dict:
    stats: dict = {}
    for cc in config.APPLE_HOURLY_COUNTRIES:
        for chart in ("top_free", "top_paid", "top_grossing"):
            _apple_chart(cc, chart, "6014", stats)
    return stats


@job("apple_charts_daily", {"trigger": "cron", "hour": 3, "minute": 10},
     "App Store charts: every game sub-genre in the full markets, overall Games in the basic markets.")
def apple_charts_daily() -> dict:
    stats: dict = {}
    combos = [(cc, chart, genre) for cc in config.APPLE_CHART_COUNTRIES_FULL for genre in config.APPLE_GAME_GENRES
              for chart in ("top_free", "top_paid", "top_grossing")]
    combos += [(cc, chart, "6014") for cc in config.APPLE_CHART_COUNTRIES_BASIC for chart in ("top_free", "top_paid", "top_grossing")]
    for cc, chart, genre in _rotating("apple_charts_daily", combos):
        if _out_of_time(stats):
            break
        _apple_chart(cc, chart, genre, stats)
    return stats


@job("apple_new_apps", {"trigger": "cron", "hour": "5,17", "minute": 0},
     "Newest free + paid apps on every App Store storefront; games kept (Apple ignores the genre filter).", stale_after_h=13)
def apple_new_apps() -> dict:
    stats: dict = {"games": 0, "skipped_non_games": 0}
    feeds = [(cc, chart) for cc in config.APPLE_NEW_APP_COUNTRIES for chart in ("new_free", "new_paid")]
    for cc, chart in _rotating("apple_new_apps", feeds):
        if _out_of_time(stats):
            break
        try:
            rows = apple.rss(cc, chart, "6014")
        except (HttpError, ValueError) as e:
            _errors(stats, f"{cc}/{chart}: {e}")
            continue
        ids = []
        for r in rows:
            if not r.get("is_game") or not r.get("store_id"):
                stats["skipped_non_games"] += 1
                continue
            r["extra"] = {"storefront": cc}
            app_id, _ = ingest.upsert_app(r, "new_feed")
            ids.append(app_id)
            stats["games"] += 1
        ingest.record_chart("ios", cc, chart, "6014", ids, "itunes_rss")
    return stats


# =================================================================================== Apple enrich
@job("apple_enrich", {"trigger": "interval", "minutes": 20},
     "Full iTunes lookups for new and due iOS apps (version, notes, ratings, seller). ~15 calls/min.", stale_after_h=1)
def apple_enrich(limit: int | None = None) -> dict:
    limit = limit or config.APPLE_ENRICH_PER_RUN
    stats: dict = {"looked_up": 0, "updated": 0, "missing": 0, "events": 0}
    rows = db.q(
        """SELECT id, store_id, coalesce(extra->>'storefront', 'us') AS cc, coalesce((extra->>'lookup_miss')::int, 0) AS miss,
                  coalesce((extra->>'us_checked')::boolean, false) AS us_checked
           FROM apps WHERE platform='ios' AND status='active' AND (
               detail_fetched_at IS NULL
            OR (priority <= 2 AND detail_fetched_at < now() - interval '20 hours')
            OR (priority <= 3 AND detail_fetched_at < now() - interval '3 days')
            OR detail_fetched_at < now() - interval '10 days')
           ORDER BY detail_fetched_at NULLS FIRST, priority LIMIT %s""", (limit,))
    # Apps first seen in another storefront: use the US storefront when the app is sold there (English titles,
    # USD prices, comparable across apps). Checked once per app, 150 apps per call.
    first_us = [r for r in rows if r["cc"] != "us" and not r["us_checked"]]
    moved: set[int] = set()
    for i in range(0, len(first_us), 150):
        if _out_of_time(stats):
            break
        chunk = first_us[i:i + 150]
        try:
            recs = {x["store_id"]: x for x in apple.lookup([r["store_id"] for r in chunk], "us")}
        except HttpError as e:
            _errors(stats, f"lookup us-first: {e}")
            continue
        for r in chunk:
            db.x("""UPDATE apps SET extra = extra || %s WHERE id=%s""",
                 (db.j({"us_checked": True, **({"storefront": "us"} if r["store_id"] in recs else {})}), r["id"]))
            if r["store_id"] in recs:
                _, ev = ingest.upsert_app(recs[r["store_id"]])
                stats["updated"] += 1
                stats["events"] += len([e for e in ev if e != "first_seen"])
                stats["moved_to_us"] = stats.get("moved_to_us", 0) + 1
                moved.add(r["id"])
        stats["looked_up"] += len(chunk)
    by_cc: dict[str, list[dict]] = {}
    for r in rows:
        if r["id"] not in moved:
            by_cc.setdefault(r["cc"], []).append(r)
    for cc, items in by_cc.items():
        for i in range(0, len(items), 150):
            if _out_of_time(stats):
                break
            chunk = items[i:i + 150]
            try:
                recs = apple.lookup([r["store_id"] for r in chunk], cc)
            except HttpError as e:
                _errors(stats, f"lookup {cc}: {e}")
                continue
            stats["looked_up"] += len(chunk)
            got = {r["store_id"] for r in recs}
            for rec in recs:
                _, ev = ingest.upsert_app(rec)
                stats["updated"] += 1
                stats["events"] += len([e for e in ev if e != "first_seen"])
            for r in chunk:
                if r["store_id"] in got:
                    continue
                stats["missing"] += 1
                miss = r["miss"] + 1
                if miss >= 3:
                    ingest.mark_removed(r["id"], "itunes_lookup")
                db.x("UPDATE apps SET extra = extra || %s, detail_fetched_at = coalesce(detail_fetched_at, now() - interval '9 days') WHERE id=%s",
                     (db.j({"lookup_miss": miss}), r["id"]))
    _refresh_dev_counts()
    return stats


@job("apple_pages", {"trigger": "interval", "minutes": 45},
     "App Store product pages for charted / watched games: IAP price list, rating histogram, similar apps.", stale_after_h=3)
def apple_pages(limit: int = 90) -> dict:
    stats: dict = {"pages": 0, "discovered": 0}
    rows = db.q(
        """SELECT id, store_id, coalesce(extra->>'storefront','us') AS cc FROM apps
           WHERE platform='ios' AND status='active' AND is_game AND detail_fetched_at IS NOT NULL
             AND (page_fetched_at IS NULL OR page_fetched_at < now() - interval '7 days'
                  OR coalesce((extra->>'page_v')::int, 1) < %s)
             AND (priority <= 3 OR best_rank <= 50)
           ORDER BY priority, best_rank NULLS LAST, page_fetched_at NULLS FIRST LIMIT %s""", (apple.PAGE_PARSER_VERSION, limit))
    for r in rows:
        if _out_of_time(stats):
            break
        try:
            pg = apple.page(r["store_id"], r["cc"])
        except NotFound:
            db.x("UPDATE apps SET page_fetched_at=now() WHERE id=%s", (r["id"],))
            continue
        except (HttpError, Blocked, ValueError, KeyError) as e:
            _errors(stats, f"page {r['store_id']}: {e}")
            continue
        ingest.apply_page(r["id"], pg)
        stats["pages"] += 1
        ids = [x["store_id"] for x in pg.get("similar", []) + pg.get("more_by_developer", []) if x.get("store_id")]
        stats["discovered"] += _enqueue("ios", ids, "apple_similar", 4)
    return stats


@job("apple_discovery", {"trigger": "interval", "minutes": 30},
     "Looks up iOS apps found through 'similar' / 'more by developer' links; keeps games.", stale_after_h=2)
def apple_discovery(limit: int = 600) -> dict:
    stats: dict = {"games": 0, "not_game": 0, "not_found": 0}
    rows = db.q("""SELECT store_id FROM discovery_queue WHERE platform='ios' AND outcome IS NULL AND attempts < 3
                   ORDER BY priority, added_at LIMIT %s""", (limit,))
    ids = [r["store_id"] for r in rows]
    for i in range(0, len(ids), 150):
        if _out_of_time(stats):
            break
        chunk = ids[i:i + 150]
        try:
            recs = apple.lookup(chunk, "us")
        except HttpError as e:
            _errors(stats, str(e))
            db.x("UPDATE discovery_queue SET attempts=attempts+1, last_try_at=now() WHERE platform='ios' AND store_id=ANY(%s)", (chunk,))
            continue
        got = {}
        for rec in recs:
            got[rec["store_id"]] = rec
            if rec.get("is_game"):
                ingest.upsert_app(rec, "discovery")
                stats["games"] += 1
            else:
                stats["not_game"] += 1
        for sid in chunk:
            outcome = ("game" if got[sid].get("is_game") else "not_game") if sid in got else "not_found"
            if outcome == "not_found":
                stats["not_found"] += 1
            db.x("UPDATE discovery_queue SET attempts=attempts+1, last_try_at=now(), outcome=%s WHERE platform='ios' AND store_id=%s",
                 (outcome, sid))
    _refresh_dev_counts()
    return stats


# Studio pages are read once a day; in the cloud a day's list takes several runs, and none should read a page again.
PORTFOLIO_DUE = "(portfolio_checked_at IS NULL OR portfolio_checked_at < now() - interval '12 hours')"


@job("apple_dev_watch", {"trigger": "cron", "hour": 6, "minute": 30},
     "Full iOS portfolios of starred / watched / publisher-linked studios: catches every new launch.")
def apple_dev_watch(limit: int = 500) -> dict:
    stats: dict = {"developers": 0, "new_apps": 0}
    rows = db.q(
        f"""SELECT id, store_dev_id FROM developers WHERE platform='ios' AND (watched OR starred OR publisher_id IS NOT NULL
             OR (is_game_dev AND game_count >= 2)) AND store_dev_id ~ '^[0-9]+$' AND {PORTFOLIO_DUE}
           ORDER BY watched DESC, starred DESC, portfolio_checked_at NULLS FIRST LIMIT %s""", (limit,))
    for r in _rotating("apple_dev_watch", rows, queue=True):
        if _out_of_time(stats):
            break
        try:
            _, recs = apple.developer_apps(r["store_dev_id"])
        except HttpError as e:
            _errors(stats, str(e))
            continue
        for rec in recs:
            if rec.get("is_game"):
                _, ev = ingest.upsert_app(rec, "dev_watch")
                stats["new_apps"] += "first_seen" in ev
        db.x("UPDATE developers SET portfolio_checked_at=now() WHERE id=%s", (r["id"],))
        stats["developers"] += 1
    _refresh_dev_counts()
    return stats


@job("apple_reviews", {"trigger": "cron", "hour": 8, "minute": 15},
     "Newest App Store reviews (50/country) for watched and top-charting games.")
def apple_reviews(limit: int = 150) -> dict:
    stats: dict = {"apps": 0, "new_reviews": 0}
    rows = db.q("""SELECT id, store_id FROM apps WHERE platform='ios' AND status='active' AND is_game
                   AND (priority <= 1 OR best_rank <= 25) ORDER BY priority, best_rank NULLS LAST LIMIT %s""", (limit,))
    for r in _rotating("apple_reviews", rows):
        if _out_of_time(stats):
            break
        for cc in config.APPLE_REVIEW_COUNTRIES:
            try:
                stats["new_reviews"] += ingest.save_reviews(r["id"], apple.reviews(r["store_id"], cc))
            except HttpError as e:
                _errors(stats, str(e))
        stats["apps"] += 1
    return stats


# =================================================================================== Google Play
def _play_fetch(package: str, reason: str | None, stats: dict) -> dict | None:
    try:
        rec = play.details(package, config.PLAY_COUNTRY, config.PLAY_LANG)
    except NotFound:
        return None
    except (HttpError, Blocked, ValueError) as e:
        _errors(stats, f"{package}: {e}")
        return {"error": True}
    if rec.get("is_game") or reason is None:
        _, ev = ingest.upsert_app(rec, reason)
        stats["events"] = stats.get("events", 0) + len([e for e in ev if e != "first_seen"])
        stats["new_apps"] = stats.get("new_apps", 0) + ("first_seen" in ev)
        if rec.get("reviews"):
            app_id = db.val("SELECT id FROM apps WHERE platform='android' AND store_id=%s", (package,))
            ingest.save_reviews(app_id, [
                {"source_review_id": c.get("reviewId") or f"{c.get('userName')}-{c.get('at')}", "country": config.PLAY_COUNTRY,
                 "author": c.get("userName"), "rating": c.get("score"), "body": c.get("content"),
                 "version": c.get("reviewCreatedVersion"), "created_at": c.get("at")} for c in rec["reviews"]])
    stats["related"] = stats.get("related", 0) + _enqueue("android", rec.get("related", [])[:30], "related", 6)
    return rec


@job("play_refresh", {"trigger": "interval", "minutes": 30},
     "Re-reads Google Play listings of tracked games (exact install counter, ratings, updates).", stale_after_h=1)
def play_refresh() -> dict:
    per_run = max(50, config.PLAY_DAILY_DETAIL_BUDGET // 48)
    stats: dict = {"fetched": 0, "removed": 0}
    rows = db.q(
        """SELECT id, store_id, coalesce((extra->>'play_miss')::int, 0) AS miss FROM apps
           WHERE platform='android' AND status='active' AND (
               detail_fetched_at IS NULL
            OR (priority <= 3 AND detail_fetched_at < now() - interval '20 hours')
            OR detail_fetched_at < now() - interval '4 days')
           ORDER BY priority, detail_fetched_at NULLS FIRST LIMIT %s""", (per_run,))
    for r in rows:
        if _out_of_time(stats):
            break
        rec = _play_fetch(r["store_id"], None, stats)
        if rec is None:
            miss = r["miss"] + 1
            db.x("UPDATE apps SET extra = extra || %s, detail_fetched_at=now() WHERE id=%s", (db.j({"play_miss": miss}), r["id"]))
            if miss >= 2:
                ingest.mark_removed(r["id"], "play_details")
                stats["removed"] += 1
        elif not rec.get("error"):
            stats["fetched"] += 1
    _refresh_dev_counts()
    return stats


@job("play_discovery", {"trigger": "interval", "minutes": 60},
     "Reads queued Play packages (related links, category pages, iOS bundle ids, studio pages); keeps games.", stale_after_h=2)
def play_discovery() -> dict:
    per_run = max(30, config.PLAY_DISCOVERY_BUDGET // 24)
    stats: dict = {"tried": 0, "games": 0}
    rows = db.q("""SELECT store_id, source FROM discovery_queue WHERE platform='android' AND outcome IS NULL AND attempts < 3
                   ORDER BY priority, added_at LIMIT %s""", (per_run,))
    for r in rows:
        if _out_of_time(stats):
            break
        stats["tried"] += 1
        reason = "dev_watch" if r["source"] == "dev_page" else "discovery"
        rec = _play_fetch(r["store_id"], reason, stats)
        if rec is None:
            outcome = "not_found"
        elif rec.get("error"):
            outcome = None
        else:
            outcome = "game" if rec.get("is_game") else "not_game"
            stats["games"] += outcome == "game"
        db.x("UPDATE discovery_queue SET attempts=attempts+1, last_try_at=now(), outcome=%s WHERE platform='android' AND store_id=%s",
             (outcome, r["store_id"]))
    _refresh_dev_counts()
    return stats


@job("play_seed_lists", {"trigger": "cron", "hour": 4, "minute": 20},
     "Queues games shown on Play's games home + 17 game category pages (several countries).")
def play_seed_lists() -> dict:
    stats: dict = {"pages": 0, "queued": 0}
    for gl in config.PLAY_DISCOVERY_COUNTRIES:
        pages = [("games_home", lambda g=gl: play.games_home(g))]
        if gl == config.PLAY_DISCOVERY_COUNTRIES[0]:
            pages += [(f"category:{cat}", lambda c=cat, g=gl: play.category(c, g)) for cat in config.PLAY_GAME_CATEGORIES]
        for label, fn in pages:
            try:
                pkgs = fn()
            except (HttpError, Blocked) as e:
                _errors(stats, f"{gl} {label}: {e}")
                continue
            stats["pages"] += 1
            stats["queued"] += _enqueue("android", pkgs, "category" if label.startswith("category") else "games_home", 4)
    return stats


@job("play_dev_watch", {"trigger": "cron", "hour": 7, "minute": 0},
     "Google Play studio pages of starred / watched / publisher-linked accounts: queues their new games first.")
def play_dev_watch(limit: int = 300) -> dict:
    stats: dict = {"developers": 0, "queued": 0}
    rows = db.q(
        f"""SELECT id, store_dev_id, extra->>'numeric_id' AS num FROM developers WHERE platform='android'
             AND (watched OR starred OR publisher_id IS NOT NULL OR (is_game_dev AND game_count >= 2)) AND {PORTFOLIO_DUE}
           ORDER BY watched DESC, starred DESC, portfolio_checked_at NULLS FIRST LIMIT %s""", (limit,))
    for r in _rotating("play_dev_watch", rows, queue=True):
        if _out_of_time(stats):
            break
        try:
            pkgs = play.developer(r["num"] or r["store_dev_id"], config.PLAY_COUNTRY)
        except NotFound:  # no page under this id: counts as checked, or it would come first in every run
            pkgs = []
            stats["no_page"] = stats.get("no_page", 0) + 1
        except (HttpError, Blocked) as e:
            _errors(stats, str(e))
            continue
        stats["queued"] += _enqueue("android", pkgs, "dev_page", 2)
        db.x("UPDATE developers SET portfolio_checked_at=now() WHERE id=%s", (r["id"],))
        stats["developers"] += 1
    return stats


@job("cross_store", {"trigger": "cron", "hour": 6, "minute": 0},
     "Links the same game across stores: iOS bundle id -> Play package, Play package -> iOS bundle lookup.")
def cross_store(limit: int = 3000) -> dict:
    stats: dict = {"queued_android": 0, "ios_found": 0}
    ios = db.q("""SELECT bundle_id FROM apps a WHERE platform='ios' AND is_game AND counterpart_id IS NULL AND bundle_id IS NOT NULL
                  AND NOT coalesce((extra->>'cross_checked')::bool, false) ORDER BY priority LIMIT %s""", (limit,))
    stats["queued_android"] = _enqueue("android", [r["bundle_id"] for r in ios], "ios_bundle", 4)
    db.x("""UPDATE apps SET extra = extra || '{"cross_checked": true}' WHERE platform='ios' AND bundle_id = ANY(%s)""",
         ([r["bundle_id"] for r in ios],))
    android = db.q("""SELECT store_id FROM apps WHERE platform='android' AND is_game AND counterpart_id IS NULL
                      AND NOT coalesce((extra->>'cross_checked')::bool, false) ORDER BY priority LIMIT %s""", (limit,))
    pk = [r["store_id"] for r in android]
    for i in range(0, len(pk), 150):
        if _out_of_time(stats):
            break  # the rest is still unchecked and comes next time
        chunk = pk[i:i + 150]
        try:
            recs = apple.lookup_bundle(chunk)
        except HttpError as e:
            _errors(stats, str(e))
            continue
        for rec in recs:
            if rec.get("is_game"):
                ingest.upsert_app(rec, "discovery")
                stats["ios_found"] += 1
        db.x("""UPDATE apps SET extra = extra || '{"cross_checked": true}' WHERE platform='android' AND store_id = ANY(%s)""", (chunk,))
    return stats


# =================================================================================== Steam
@job("steam_daily", {"trigger": "cron", "hour": 9, "minute": 0},
     "Steam new releases, top sellers, coming soon, most played (+ SteamSpy owner ranges and CCU).")
def steam_daily(detail_budget: int = 160) -> dict:
    stats: dict = {"lists": 0, "details": 0}
    lists: dict[str, list[str]] = {}
    try:
        feat = steam.featured(config.STEAM_COUNTRY)
        for k, items in feat.items():
            lists[f"steam_{k}"] = [i["appid"] for i in items]
        lists["steam_most_played"] = [r["appid"] for r in steam.most_played()]
    except HttpError as e:
        _errors(stats, str(e))
    try:
        lists["steam_weekly_top_sellers"] = [r["appid"] for r in steam.weekly_top_sellers(config.STEAM_COUNTRY)]
    except (HttpError, ValueError) as e:
        _errors(stats, f"weekly top sellers: {e}")
    spy: dict[str, dict] = {}
    try:
        for row in steam.steamspy_top("top100in2weeks"):
            spy[str(row["appid"])] = row
        lists["steam_top_2weeks_players"] = list(spy)
    except (HttpError, ValueError) as e:
        _errors(stats, f"steamspy: {e}")
    all_ids = list(dict.fromkeys(a for ids in lists.values() for a in ids))
    known = {r["store_id"]: r for r in db.q(
        "SELECT id, store_id, detail_fetched_at FROM apps WHERE platform='steam' AND store_id = ANY(%s)", (all_ids,))}
    for appid in all_ids:
        k = known.get(appid)
        if k and k["detail_fetched_at"] and k["detail_fetched_at"] > datetime.now(timezone.utc) - timedelta(days=7) and appid not in spy:
            continue
        if stats["details"] >= detail_budget:
            break
        try:
            rec = steam.app_details(appid, config.STEAM_COUNTRY)
        except HttpError as e:
            _errors(stats, f"{appid}: {e}")
            continue
        if not rec:
            continue
        s = spy.get(appid)
        if s:
            lo, hi = steam.owners_range(s.get("owners"))
            rec["installs_min"] = lo
            rec["metrics"] = {"owners_low": lo, "owners_high": hi, "ccu": s.get("ccu"),
                              "positive": s.get("positive"), "negative": s.get("negative")}
        ingest.upsert_app(rec, "steam")
        stats["details"] += 1
    for chart, ids in lists.items():
        # Games only: the store lists also carry hardware (Steam Deck, Steam Machine) and software. Unknown type stays.
        app_ids = [r["id"] for r in db.q(
            """SELECT id, store_id FROM apps WHERE platform='steam' AND store_id = ANY(%s) AND is_game IS NOT FALSE
               ORDER BY array_position(%s::text[], store_id)""",
            (ids, ids))]
        if app_ids:
            ingest.record_chart("steam", config.STEAM_COUNTRY, chart, "games", app_ids, "steam_store")
            stats["lists"] += 1
    _refresh_dev_counts()
    return stats


@job("steam_catalog", {"trigger": "cron", "day_of_week": "sun", "hour": 10, "minute": 0},
     "Incremental Steam catalog via IStoreService/GetAppList (only when SCOUT_STEAM_API_KEY is set).", stale_after_h=24 * 8)
def steam_catalog() -> dict:
    if not config.STEAM_API_KEY:
        return {"skipped": True, "reason": "SCOUT_STEAM_API_KEY not set"}
    since = db.val("SELECT (value->>'since')::bigint FROM kv WHERE key='steam_catalog'")
    resp = steam.app_list(if_modified_since=since)
    apps = resp.get("apps", [])
    n = _enqueue("steam", [str(a["appid"]) for a in apps], "steam_catalog", 7)
    db.x("INSERT INTO kv(key, value) VALUES ('steam_catalog', %s) ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_at=now()",
         (db.j({"since": int(time.time())}),))
    return {"changed": len(apps), "queued": n}


# =================================================================================== publishers / ads
@job("app_ads_txt", {"trigger": "cron", "hour": 11, "minute": 0},
     "Fetches app-ads.txt of developer websites (incl. publisher seeds) for publisher detection.")
def app_ads_txt(limit: int = 500) -> dict:
    stats: dict = {"fetched": 0, "with_file": 0}
    domains: list[str] = []
    for p in db.q("SELECT domains FROM publishers"):
        domains += p["domains"] or []
    for r in db.q("""SELECT DISTINCT website FROM developers d WHERE website IS NOT NULL AND is_game_dev""" ):
        dom = appads.domain_of(r["website"])
        if dom:
            domains.append(dom)
    # Until sites were paused one by one (2026-12-05), a few dead ones stopped the requests to all: those were never asked.
    fresh = {r["domain"] for r in db.q("""SELECT domain FROM app_ads_txt WHERE fetched_at > now() - interval '14 days'
                                          AND error IS DISTINCT FROM 'app_ads_txt: paused after repeated failures'""")}
    todo = [d for d in dict.fromkeys(domains) if d not in fresh and d.split(".")[-1] not in ("app",)][:limit]
    for d in _rotating("app_ads_txt", todo, queue=True):
        if _out_of_time(stats):
            break
        res = appads.fetch_domain(d)
        db.x("""INSERT INTO app_ads_txt(domain, fetched_at, http_status, lines, variables, sha256, error)
                VALUES (%s, now(), %s, %s, %s, %s, %s) ON CONFLICT (domain) DO UPDATE SET fetched_at=now(),
                http_status=EXCLUDED.http_status, lines=EXCLUDED.lines, variables=EXCLUDED.variables,
                sha256=EXCLUDED.sha256, error=EXCLUDED.error""",
             (d, res["http_status"], db.j(res["lines"]), db.j(res["variables"]), res["sha256"], res["error"]))
        stats["fetched"] += 1
        stats["with_file"] += bool(res["lines"])
    return stats


@job("publishers", {"trigger": "cron", "hour": 11, "minute": 45}, "Recomputes publisher evidence and studio -> publisher links.", group="analyze")
def publishers_job() -> dict:
    from .analysis import publishers
    return publishers.run_all()


@job("ads_import", {"trigger": "interval", "hours": 6},
     "Ad creatives: AdScope database (read-only) + Meta Ad Library API for watched games (needs token).", stale_after_h=7)
def ads_import() -> dict:
    stats: dict = {"adscope": 0, "meta": 0, "linked": 0}
    for r in ad_sources.adscope_ads():
        cr = ad_sources.adscope_to_creative(r)
        stats["adscope"] += _save_creative(cr)
    if config.META_ACCESS_TOKEN:
        watched = db.q("""SELECT a.id, a.title FROM apps a JOIN list_items li ON li.app_id=a.id
                          WHERE a.is_game GROUP BY a.id LIMIT 40""")
        for w in watched:
            try:
                for ad in ad_sources.meta_search(search_terms=w["title"], limit=50):
                    cr = ad_sources.meta_to_creative(ad)
                    stats["meta"] += _save_creative(cr)
            except (HttpError, RuntimeError) as e:
                _errors(stats, str(e))
                break
    else:
        stats["meta_status"] = "blocked: SCOUT_META_ACCESS_TOKEN not set"
    stats["linked"] = link_ads()
    return stats


_CREATIVE = ("source", "source_ad_id", "app_id", "network", "advertiser", "advertiser_id", "format", "countries", "platforms",
             "first_seen", "last_seen", "media_url", "thumb_url", "landing_url", "view_url", "title", "body", "status",
             "impressions", "impressions_gain", "gain_since", "ads", "playable_url", "raw")
_CREATIVE_LATEST = {"last_seen", "landing_url", "status", "impressions", "impressions_gain", "gain_since", "ads", "raw"}


def _save_creative(cr: dict) -> int:
    """Insert or refresh one creative. Fields of _CREATIVE_LATEST always take the new value; the others keep their old
    value when the source gives none this time."""
    sets = [f"{c} = EXCLUDED.{c}" if c in _CREATIVE_LATEST else f"{c} = coalesce(EXCLUDED.{c}, ad_creatives.{c})"
            for c in _CREATIVE if c not in ("source", "source_ad_id", "first_seen")]
    return db.x(
        f"""INSERT INTO ad_creatives({", ".join(_CREATIVE)}) VALUES ({", ".join(f"%({c})s" for c in _CREATIVE)})
            ON CONFLICT (source, source_ad_id) DO UPDATE SET {", ".join(sets)},
              first_seen = LEAST(ad_creatives.first_seen, EXCLUDED.first_seen), fetched_at = now()""",
        {**dict.fromkeys(_CREATIVE), **cr, "raw": db.j(cr.get("raw") or {})},
    )


def link_ads() -> int:
    """Attach creatives to apps: AdScope game bundle ids / package ids first, then exact advertiser name = app title."""
    n = db.x("""UPDATE ad_creatives c SET app_id = a.id FROM apps a
                WHERE c.app_id IS NULL AND ((a.platform='ios' AND a.bundle_id = c.raw->>'ios_bundle_id')
                   OR (a.platform='android' AND a.store_id = c.raw->>'android_package_id'))""")
    n += db.x("""UPDATE ad_creatives c SET app_id = a.id FROM apps a
                 WHERE c.app_id IS NULL AND c.title IS NOT NULL AND lower(a.title) = lower(c.title) AND a.is_game
                   AND c.source <> 'snap_api'""")  # its titles are headlines, and it links by store id
    return n


# ----------------------------------------------------------------------------------- Snapchat Ads Gallery
SNAP_PAGES = 800  # 10 ads each; on 2026-12-06 Voodoo had 70 pages, Easybrain more than 250
SNAP_PAGES_SHORT = 20  # for names of up to 5 letters, which are part of many others ("King" finds Booking.com)
SNAP_TURN = 40  # pages of one name per run: the first cloud run spent all its time on Easybrain
SNAP_UNFINISHED = 3  # names that go on with their next pages per run, before new names
SNAP_STRAY = 5  # pages after which a name that only finds other companies ("Peak", "Homa") is given up
SNAP_OTHER = 20  # pages after which a company is given up whose ads show none of our games (brands, streaming services)
SNAP_STOPPED = 30  # stopped videos kept per game, the most seen ones; active ones are all kept
SNAP_HISTORY = 20  # checks whose views are kept per video
SNAP_AGAIN = {"new apps": 1, "ads": 3, "none": 14}  # days until a name is searched again


def _snap_due() -> list[str]:
    """Names to search now: publishers and marked studios first, then by turns a studio with a new game high in the
    charts (best rank first) and one of the biggest studios. Marked studios and those with a new hit are asked for again
    after a few days even when they had no ads: they may begin to advertise."""
    waiting = {r["term"]: r["fresh"] for r in db.q(
        """SELECT term, checked_at > now() - make_interval(days => %s) AS fresh FROM ad_searches
           WHERE source=%s AND next_check > now()""", (SNAP_AGAIN["ads"], snap.SOURCE))}
    studios = db.q("""SELECT d.name, coalesce(d.extra->>'seller_name', d.extra->>'legal_name') AS legal, d.starred OR d.watched AS marked,
                             min(a.best_rank) FILTER (WHERE a.best_rank <= 20 AND a.released_at > now() - interval '90 days') AS hit
                      FROM developers d JOIN apps a ON a.developer_id = d.id
                      WHERE a.is_game AND a.platform IN ('ios', 'android') AND a.status = 'active'
                      GROUP BY d.id ORDER BY max(a.rating_count) DESC NULLS LAST, d.id""")
    hits = sorted((s for s in studios if s["hit"]), key=lambda s: s["hit"])
    big = [s for s in studios if not s["hit"]]
    publishers = queries.publisher_ad_names()
    terms = {t.lower(): t for t in publishers}
    soon: set[str] = set()
    for s in [s for s in studios if s["marked"]] + [s for pair in zip_longest(hits, big) for s in pair if s]:
        for t in snap.search_terms(s["name"], s["legal"], covered_by=publishers):
            terms.setdefault(t.lower(), t)
            if s["hit"] or s["marked"]:
                soon.add(t.lower())
    return [t for k, t in terms.items() if k not in waiting or k in soon and not waiting[k]]


def _snap_apps(ads: list[dict]) -> dict[str, dict]:
    """The tracked apps among the advertised ones by store id, with the store id of their version on the other store."""
    return {r["store_id"]: r for r in db.q(
        """SELECT a.id, a.store_id, a.title, a.counterpart_id, c.store_id AS twin FROM apps a LEFT JOIN apps c ON c.id = a.counterpart_id
           WHERE (a.platform='ios' AND a.store_id = ANY(%s)) OR (a.platform='android' AND a.store_id = ANY(%s))""",
        (list({a["ios"] for a in ads if a["ios"]}), list({a["android"] for a in ads if a["android"]})))}


def _snap_pair(ads: list[dict], apps: dict[str, dict]) -> int:
    """Join the iOS and Android listings of a game whose ids do not match: an ad names both, or one payer advertises both
    and their titles are equal, or begin alike and share a video."""
    def title(store_id: str, head: bool = False) -> str:
        t = apps[store_id]["title"].casefold()
        return (re.split(r"\s[-–—|]\s|[:™®!]", t)[0] if head else t).strip()

    named: set[tuple[str, str]] = set()
    shown: dict[tuple, tuple[set[str], set[str]]] = defaultdict(lambda: (set(), set()))  # payer, video -> iOS, Android ids
    for ad in ads:
        if ad["ios"] in apps and ad["android"] in apps:
            named.add((ad["ios"], ad["android"]))
        for key in ((ad["payer"], None), (ad["payer"], snap.creative_file(ad))):
            shown[key][0].update({ad["ios"]} & apps.keys())
            shown[key][1].update({ad["android"]} & apps.keys())
    alike = {(i, a) for (payer, video), (ios, android) in shown.items() if payer for i in ios for a in android
             if title(i) == title(a) or video and title(i, True) == title(a, True)}
    n = 0
    for i, a in sorted(named) + sorted(alike - named):
        if apps[i]["counterpart_id"] is None and apps[a]["counterpart_id"] is None:
            for x, y in ((apps[i], apps[a]), (apps[a], apps[i])):
                db.x("UPDATE apps SET counterpart_id=%s WHERE id=%s AND counterpart_id IS NULL", (y["id"], x["id"]))
                x["counterpart_id"], x["twin"] = y["id"], y["store_id"]
            n += 1
    return n


def _snap_give_up(term: str, pages: int, ads: list[dict]) -> bool:
    """Whether the first pages show that the rest is not worth reading."""
    if pages not in (SNAP_STRAY, SNAP_OTHER) or _snap_apps(ads):
        return False
    return pages == SNAP_OTHER or not any(snap.paid_by(a["payer"], term) for a in ads)


def _snap_read(term: str, stats: dict) -> tuple[list[dict], bool, bool]:
    """The ads of the last 12 months whose payer name contains `term`, whether the read is finished and whether these are
    all ads. A name gets SNAP_TURN pages per run: what was read so far waits in kv and the next run goes on from there."""
    key = f"snap_read:{term.lower()}"
    saved = db.val("SELECT value FROM kv WHERE key=%s", (key,)) or {}
    ads, n, complete = saved.get("ads", []), saved.get("pages", 0), True
    turn = n + SNAP_TURN
    cap = SNAP_PAGES if len(term) > 5 else SNAP_PAGES_SHORT
    try:
        for page, link in snap.pages(term, saved.get("link")):
            stats["pages"] += 1
            n += 1
            ads += page
            if not link:
                break
            if n >= cap or _snap_give_up(term, n, ads):
                complete = False
                break
            if n >= turn or _out_of_time(stats):
                _kv_put(key, {"term": term, "link": link, "pages": n, "ads": ads})
                return ads, False, False
    except HttpError as e:
        if not saved or e.status not in (400, 404, 410):
            raise
        db.x("DELETE FROM kv WHERE key=%s", (key,))  # the saved link is too old: read the name from the start
        return _snap_read(term, stats)
    db.x("DELETE FROM kv WHERE key=%s", (key,))
    return ads, True, complete


def _snap_growth(row: dict, old: dict | None, searched: date | None, complete: bool, today: date) -> None:
    """Snapchat does not say whether an ad is being shown, so every complete read keeps the day's views: more than at the
    read before means it still is. `searched`: the day of the last complete read for this name."""
    seen = dict((old["raw"] or {}).get("seen") or {}) if old else {}
    if old:
        # Views do not go down: a lower sum means that an old ad left the gallery or was not read this time.
        row["impressions"] = max(row["impressions"], old["impressions"] or 0)
        row["last_seen"] = max((d for d in (old["last_seen"], row["last_seen"]) if d), default=None)
        row |= {"impressions_gain": old["impressions_gain"], "gain_since": old["gain_since"]}
    if complete:
        before = max((d for d in seen if d < today.isoformat()), default=None)
        if before:
            row |= {"impressions_gain": row["impressions"] - seen[before], "gain_since": date.fromisoformat(before)}
        elif not seen and searched and searched < today and row["first_seen"] and row["first_seen"] >= searched:
            row |= {"impressions_gain": row["impressions"], "gain_since": searched}  # started after the last read
        if row.get("impressions_gain"):
            row["last_seen"] = today
        seen[today.isoformat()] = row["impressions"]
    elif old:
        row["ads"] = max(row["ads"], old["ads"] or 0)
    row["raw"]["seen"] = dict(sorted(seen.items())[-SNAP_HISTORY:])


def _snap_store(term: str, ads: list[dict], finished: bool, complete: bool, stats: dict) -> None:
    """Save the videos of tracked games and queue apps we do not know yet, also while a long read is not finished. Then
    note the search."""
    today = datetime.now(timezone.utc).date()
    last = db.q1("SELECT checked_at, complete FROM ad_searches WHERE source=%s AND term=%s", (snap.SOURCE, term.lower()))
    searched = last["checked_at"].astimezone(timezone.utc).date() if last and last["complete"] else None
    apps = _snap_apps(ads)
    stats["paired"] += _snap_pair(ads, apps)
    rows = snap.creatives(ads, today, {r["store_id"]: r["twin"] for r in apps.values() if r["twin"] and not r["store_id"].isdigit()})
    old = {r["source_ad_id"]: r for r in db.q(
        """SELECT source_ad_id, last_seen, impressions, impressions_gain, gain_since, ads, raw FROM ad_creatives
           WHERE source=%s AND source_ad_id = ANY(%s)""",
        (snap.SOURCE, [r["source_ad_id"] for r in rows]))}
    unknown: dict[str, set[str]] = {"ios": set(), "android": set()}
    games: set[int] = set()
    matched = 0
    for row in rows:
        ids = {"ios": row["raw"]["ios_app_id"], "android": row["raw"]["android_package_id"]}
        ios, android = apps.get(ids["ios"] or ""), apps.get(ids["android"] or "")
        if ios or android or snap.paid_by(row["advertiser"], term):
            for platform, app in (("ios", ios), ("android", android)):
                if ids[platform] and not app:
                    unknown[platform].add(ids[platform])
        if not (ios or android):
            continue
        app_id = ios["id"] if ios else android["counterpart_id"] or android["id"]
        _snap_growth(row, old.get(row["source_ad_id"]), searched, complete, today)
        stats["videos"] += _save_creative({**row, "app_id": app_id})
        games.add(app_id)
        matched += row["ads"]
    queued = sum(_enqueue(platform, sorted(new), "snap_ads", 3) for platform, new in unknown.items())
    stats["games"] += len(games)
    stats["queued"] += queued
    if not finished:
        return
    db.x("""DELETE FROM ad_creatives WHERE id IN (
              SELECT id FROM (SELECT id, row_number() OVER (PARTITION BY app_id ORDER BY impressions DESC, id) AS n FROM ad_creatives
                              WHERE source=%s AND status='stopped' AND app_id = ANY(%s)) x WHERE n > %s)""",
         (snap.SOURCE, list(games), SNAP_STOPPED))
    if complete:  # the gallery shows 12 months: videos it has not returned for a month are gone from it
        db.x("""DELETE FROM ad_creatives WHERE source=%s AND fetched_at < now() - interval '30 days'
                AND starts_with(lower(advertiser), %s)""", (snap.SOURCE, term.lower()))
    # Apps found for the first time are looked up within a day; their ads are saved at the next search.
    again = SNAP_AGAIN["new apps" if queued and not last else "ads" if matched else "none"]
    _snap_note(term, len(ads), matched, complete, again)


def _snap_note(term: str, found: int, matched: int, complete: bool, days: int, error: str | None = None) -> None:
    db.x("""INSERT INTO ad_searches(source, term, next_check, found, matched, complete, error)
            VALUES (%s, %s, now() + make_interval(days => %s), %s, %s, %s, %s)
            ON CONFLICT (source, term) DO UPDATE SET checked_at=now(), next_check=EXCLUDED.next_check, found=EXCLUDED.found,
              matched=EXCLUDED.matched, complete=EXCLUDED.complete, error=EXCLUDED.error""",
         (snap.SOURCE, term.lower(), days, found, matched, complete, error))


@job("snap_ads", {"trigger": "interval", "hours": 1},
     "Snapchat Ads Gallery (official public API, EU ads of the last 12 months): videos, views and playables of tracked "
     "games, searched by studio and publisher name.", stale_after_h=2)
def snap_ads(limit: int = 250) -> dict:
    stats: dict = {"searches": 0, "unfinished": 0, "pages": 0, "videos": 0, "games": 0, "queued": 0, "paired": 0}
    db.x("DELETE FROM kv WHERE starts_with(key, 'snap_read') AND updated_at < now() - interval '12 hours'")  # old page links
    begun = [r["term"] for r in db.q("SELECT value->>'term' AS term FROM kv WHERE starts_with(key, 'snap_read:') ORDER BY updated_at")]
    due = _snap_due()
    order = [t for t in begun if t in due][:SNAP_UNFINISHED] + [t for t in due if t not in begun]
    for term in order[:limit]:
        if _out_of_time(stats):
            break
        try:
            ads, finished, complete = _snap_read(term, stats)
        except HttpError as e:
            _errors(stats, f"{term}: {e}")
            if e.status in (400, 404, 422):  # this name is refused: not again before its usual turn
                _snap_note(term, 0, 0, False, SNAP_AGAIN["none"], str(e)[:300])
                continue
            break  # down, paused or asking for less: the next run tries again
        _snap_store(term, ads, finished, complete, stats)
        stats["searches" if finished else "unfinished"] += 1
    stats["waiting"] = len(due) - stats["searches"]
    return stats


# =================================================================================== analysis
# ----------------------------------------------------------------------------------- ads on Google
GOOGLE_HISTORY = 60  # weekly reads whose number of running ads is kept


def _google_studios() -> list[dict]:
    """Studios with games and the names their company may advertise under: the store account and the legal name (the seller
    on the App Store, the verified name on Google Play), and those of the account that has most of their games on the other
    store. That account's address also tells the country of an App Store account, which has none."""
    studios = {r["id"]: {**r, "also": []} for r in db.q(
        """SELECT id, platform, country, game_count AS games, ARRAY[name, coalesce(extra->>'seller_name', extra->>'legal_name')] AS names
           FROM developers WHERE platform IN ('ios', 'android') AND game_count > 0""")}
    own = {i: s["country"] for i, s in studios.items()}
    for r in db.q("""SELECT id, other FROM (SELECT a.developer_id AS id, c.developer_id AS other, count(*) AS n,
                                                   sum(count(*)) OVER (PARTITION BY a.developer_id) AS of
                                            FROM apps a JOIN apps c ON c.id = a.counterpart_id
                                            WHERE a.is_game AND c.developer_id IS NOT NULL GROUP BY 1, 2) x WHERE n * 2 > of"""):
        if r["id"] in studios and r["other"] in studios:
            s = studios[r["id"]]
            s["also"], s["country"] = studios[r["other"]]["names"], s["country"] or own[r["other"]]
    return list(studios.values())


def _google_row(a: dict, day: str) -> dict:
    return {"id": a["id"], "name": a["name"] or a["legal"] or a["id"], "legal_name": a["legal"], "country": a["country"], "day": day,
            **{k: a[k] for k in ("ads", "all_ads", "running", "month", "new")}, "new_before": a["before"],
            "views_min": a["views"][0], "views_max": a["views"][1], "play_views": a["shown_on"].get("play", 0),
            "first_day": a["first"], "last_day": a["last"],
            **{k: db.j(a[k]) for k in ("formats", "shown_on", "countries", "months", "top", "accounts")}, "history": db.j({day: a["running"]})}


@job("google_ads", {"trigger": "interval", "hours": 6},
     "Ads on Google by studio: matches the weekly read of Google's Ads Transparency Center files (EEA and Turkey, last 12 "
     "months) with the studios.", group="analyze", stale_after_h=24 * 8)
def google_ads_job() -> dict:
    if not config.GOOGLE_ADS_FILE or not Path(config.GOOGLE_ADS_FILE).exists():
        return {"skipped": True, "reason": "no read of Google's files here (SCOUT_GOOGLE_ADS_FILE)"}
    meta, advertisers = google_ads.load(config.GOOGLE_ADS_FILE)
    companies = google_ads.companies(advertisers, _google_studios(), meta["day"])
    rows = [_google_row(a, meta["day"]) for a, _ in companies]
    links = [(a["id"], studio) for a, ours in companies for studio in ours]
    if not rows:
        raise ValueError("the read of Google's files has no company with ads for games")  # keep what we have
    cols = list(rows[0])
    with db.conn() as c, c.transaction():
        c.cursor().executemany(
            f"""INSERT INTO google_advertisers({", ".join(cols)}) VALUES ({", ".join(f"%({k})s" for k in cols)})
                ON CONFLICT (id) DO UPDATE SET {", ".join(f"{k} = EXCLUDED.{k}" for k in cols if k not in ("id", "history"))},
                  history = (SELECT jsonb_object_agg(key, value) FROM (
                    SELECT key, value FROM jsonb_each(google_advertisers.history || EXCLUDED.history) ORDER BY key DESC LIMIT {GOOGLE_HISTORY}) h)""",
            rows)
        gone = c.execute("DELETE FROM google_advertisers WHERE NOT id = ANY(%s)", ([r["id"] for r in rows],)).rowcount
        c.execute("DELETE FROM google_advertiser_studios")
        c.cursor().executemany("INSERT INTO google_advertiser_studios(advertiser_id, developer_id) VALUES (%s, %s)", links)
    _kv_put("google_ads", meta)
    return {"day": meta["day"], "companies": len(rows), "with_studio": len({a for a, _ in links}), "studios": len({s for _, s in links}),
            "gone": gone}


@job("tag_refresh", {"trigger": "cron", "hour": 2, "minute": 30}, "Re-applies rule tags to every app (after taxonomy changes).", group="analyze")
def tag_refresh() -> dict:
    from .analysis import tags as tagging
    n = 0
    with db.conn() as c:
        tagging.seed(c)
        for app in c.execute("SELECT * FROM apps WHERE detail_fetched_at IS NOT NULL").fetchall():
            new = tagging.tags_for(app)
            with c.transaction():
                c.execute("DELETE FROM app_tag_sources WHERE app_id=%s AND source='rule'", (app["id"],))
                for tag, src in new:
                    c.execute("INSERT INTO app_tag_sources(app_id, tag, source) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING", (app["id"], tag, src))
                c.execute(f"UPDATE apps SET tags = {tagging.TAGS_EXPR} WHERE id=%s", (app["id"], app["id"]))
            n += 1
    return {"apps": n}


@job("radar", {"trigger": "cron", "hour": "7,19", "minute": 30}, "Builds the Daily Radar for yesterday and today.", group="analyze", stale_after_h=13)
def radar_job() -> dict:
    from .analysis import radar
    out = {}
    for d in (date.today() - timedelta(days=1), date.today()):
        out[str(d)] = radar.build(d)
    if config.AI_DAILY_DIGEST and config.AI_PROVIDER != "none":
        from .ai import tasks
        out["digest"] = tasks.radar_digest(date.today() - timedelta(days=1))
    return out


@job("xray_queue", {"trigger": "interval", "minutes": 2}, "Runs queued X-Ray / Game DNA analyses one at a time.",
     group="analyze", stale_after_h=1)
def xray_queue() -> dict:
    from . import xray
    done = []
    for _ in range(3):
        rid = xray.next_queued()
        if not rid:
            break
        done.append(xray.run(rid))
    return {"ran": len(done), "results": done}


@job("xray_auto", {"trigger": "interval", "hours": 6},
     "Queues X-Rays (APKPure download, detect mode) for the biggest Android games without a recent report.",
     group="analyze", stale_after_h=7)
def xray_auto(limit: int | None = None) -> dict:
    from . import xray
    limit = config.XRAY_AUTO_PER_RUN if limit is None else limit
    if limit <= 0:
        return {"skipped": True, "reason": "SCOUT_XRAY_AUTO_PER_RUN is 0"}
    if not xray.extractor_ready() or not shutil.which("apkeep"):
        return {"skipped": True, "reason": "Aqua extractor or apkeep missing (python -m scout doctor)"}
    free = shutil.disk_usage(config.XRAY_DIR).free / 1e9
    if free < config.DISK_MIN_FREE_GB + 4:
        return {"skipped": True, "reason": f"disk guard: {free:.1f} GB free"}
    # one report per game: skip games queued / running, done in the last 60 days, or failed in the last 14 days
    rows = db.q("""SELECT a.store_id FROM apps a WHERE a.platform='android' AND a.is_game AND a.status='active'
                     AND NOT EXISTS (SELECT 1 FROM xray_reports r WHERE (r.app_id = a.id OR r.package = a.store_id)
                         AND (r.status IN ('queued', 'running')
                              OR (r.status = 'done' AND r.finished_at > now() - interval '60 days')
                              OR (r.status = 'failed' AND r.finished_at > now() - interval '14 days')))
                   ORDER BY a.priority, a.installs_exact DESC NULLS LAST LIMIT %s""", (limit,))
    for r in rows:
        xray.queue(r["store_id"], "apkpure")
    return {"queued": len(rows)}


@job("exodus_trackers", {"trigger": "cron", "hour": 12, "minute": 30},
     "εxodus Privacy tracker lists for top Android games without an X-Ray (needs SCOUT_EXODUS_TOKEN; 150/day).",
     group="analyze", stale_after_h=48)
def exodus_trackers(limit: int = 150) -> dict:
    from . import xray
    if not config.EXODUS_TOKEN:
        return {"skipped": True, "reason": "SCOUT_EXODUS_TOKEN not set"}
    stats: dict = {"imported": 0, "no_report": 0}
    rows = db.q("""SELECT a.id, a.store_id FROM apps a WHERE a.platform='android' AND a.is_game AND a.status='active'
                     AND NOT EXISTS (SELECT 1 FROM xray_reports r WHERE r.app_id=a.id AND r.status='done'
                                     AND r.finished_at > now() - interval '60 days')
                     AND coalesce((a.extra->>'exodus_checked_at')::timestamptz, 'epoch') < now() - interval '30 days'
                   ORDER BY a.priority, a.installs_exact DESC NULLS LAST LIMIT %s""", (limit,))
    if not rows:
        return stats
    try:
        trackers = ad_sources.exodus_trackers()
    except (HttpError, RuntimeError) as e:
        _errors(stats, f"tracker list: {e}")
        return stats
    for r in rows:
        if _out_of_time(stats):
            break
        try:
            rid = xray.import_exodus(r["store_id"], r["id"], trackers)
        except (HttpError, RuntimeError, ValueError) as e:
            _errors(stats, f"{r['store_id']}: {e}")
            continue
        stats["imported" if rid else "no_report"] += 1
        db.x("UPDATE apps SET extra = extra || jsonb_build_object('exodus_checked_at', now()) WHERE id=%s", (r["id"],))
    try:
        from .analysis import publishers
        publishers.detect_sdk_evidence()
        publishers.resolve()
    except Exception:  # noqa: BLE001
        log.exception("publisher update after exodus failed")
    return stats


@job("ai_tagging", {"trigger": "cron", "hour": 10, "minute": 40}, "AI tags games the keyword rules could not place (40/day).",
     group="analyze", stale_after_h=48)
def ai_tagging() -> dict:
    if config.AI_PROVIDER == "none":
        return {"skipped": True, "reason": "SCOUT_AI_PROVIDER=none"}
    from .ai import tasks
    return tasks.ai_tag(40)


@job("opportunities", {"trigger": "cron", "hour": 8, "minute": 0}, "Game Opportunity Engine scores.", group="analyze")
def opportunities_job() -> dict:
    from .analysis import opportunity
    return opportunity.compute()


@job("alerts", {"trigger": "interval", "minutes": 10}, "Evaluates alert rules against new events and delivers them.", group="analyze", stale_after_h=1)
def alerts_job() -> dict:
    from .analysis import alerts
    return alerts.evaluate()


def _refresh_dev_counts() -> None:
    db.x("""UPDATE developers d SET app_count = s.apps, game_count = s.games FROM (
              SELECT developer_id, count(*) AS apps, count(*) FILTER (WHERE is_game) AS games FROM apps GROUP BY 1) s
            WHERE s.developer_id = d.id AND (d.app_count, d.game_count) IS DISTINCT FROM (s.apps, s.games)""")


@job("maintenance", {"trigger": "cron", "hour": 2, "minute": 0}, "Developer counts (also refreshed after each collection job), old snapshot thinning, VACUUM ANALYZE.", group="system")
def maintenance() -> dict:
    _refresh_dev_counts()
    thinned = db.x("""DELETE FROM app_snapshots WHERE day < current_date - 400 AND extract(isodow FROM day) <> 1""")
    old_runs = db.x("DELETE FROM job_runs WHERE started_at < now() - interval '60 days'")
    with db.conn() as c:
        c.execute("VACUUM ANALYZE")
    return {"snapshots_thinned": thinned, "job_runs_pruned": old_runs}


@job("remote_publish", {"trigger": "interval", "minutes": 2},
     "Remote access: publishes the Cloudflare tunnel address to the Firebase launcher page when it changes "
     "(only with SCOUT_REMOTE_ENABLED=true).", group="system", stale_after_h=1)
def remote_publish(force: bool = False) -> dict:
    from . import remote
    return remote.publish(force)


@job("backup", {"trigger": "cron", "hour": 1, "minute": 30}, "pg_dump (custom format) into data/backups, keeps the newest 5.", group="system")
def backup() -> dict:
    pg_dump = shutil.which("pg_dump") or "/opt/homebrew/bin/pg_dump"
    free_gb = shutil.disk_usage(config.BACKUP_DIR).free / 1e9
    if free_gb < config.DISK_MIN_FREE_GB:
        return {"skipped": True, "reason": f"only {free_gb:.1f} GB free"}
    out = config.BACKUP_DIR / f"aquascout-{datetime.now():%Y%m%d-%H%M}.dump"
    subprocess.run([pg_dump, "-Fc", "-Z", "6", "-f", str(out), db.url()], check=True, timeout=3600)
    dumps = sorted(config.BACKUP_DIR.glob("aquascout-*.dump"))
    for old in dumps[:-5]:
        old.unlink()
    return {"file": out.name, "mb": round(out.stat().st_size / 1e6, 1), "kept": min(len(dumps), 5)}
