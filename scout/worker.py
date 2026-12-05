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


def overdue_jobs() -> list[str]:
    last = {r["job"]: r["t"] for r in db.q(
        "SELECT job, max(started_at) AS t FROM job_runs WHERE status IN ('ok','partial','skipped') GROUP BY job")}
    now = datetime.now(timezone.utc)
    return [name for name, j in JOBS.items()
            if last.get(name) is None or now - last[name] > timedelta(hours=j.stale_after_h)]


def main(catch_up: bool = True) -> None:
    setup_logging("worker")
    setup.init(quiet=True)
    health.install()
    db.x("UPDATE job_runs SET status='failed', finished_at=now(), error='worker stopped while running' WHERE status='running'")
    sched = BlockingScheduler(
        executors={"default": ThreadPoolExecutor(6)},
        job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 6 * 3600},
    )
    for j in JOBS.values():
        trig = dict(j.schedule)
        kind = trig.pop("trigger")
        sched.add_job(run_job, kind, args=[j.name, "schedule"], id=j.name, name=j.desc, **trig)
    if catch_up:
        start = datetime.now()
        for i, name in enumerate(overdue_jobs()):
            sched.add_job(run_job, "date", args=[name, "catch-up"], id=f"catchup-{name}",
                          run_date=start + timedelta(seconds=5 + i * 20))
            log.info("catch-up queued: %s", name)
    log.info("worker started with %d jobs", len(JOBS))
    sched.start()
