"""Cloud runs (Docs/CLOUD.md): which jobs a GitHub Actions run does, lanes, job deadlines and rotating cursors."""
from __future__ import annotations

import inspect
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import android_record

from scout import cloud, ingest, jobs
from scout.http import NotFound

NOW = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)


def test_every_job_has_one_place_in_the_cloud():
    placed = [n for names in cloud.LANES.values() for n in names] + cloud.ANALYZE + sorted(cloud.SKIP)
    assert sorted(set(placed)) == sorted(jobs.JOBS), "a job missing here never runs in the cloud"
    assert len(placed) == len(set(placed)), "a job in two places would run twice at once"
    assert cloud.EVERY_RUN | cloud.ROTATING <= {n for names in cloud.LANES.values() for n in names}
    assert not cloud.EVERY_RUN & cloud.ROTATING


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
             "daily": {"trigger": "cron", "hour": 6}, "weekly": {"trigger": "cron", "day_of_week": "sun", "hour": 4},
             "hourly": {"trigger": "interval", "minutes": 60}}
    monkeypatch.setattr(cloud, "JOBS", {k: SimpleNamespace(schedule=v) for k, v in sched.items()})
    monkeypatch.setattr(cloud, "RUN_EVERY_H", 1.0)
    assert cloud.is_due("apple_enrich", NOW, {"apple_enrich": NOW})  # queue work gets time in every run
    assert not cloud.is_due("backup", NOW, {})  # the workflow saves the database itself
    assert not cloud.is_due("unknown", NOW, {})
    assert cloud.is_due("daily", NOW, {})  # never ran
    # Hourly runs: a daily job is due at the run nearest 24 hours after its last one, from 23.5 hours on.
    assert cloud.is_due("daily", NOW, {"daily": NOW - timedelta(hours=23.5)})
    assert not cloud.is_due("daily", NOW, {"daily": NOW - timedelta(hours=23)})
    assert not cloud.is_due("weekly", NOW, {"weekly": NOW - timedelta(hours=167)})
    assert cloud.is_due("weekly", NOW, {"weekly": NOW - timedelta(hours=167.5)})
    # A run GitHub started late is followed by one sooner than an hour: an hourly job skips it below 45 minutes.
    assert not cloud.is_due("hourly", NOW, {"hourly": NOW - timedelta(minutes=40)})
    assert cloud.is_due("hourly", NOW, {"hourly": NOW - timedelta(minutes=45)})
    # Six-hourly runs (SCOUT_CLOUD_EVERY_H=6): a daily job is due from 21 hours on, not 24.
    monkeypatch.setattr(cloud, "RUN_EVERY_H", 6.0)
    assert cloud.is_due("daily", NOW, {"daily": NOW - timedelta(hours=21)})
    assert not cloud.is_due("daily", NOW, {"daily": NOW - timedelta(hours=20)})
    assert not cloud.is_due("weekly", NOW, {"weekly": NOW - timedelta(days=6)})
    assert cloud.is_due("weekly", NOW, {"weekly": NOW - timedelta(hours=166)})


def test_rotating_jobs_finish_their_cycle_then_wait_for_their_period(monkeypatch):
    monkeypatch.setattr(cloud, "RUN_EVERY_H", 1.0)
    last = {"apple_charts_daily": NOW, "apple_new_apps": NOW}  # both ran in the run before

    def cycle(left: int, started_h_ago: float) -> dict:
        return {"left": left, "started_at": (NOW - timedelta(hours=started_h_ago)).isoformat()}

    assert cloud.is_due("apple_charts_daily", NOW, last, {"apple_charts_daily": cycle(40, 2)})  # open: continue
    assert not cloud.is_due("apple_charts_daily", NOW, last, {"apple_charts_daily": cycle(0, 23)})  # complete
    assert cloud.is_due("apple_charts_daily", NOW, last, {"apple_charts_daily": cycle(0, 23.5)})  # next day's cycle
    assert cloud.is_due("apple_charts_daily", NOW, last, {})  # no cycle yet: start one
    assert not cloud.is_due("apple_new_apps", NOW, last, {"apple_new_apps": cycle(0, 11)})  # twice a day
    assert cloud.is_due("apple_new_apps", NOW, last, {"apple_new_apps": cycle(0, 11.5)})
    assert cloud.is_due("apple_new_apps", NOW, last, {"apple_new_apps": {"left": 0, "started_at": "garbage"}})


def test_plan_puts_due_jobs_in_their_lanes():
    complete = {n: {"left": 0, "started_at": NOW.isoformat()} for n in cloud.ROTATING}
    fresh = cloud.plan(NOW, {n: NOW for n in jobs.JOBS}, complete)
    assert set(fresh) == set(cloud.LANES) | {"analyze"}
    assert {n for names in fresh.values() for n in names} == set(cloud.EVERY_RUN)
    first = cloud.plan(NOW, {}, {})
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
    database.x("DELETE FROM kv WHERE key IN ('cursor:test_rotation', 'cycle:test_rotation')")
    items = ["a", "b", "c", "d"]
    seen = []
    for x in jobs._rotating("test_rotation", items):
        if len(seen) == 2:
            break  # out of time before the third item: it comes first next time
        seen.append(x)
    assert seen == ["a", "b"]
    cycle = jobs.rotation_cycle("test_rotation")
    assert cycle["left"] == 2 and cycle["started_at"] and "done_at" not in cycle  # still open
    assert list(jobs._rotating("test_rotation", items)) == ["c", "d"]  # the open cycle ends; no item twice
    done = jobs.rotation_cycle("test_rotation")
    assert done["left"] == 0 and done["done_at"] and done["started_at"] == cycle["started_at"]
    assert list(jobs._rotating("test_rotation", items)) == ["a", "b", "c", "d"]  # a new cycle: one full pass
    started = datetime.fromisoformat(jobs.rotation_cycle("test_rotation")["started_at"])
    assert started > datetime.fromisoformat(cycle["started_at"])
    assert next(jobs._rotating("test_rotation", items)) == "a"
    assert list(jobs._rotating("test_rotation", items[:1])) == ["a"]  # the list shrank: never more than it holds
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


def test_long_collection_jobs_check_their_deadline():
    """A job that does not holds up the whole run for five minutes, and the jobs behind it in its lane never start: on
    2026-12-07 apple_dev_watch did that for twelve hours."""
    short = {"apple_charts_hourly", "play_seed_lists", "steam_daily", "steam_catalog"}  # a fixed, small number of requests
    for name in (n for names in cloud.LANES.values() for n in names if n not in short):
        assert "_out_of_time(stats)" in inspect.getsource(jobs.JOBS[name].func), name


@pytest.mark.parametrize("job, platform", [("apple_dev_watch", "ios"), ("play_dev_watch", "android")])
def test_the_studio_pages_of_a_day_take_several_runs(clean, monkeypatch, job, platform):
    clean.x("DELETE FROM kv WHERE key=%s", (f"cycle:{job}",))
    for i in range(1, 6):  # the fifth is watched, so it comes first, but only once a day
        clean.x("""INSERT INTO developers(platform, store_dev_id, name, is_game_dev, game_count, watched)
                   VALUES (%s, %s, %s, true, 2, %s)""", (platform, str(i), f"Studio {i}", i == 5))
    asked: list[str] = []

    def page(dev_id, *a):
        asked.append(dev_id)
        if len(asked) % 2 == 0:
            jobs.set_deadline(time.monotonic() - 1)  # time is up after two studios
        return (None, []) if platform == "ios" else []

    monkeypatch.setattr(jobs.apple if platform == "ios" else jobs.play, "developer_apps" if platform == "ios" else "developer", page)
    now, left = datetime.now(timezone.utc), []
    for _ in range(3):
        assert cloud.is_due(job, now, {job: now}, {job: jobs.rotation_cycle(job)})
        jobs.set_deadline(time.monotonic() + 60)
        try:
            assert jobs.run_job(job, "cloud")["status"] == "ok"
        finally:
            jobs.set_deadline(None)
        left.append(jobs.rotation_cycle(job)["left"])
    assert left == [3, 1, 0]
    assert asked[0] == "5" and sorted(asked) == ["1", "2", "3", "4", "5"]  # nobody twice
    assert not cloud.is_due(job, now, {}, {job: jobs.rotation_cycle(job)})  # the day's list is done


def test_a_play_studio_without_a_page_waits_for_its_next_turn(clean, monkeypatch):
    clean.x("DELETE FROM kv WHERE key='cycle:play_dev_watch'")
    clean.x("""INSERT INTO developers(platform, store_dev_id, name, is_game_dev, game_count)
               VALUES ('android', 'Gone+Games', 'Gone Games', true, 2)""")

    def gone(*a):
        raise NotFound("404", 404)

    monkeypatch.setattr(jobs.play, "developer", gone)
    res = jobs.run_job("play_dev_watch", "cloud")
    assert res["status"] == "ok" and res["no_page"] == 1
    assert clean.val("SELECT portfolio_checked_at FROM developers WHERE store_dev_id='Gone+Games'")


def test_cross_store_leaves_the_rest_for_the_next_run(clean, monkeypatch):
    ingest.upsert_app(android_record(), "discovery")

    def no_network(*a, **k):
        raise AssertionError("no request after the deadline")

    monkeypatch.setattr(jobs.apple, "lookup_bundle", no_network)
    jobs.set_deadline(time.monotonic() - 1)
    try:
        res = jobs.run_job("cross_store", "cloud")
    finally:
        jobs.set_deadline(None)
    assert res["status"] == "ok" and res["stopped_at_deadline"] is True
    monkeypatch.setattr(jobs.apple, "lookup_bundle", lambda chunk: asked.extend(chunk) or [])
    asked: list[str] = []
    assert jobs.run_job("cross_store", "cloud")["status"] == "ok" and asked == ["com.example.boltsort"]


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


# ------------------------------------------------------------------------------------------ the workflows
def workflow(name: str) -> dict:
    yaml = pytest.importorskip("yaml")
    return yaml.safe_load((Path(__file__).parents[1] / ".github/workflows" / name).read_text())


@pytest.mark.parametrize("event, timer, saved, failed, go", [
    ("schedule", "", "75", "800", "true"),
    ("schedule", "", "51", "", "true"),  # no run ever failed
    ("schedule", "", "12", "800", "false"),  # the timer was first, or another start of this hour
    ("schedule", "", "75", "20", "false"),  # a broken run is not repeated three times an hour
    ("schedule", "", "", "", "true"),  # GitHub's API does not answer: better one update too many
    ("workflow_dispatch", "true", "51", "", "true"),  # the timer of the last update
    ("workflow_dispatch", "true", "3", "", "false"),  # somebody started an update by hand meanwhile
    ("workflow_dispatch", "false", "1", "1", "true"),
])
def test_only_one_start_an_hour_updates(tmp_path, event, timer, saved, failed, go):
    flow = workflow("cloud.yml")
    assert flow["jobs"]["run"]["needs"] == "due" and flow["jobs"]["run"]["if"] == "needs.due.outputs.go == 'true'"
    gh = tmp_path / "gh"  # answers like `gh api ... --jq`: minutes, or nothing and an error
    gh.write_text(f'#!/bin/bash\ncase "$2" in */releases/tags/db) m="{saved}";; *status=failure*) m="{failed}";; esac\n[ -n "$m" ] && echo "$m"\n')
    gh.chmod(0o755)
    out = tmp_path / "output"
    subprocess.run(["bash", "-e", "-c", flow["jobs"]["due"]["steps"][0]["run"]], check=True, capture_output=True, env={
        "PATH": f"{tmp_path}:/usr/bin:/bin", "GITHUB_EVENT_NAME": event, "TIMER": timer, "GITHUB_REPOSITORY": "o/r",
        "GITHUB_OUTPUT": str(out)})
    assert out.read_text() == f"go={go}\n"


def test_every_update_starts_the_timer_of_the_next_one():
    update, timer = workflow("cloud.yml"), workflow("next.yml")
    last = update["jobs"]["next"]
    assert last["needs"] == ["due", "run"] and last["if"].startswith("always() && needs.due.outputs.go == 'true'")  # failed ones too
    assert "gh workflow run next.yml" in last["steps"][0]["run"] and last["permissions"] == {"contents": "read", "actions": "write"}
    wait = timer["jobs"]["start"]
    assert wait["environment"]["name"] == "hourly"  # its wait timer is the hour; nothing waits on a machine
    assert "gh workflow run cloud.yml" in wait["steps"][0]["run"] and "-f timer=true" in wait["steps"][0]["run"]
    assert update[True]["workflow_dispatch"]["inputs"]["timer"]["default"] is False  # YAML reads the key "on" as true
    assert timer["concurrency"] == {"group": "next", "cancel-in-progress": True} != update["concurrency"]


@pytest.mark.parametrize("read, started, go", [
    ("168", "168", True), ("167", "24", True),  # the second after a failed read
    ("9999", "9999", True),  # never read
    ("100", "100", False), ("200", "3", False),  # it failed today, or it is still running
    ("", "200", False), ("200", "", False),  # GitHub's API does not answer: the next hour will do
])
def test_googles_ads_are_read_once_a_week(tmp_path, read, started, go):
    update, weekly = workflow("cloud.yml"), workflow("google-ads.yml")
    step = update["jobs"]["next"]["steps"][1]
    gh = tmp_path / "gh"
    gh.write_text(f'''#!/bin/bash
case "$1 $2" in "workflow run") echo "started $3"; exit;; */releases/tags/db) h="{read}";; */google-ads.yml/runs*) h="{started}";; esac
[ -n "$h" ] && echo "$h"
''')
    gh.chmod(0o755)
    out = subprocess.run(["bash", "-e", "-c", step["run"]], check=True, capture_output=True, text=True, env={
        "PATH": f"{tmp_path}:/usr/bin:/bin", "GITHUB_REPOSITORY": "o/r"}).stdout
    assert ("started google-ads.yml" in out) is go
    # What the weekly workflow saves is what the update fetches. Nothing is saved of a test with some of the files.
    steps = {s.get("name"): s for s in weekly["jobs"]["read"]["steps"]}
    assert "db.sh save-google" in steps["Save the result"]["run"] and steps["Save the result"]["if"] == "${{ !inputs.files }}"
    fetch = next(s for s in update["jobs"]["run"]["steps"] if "fetch-google" in s.get("run", ""))
    assert fetch["continue-on-error"] is True and "SCOUT_GOOGLE_ADS_FILE=" in fetch["run"]
