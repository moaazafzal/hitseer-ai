"""Background worker: APScheduler runs every job on its schedule; overdue jobs run at start-up (catch-up
after the Mac slept or was off). Started by launchd (scripts/install-launchd.sh) or `python -m scout worker`."""
from __future__ import annotations

import logging
import logging.handlers
from datetime import datetime, timedelta, timezone

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.blocking import BlockingScheduler

from . import config, db, health, setup
from .jobs import JOBS, run_job

log = logging.getLogger("scout.worker")


def setup_logging(name: str) -> None:
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fh = logging.handlers.RotatingFileHandler(config.LOG_DIR / f"{name}.log", maxBytes=5_000_000, backupCount=3)
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root.handlers = [fh, sh]
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("apscheduler").setLevel(logging.WARNING)


INTERVAL_KEYS = ("weeks", "days", "hours", "minutes", "seconds")


def last_ok_runs() -> dict[str, datetime]:
    return {r["job"]: r["t"] for r in db.q(
        "SELECT job, max(started_at) AS t FROM job_runs WHERE status IN ('ok','partial','skipped') GROUP BY job")}


def overdue_jobs(now: datetime | None = None, last: dict[str, datetime] | None = None) -> list[str]:
    now = now or datetime.now(timezone.utc)
    last = last_ok_runs() if last is None else last
    return [name for name, j in JOBS.items()
            if last.get(name) is None or now - last[name] > timedelta(hours=j.stale_after_h)]


def resume_times(now: datetime, last: dict[str, datetime], skip: set[str] | frozenset[str] = frozenset()) -> dict[str, datetime]:
    """First run of each interval job after a (re)start: one interval after its last run, so a restart does not
    push an hourly or six-hourly job back by a whole interval; shortly after start-up when that time has passed.
    Jobs in `skip` (the catch-up list), cron jobs and jobs that never ran keep the plain schedule."""
    out: dict[str, datetime] = {}
    soon = 0
    for name, j in JOBS.items():
        trig = dict(j.schedule)
        if trig.pop("trigger") != "interval" or name in skip or name not in last:
            continue
        due = last[name] + timedelta(**{k: v for k, v in trig.items() if k in INTERVAL_KEYS})
        if due <= now + timedelta(seconds=30):
            due = now + timedelta(seconds=30 + 15 * soon)
            soon += 1
        out[name] = due
    return out


def main(catch_up: bool = True) -> None:
    setup_logging("worker")
    setup.init(quiet=True)
    health.install()
    db.x("UPDATE job_runs SET status='failed', finished_at=now(), error='worker stopped while running' WHERE status='running'")
    sched = BlockingScheduler(
        executors={"default": ThreadPoolExecutor(6)},
        job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 6 * 3600},
    )
    last, now = last_ok_runs(), datetime.now(timezone.utc)
    stale = overdue_jobs(now, last) if catch_up else []
    resume = resume_times(now, last, set(stale)) if catch_up else {}
    for j in JOBS.values():
        trig = dict(j.schedule)
        kind = trig.pop("trigger")
        if j.name in resume:
            trig["next_run_time"] = resume[j.name]
        sched.add_job(run_job, kind, args=[j.name, "schedule"], id=j.name, name=j.desc, **trig)
    if resume:
        log.info("interval jobs resume: %s", ", ".join(f"{n} {t.astimezone():%H:%M:%S}" for n, t in sorted(resume.items(), key=lambda x: x[1])))
    if catch_up:
        start = datetime.now()
        for i, name in enumerate(stale):
            sched.add_job(run_job, "date", args=[name, "catch-up"], id=f"catchup-{name}",
                          run_date=start + timedelta(seconds=5 + i * 20))
            log.info("catch-up queued: %s", name)
    log.info("worker started with %d jobs", len(JOBS))
    sched.start()
