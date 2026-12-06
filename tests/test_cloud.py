"""Cloud runs (Docs/CLOUD.md): which jobs a GitHub Actions run does, lanes, job deadlines and rotating cursors."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from scout import cloud, jobs

NOW = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)


def test_every_job_has_one_place_in_the_cloud():
    placed = [n for names in cloud.LANES.values() for n in names] + cloud.ANALYZE + sorted(cloud.SKIP)
    assert sorted(set(placed)) == sorted(jobs.JOBS), "a job missing here never runs in the cloud"
    assert len(placed) == len(set(placed)), "a job in two places would run twice at once"
    assert cloud.EVERY_RUN <= {n for names in cloud.LANES.values() for n in names}


def test_periods_follow_the_schedules(monkeypatch):
    fake = {"every_2h": {"trigger": "interval", "hours": 2}, "every_30m": {"trigger": "interval", "minutes": 30},
            "daily": {"trigger": "cron", "hour": 6, "minute": 5}, "twice": {"trigger": "cron", "hour": "6,18"},
            "weekly": {"trigger": "cron", "day_of_week": "mon", "hour": 4}}
    monkeypatch.setattr(cloud, "JOBS", {k: SimpleNamespace(schedule=v) for k, v in fake.items()})
    assert [cloud.period_h(k) for k in fake] == [2.0, 0.5, 24.0, 12.0, 168.0]


def test_every_real_schedule_has_a_period():
    assert all(cloud.period_h(n) > 0 for n in jobs.JOBS)


def test_when_a_job_is_due(monkeypatch):
    sched = {"apple_enrich": {"trigger": "interval", "minutes": 20}, "backup": {"trigger": "cron", "hour": 3},
             "daily": {"trigger": "cron", "hour": 6}, "weekly": {"trigger": "cron", "day_of_week": "sun", "hour": 4}}
    monkeypatch.setattr(cloud, "JOBS", {k: SimpleNamespace(schedule=v) for k, v in sched.items()})
    assert cloud.is_due("apple_enrich", NOW, {"apple_enrich": NOW})  # queue work gets time in every run
    assert not cloud.is_due("backup", NOW, {})  # the workflow saves the database itself
    assert not cloud.is_due("unknown", NOW, {})
    assert cloud.is_due("daily", NOW, {})  # never ran
    # Runs come about every 6 hours: a daily job is due from 21 hours on, not 24.
    assert cloud.is_due("daily", NOW, {"daily": NOW - timedelta(hours=21)})
    assert not cloud.is_due("daily", NOW, {"daily": NOW - timedelta(hours=20)})
    assert not cloud.is_due("weekly", NOW, {"weekly": NOW - timedelta(days=6)})
    assert cloud.is_due("weekly", NOW, {"weekly": NOW - timedelta(hours=166)})


def test_plan_puts_due_jobs_in_their_lanes():
    fresh = cloud.plan(NOW, {n: NOW for n in jobs.JOBS})
    assert set(fresh) == set(cloud.LANES) | {"analyze"}
    assert {n for names in fresh.values() for n in names} == set(cloud.EVERY_RUN)
    first = cloud.plan(NOW, {})
    assert {n for names in first.values() for n in names} == set(jobs.JOBS) - cloud.SKIP


def test_run_gives_every_job_a_deadline_and_defers_what_does_not_fit(monkeypatch):
    calls = []

    def fake_run_job(name, trigger):
        calls.append((name, trigger, getattr(jobs._deadline, "t", None)))
        time.sleep(0.02)
        return {"status": "ok", "seconds": 0.02, "rows": 1}

    monkeypatch.setattr(cloud, "run_job", fake_run_job)
    monkeypatch.setattr(cloud, "plan", lambda: {"a": ["j1", "j2"], "b": ["j3"], "analyze": ["j4"]})
    res = cloud.run(budget_min=0.5, analyze_min=0.1)
    assert {n: r["status"] for n, r in res["jobs"].items()} == {"j1": "ok", "j2": "ok", "j3": "ok", "j4": "ok"}
    assert {t for _, t, _ in calls} == {"cloud"} and all(d is not None for *_, d in calls)
    assert "rows" not in res["jobs"]["j1"]  # the summary keeps status and timing only
    # Less than ten seconds left for a lane: its jobs wait for the next run; analysis still runs.
    calls.clear()
    res = cloud.run(budget_min=0.1, analyze_min=0.1)
    assert {n: r["status"] for n, r in res["jobs"].items()} == {"j1": "deferred", "j2": "deferred", "j3": "deferred", "j4": "ok"}
    assert [c[0] for c in calls] == ["j4"]


def test_deadline_stops_long_loops():
    stats: dict = {}
    jobs.set_deadline(time.monotonic() - 1)
    try:
        assert jobs._out_of_time(stats) and stats["stopped_at_deadline"] is True
    finally:
        jobs.set_deadline(None)
    assert not jobs._out_of_time({})


def test_rotating_cursor_continues_where_the_last_run_stopped(database):
    database.x("DELETE FROM kv WHERE key = 'cursor:test_rotation'")
    items = ["a", "b", "c", "d"]
    seen = []
    for x in jobs._rotating("test_rotation", items):
        if len(seen) == 2:
            break  # out of time before the third item: it comes first next time
        seen.append(x)
    assert seen == ["a", "b"]
    assert list(jobs._rotating("test_rotation", items)) == ["c", "d", "a", "b"]
    assert next(jobs._rotating("test_rotation", items)) == "c"  # a full cycle ends where it began
    assert list(jobs._rotating("test_rotation", [])) == []


def test_a_job_past_its_deadline_stops_before_any_request(clean, monkeypatch):
    def no_network(*a, **k):
        raise AssertionError("no request after the deadline")

    monkeypatch.setattr(jobs, "_apple_chart", no_network)
    jobs.set_deadline(time.monotonic() - 1)
    try:
        res = jobs.run_job("apple_charts_daily", "cloud")
    finally:
        jobs.set_deadline(None)
    assert res["status"] == "ok" and res["stopped_at_deadline"] is True


def test_jobs_cut_off_by_the_last_run_are_marked_failed(clean):
    from scout import db
    rid = db.val("INSERT INTO job_runs(job, trigger, status) VALUES ('apple_pages', 'cloud', 'running') RETURNING id")
    done = db.val("INSERT INTO job_runs(job, trigger, status, finished_at) VALUES ('radar', 'cloud', 'ok', now()) RETURNING id")
    assert cloud.reset_interrupted() == 1
    row = db.q1("SELECT status, finished_at, error FROM job_runs WHERE id=%s", (rid,))
    assert row["status"] == "failed" and row["finished_at"] and "stopped while running" in row["error"]
    assert db.val("SELECT status FROM job_runs WHERE id=%s", (done,)) == "ok"


def test_the_database_is_created_on_the_server_named_in_the_url(monkeypatch):
    """Cloud runs reach Postgres over TCP (localhost:5432); there is no local socket to fall back to."""
    import psycopg
    from scout import db
    seen = []

    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params=None):
            seen.append(sql)
            return type("R", (), {"fetchone": lambda self: (1,)})()

    def fake_connect(conninfo, **kw):
        seen.append(psycopg.conninfo.conninfo_to_dict(conninfo))
        return Conn()

    monkeypatch.setattr(psycopg, "connect", fake_connect)
    db.ensure_database("postgresql://postgres:secret@localhost:5432/aquascout")
    target = seen[0]
    assert target["dbname"] == "postgres" and target["host"] == "localhost" and target["port"] == "5432"
    assert target["user"] == "postgres" and target["password"] == "secret"


def test_queue_jobs_run_again_while_their_lane_has_time(monkeypatch):
    calls = []

    def fake_run_job(name, trigger):
        calls.append(name)
        time.sleep(0.01)
        return {"status": "failed" if name == "play_refresh" else "ok", "seconds": 0.01, "rows": 1}

    monkeypatch.setattr(cloud, "run_job", fake_run_job)
    monkeypatch.setattr(cloud, "MIN_LEFT_S", 0.05)
    monkeypatch.setattr(cloud, "REPEAT_GAP_S", 0.1)
    monkeypatch.setattr(cloud, "plan", lambda: {"apple_api": ["apple_enrich", "apple_dev_watch"],
                                                "apple_rss": ["apple_charts_daily"], "play": ["play_refresh"],
                                                "analyze": []})
    res = cloud.run(budget_min=0.75 / 60, analyze_min=0)  # 0.75 s of lane time
    assert calls.count("apple_enrich") >= 3, calls  # new apps found meanwhile get their lookups in the same run
    assert calls.count("apple_dev_watch") == 1 and calls.count("apple_charts_daily") == 1  # not queue jobs
    assert calls.count("play_refresh") == 1  # a failed queue job is not retried within the run
    enrich = res["jobs"]["apple_enrich"]
    assert enrich["runs"] == calls.count("apple_enrich") and enrich["status"] == "ok" and "rows" not in enrich
