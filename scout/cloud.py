"""Cloud runs (GitHub Actions, see Docs/CLOUD.md): no worker stays up. Each run of the workflow restores the database,
calls `run()` for a fixed time budget, saves the database again and publishes the static website.

Jobs run in lanes, one thread per lane, so the polite per-source pacing in scout/http.py overlaps instead of adding
up: Apple's feeds, Apple's lookup API, App Store pages, Google Play, Steam, Snapchat's ad gallery and other websites.
Inside a lane the due jobs share the lane's remaining time; a job that reaches its deadline stops between two requests
and the next run continues where it stopped (deadlines and rotating cursors in scout/jobs.py). When a lane's jobs finish
early, its queue jobs run again (at most once a minute) until the lane's time is up: other lanes keep finding new apps,
which would otherwise wait for the next run's apple_enrich. Analysis jobs run after collection.

Runs come about every hour (config.CLOUD_EVERY_H). A job that the full app runs daily or weekly is due at the run
nearest its period; a rotating job (daily charts, new-app feeds, reviews, studio pages, app-ads.txt) finishes its cycle
over as many runs as it needs and starts the next cycle once its period has passed, so the daily charts are still captured once a day.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from . import config, db
from .jobs import JOBS, rotation_cycle, run_job, set_deadline

log = logging.getLogger("scout.cloud")

LANES: dict[str, list[str]] = {
    "apple_rss": ["apple_charts_hourly", "apple_new_apps", "apple_charts_daily", "apple_reviews"],
    "apple_api": ["apple_enrich", "apple_discovery", "apple_dev_watch", "cross_store"],
    "apple_web": ["apple_pages"],
    "play": ["play_refresh", "play_discovery", "play_seed_lists", "play_dev_watch"],
    "steam": ["steam_daily", "steam_catalog"],
    "web": ["app_ads_txt", "exodus_trackers"],
    "snapchat": ["snap_ads"],
}
ANALYZE = ["google_ads", "tag_refresh", "publishers", "opportunities", "radar", "maintenance"]
# Not in the cloud: X-Ray needs the extractor and large downloads, ads_import reads the AdScope database on the Mac,
# alerts and AI tagging need the Mac (notifications, Claude Code), and the workflow replaces remote_publish and backup.
SKIP = frozenset({"xray_queue", "xray_auto", "ads_import", "alerts", "ai_tagging", "remote_publish", "backup"})
# Jobs that get time in every run: the hourly chart and the queue jobs.
EVERY_RUN = frozenset({"apple_charts_hourly", "apple_enrich", "apple_discovery", "apple_pages", "play_refresh",
                       "play_discovery", "snap_ads"})
# Jobs that work through a rotating cycle (jobs._rotating): every run while a cycle is open, then the next cycle once
# the job's period has passed since the last one began.
ROTATING = frozenset({"apple_charts_daily", "apple_new_apps", "apple_reviews", "apple_dev_watch", "play_dev_watch",
                      "app_ads_txt"})
RUN_EVERY_H = config.CLOUD_EVERY_H
# Queue jobs take the next batch of due rows each time they run, so they may run again while their lane has time.
# Not the chart and feed jobs: a second pass would capture the same charts twice.
REPEAT = frozenset({"apple_enrich", "apple_discovery", "apple_pages", "play_refresh", "play_discovery", "snap_ads"})
MIN_LEFT_S = 10.0  # a job needs at least this much of its lane's time to start
REPEAT_GAP_S = 60.0  # a queue job starts again at most once a minute (an empty queue costs one query)
SUMMARY = ("status", "error", "reason", "stopped_at_deadline", "seconds")
_UNIT_H = {"weeks": 168.0, "days": 24.0, "hours": 1.0, "minutes": 1 / 60, "seconds": 1 / 3600}


def period_h(name: str) -> float:
    """How often the job runs on the Mac, in hours (interval, or cron: daily / twice daily / weekly)."""
    s = dict(JOBS[name].schedule)
    if s.pop("trigger") == "interval":
        return sum(v * _UNIT_H[k] for k, v in s.items() if k in _UNIT_H)
    if "day_of_week" in s:
        return 168.0
    hours = str(s.get("hour", "*"))
    return 24.0 / (len(hours.split(",")) if hours != "*" else 24)


def _when(value) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None


def is_due(name: str, now: datetime, last: dict[str, datetime], cycles: dict[str, dict] | None = None) -> bool:
    """`last`: start of each job's last good run; `cycles`: the rotating jobs' current cycles (jobs.rotation_cycle)."""
    if name in SKIP or name not in JOBS:
        return False
    if name in EVERY_RUN:
        return True
    since = last.get(name)
    if name in ROTATING:
        cycle = (cycles or {}).get(name) or {}
        if cycle.get("left"):
            return True  # an open cycle continues in every run
        since = _when(cycle.get("started_at"))  # the period counts from the start of the last cycle
    if since is None:
        return True
    p = period_h(name)
    # Due at the run nearest the period: with hourly runs a daily job from 23.5 hours on, with six-hourly runs from 21.
    return now - since >= timedelta(hours=max(p - RUN_EVERY_H / 2, p * 0.75))


def plan(now: datetime | None = None, last: dict[str, datetime] | None = None,
         cycles: dict[str, dict] | None = None) -> dict[str, list[str]]:
    from .worker import last_ok_runs
    now = now or datetime.now(timezone.utc)
    last = last_ok_runs() if last is None else last
    cycles = {n: rotation_cycle(n) for n in ROTATING} if cycles is None else cycles
    out = {lane: [n for n in names if is_due(n, now, last, cycles)] for lane, names in LANES.items()}
    out["analyze"] = [n for n in ANALYZE if is_due(n, now, last, cycles)]
    return out


def reset_interrupted() -> int:
    """Each cloud run is the only process on its database, so a job still marked running was cut off: by the end of
    the last run (timeout) or by stopping the Mac's worker before the dump. The worker does the same at its start."""
    return db.x("""UPDATE job_runs SET status='failed', finished_at=now(), error='stopped while running (worker or cloud run ended)'
                   WHERE status='running'""")


def _record(results: dict[str, dict], name: str, r: dict) -> None:
    """Keep the summary of a job's runs: the last status, total seconds, how often it ran."""
    keep = {k: v for k, v in r.items() if k in SUMMARY}
    prev = results.get(name)
    if not prev or prev.get("status") == "deferred":
        results[name] = keep
        return
    keep["seconds"] = round(prev.get("seconds", 0) + keep.get("seconds", 0), 1)
    keep["runs"] = prev.get("runs", 1) + 1
    if prev.get("stopped_at_deadline"):
        keep["stopped_at_deadline"] = True
    results[name] = keep


def run(budget_min: float = 8.0, analyze_min: float = 2.0) -> dict:
    """Run the due jobs: collection lanes in parallel for `budget_min`, then analysis for `analyze_min`."""
    t0 = time.monotonic()
    todo = plan()
    end = t0 + budget_min * 60
    results: dict[str, dict] = {}

    def one(name: str, share: int) -> None:
        set_deadline(time.monotonic() + (end - time.monotonic()) / share)
        try:
            _record(results, name, run_job(name, "cloud"))
        finally:
            set_deadline(None)

    def lane(names: list[str]) -> None:
        for i, name in enumerate(names):
            if end - time.monotonic() < MIN_LEFT_S:
                results[name] = {"status": "deferred"}
                continue
            one(name, len(names) - i)
        # Time left: queue jobs that ran cleanly take another batch, at most once a minute each.
        again = [n for n in names if n in REPEAT and results[n].get("status") == "ok"]
        while again and end - time.monotonic() >= MIN_LEFT_S:
            started = time.monotonic()
            for i, name in enumerate(again):
                if end - time.monotonic() < MIN_LEFT_S:
                    break
                one(name, len(again) - i)
            again = [n for n in again if results[n].get("status") == "ok"]
            idle = REPEAT_GAP_S - (time.monotonic() - started)
            if idle > 0:
                time.sleep(max(0.0, min(idle, end - time.monotonic() - MIN_LEFT_S)))

    threads = [threading.Thread(target=lane, args=(names,), name=f"lane-{key}", daemon=True)
               for key, names in todo.items() if key != "analyze" and names]
    for t in threads:
        t.start()
    for t in threads:
        # Jobs stop at their deadline between two requests; the margin covers the request in flight.
        t.join(timeout=max(1.0, end - time.monotonic()) + 300)
    a_end = time.monotonic() + analyze_min * 60
    for name in todo["analyze"]:
        set_deadline(a_end)
        try:
            _record(results, name, run_job(name, "cloud"))
        finally:
            set_deadline(None)
    return {"seconds": round(time.monotonic() - t0, 1), "planned": todo, "jobs": results}
