"""Scheduler wiring and the offline analysis jobs (no network)."""
from __future__ import annotations

import shutil
from datetime import date, timedelta

from apscheduler.schedulers.background import BackgroundScheduler

from conftest import android_record, ios_record
from scout import db, ingest
from scout.jobs import JOBS, run_job

OFFLINE_JOBS = ("tag_refresh", "publishers", "radar", "opportunities", "alerts", "xray_queue", "ai_tagging")


def test_every_schedule_is_a_valid_trigger():
    sched = BackgroundScheduler()
    for j in JOBS.values():
        trig = dict(j.schedule)
        sched.add_job(lambda: None, trig.pop("trigger"), id=j.name, **trig)
    assert len(sched.get_jobs()) == len(JOBS) >= 26
    assert {j.group for j in JOBS.values()} <= {"collect", "analyze", "system"}


def test_offline_jobs_run_and_are_recorded(clean):
    for days_ago in (0, 1):
        ingest.upsert_app(ios_record(store_id=f"67000000{days_ago}9", bundle_id=f"com.example.g{days_ago}",
                                     released_at=date.today() - timedelta(days=days_ago)))
    ingest.upsert_app(android_record())
    for name in OFFLINE_JOBS:
        res = run_job(name, "test")
        assert res["status"] in ("ok", "skipped"), (name, res)
    runs = {r["job"]: r["status"] for r in db.q("SELECT job, status FROM job_runs")}
    assert set(runs) == set(OFFLINE_JOBS)
    assert db.val("SELECT count(*) FROM radar_days") >= 1


def test_job_lock_prevents_overlap(clean):
    import zlib

    with db.conn() as c:
        c.execute("SELECT pg_advisory_lock(%s)", (zlib.crc32(b"radar"),))
        try:
            assert run_job("radar", "test") == {"status": "skipped", "reason": "already running"}
        finally:
            c.execute("SELECT pg_advisory_unlock(%s)", (zlib.crc32(b"radar"),))


def test_apple_enrich_prefers_the_us_storefront(clean, monkeypatch):
    from scout import jobs

    seen_kr, _ = ingest.upsert_app(ios_record(full=False, source="itunes_rss", title="볼트", extra={"storefront": "kr"}))
    kr_only, _ = ingest.upsert_app(ios_record(full=False, source="itunes_rss", store_id="6700000005", bundle_id="com.x.kr",
                                              title="한국 게임", extra={"storefront": "kr"}))
    calls = []

    def fake_lookup(ids, country="us"):
        calls.append(country)
        out = []
        for i in ids:
            if i == "6700000001":
                out.append(ios_record(market=country, title="Bolt Sort Factory" if country == "us" else "볼트"))
            if i == "6700000005" and country == "kr":
                out.append(ios_record(store_id="6700000005", bundle_id="com.x.kr", market="kr", title="한국 게임"))
        return out

    monkeypatch.setattr(jobs.apple, "lookup", fake_lookup)
    stats = jobs.apple_enrich()
    assert stats["moved_to_us"] == 1 and calls == ["us", "kr"]  # one US batch, then the local storefront
    assert db.q1("SELECT title, extra->>'storefront' AS sf, extra->>'market' AS m FROM apps WHERE id=%s", (seen_kr,)) == {
        "title": "Bolt Sort Factory", "sf": "us", "m": "us"}
    assert db.q1("SELECT extra->>'market' AS m, (extra->>'us_checked')::bool AS checked FROM apps WHERE id=%s", (kr_only,)) == {
        "m": "kr", "checked": True}
    assert db.val("SELECT count(*) FROM app_events WHERE kind IN ('title_change', 'price_change')") == 0
    calls.clear()
    db.x("UPDATE apps SET detail_fetched_at = now() - interval '11 days'")
    jobs.apple_enrich()
    assert sorted(calls) == ["kr", "us"] and db.val("SELECT count(*) FROM app_events WHERE kind IN ('title_change', 'price_change')") == 0


def test_collection_jobs_refresh_studio_counts(clean, monkeypatch):
    # Studio game counts used to wait for the nightly maintenance job, so new studios showed "Games 0" all day.
    from scout import jobs
    ingest.upsert_app(ios_record())
    ingest.upsert_app(ios_record(store_id="6700000002", bundle_id="com.example.two", title="Hexa Stack"))
    db.x("UPDATE developers SET game_count = 0, app_count = 0")
    monkeypatch.setattr(jobs.apple, "lookup", lambda ids, country="us": [])
    jobs.apple_enrich()
    assert db.q1("SELECT game_count, app_count FROM developers WHERE name='Example Studio' AND platform='ios'") == {
        "game_count": 2, "app_count": 2}


def test_interval_jobs_resume_their_cadence_after_a_restart():
    # A restart used to start every interval timer from zero: the hourly Play discovery waited a full hour again.
    from datetime import datetime, timezone

    from scout import worker
    now = datetime(2026, 12, 5, 18, 0, tzinfo=timezone.utc)
    last = {"play_discovery": now - timedelta(minutes=40), "apple_enrich": now - timedelta(minutes=50),
            "ads_import": now - timedelta(hours=1), "radar": now - timedelta(hours=1)}
    out = worker.resume_times(now, last)
    assert out["play_discovery"] == now + timedelta(minutes=20)       # one interval after the last run
    assert out["ads_import"] == now + timedelta(hours=5)
    assert now < out["apple_enrich"] <= now + timedelta(minutes=1)    # overdue: shortly after start-up
    assert "radar" not in out and "alerts" not in out                 # cron job; never ran
    assert "apple_enrich" not in worker.resume_times(now, last, {"apple_enrich"})  # catch-up list wins
    assert worker.overdue_jobs(now, {name: now for name in JOBS}) == []


def test_apple_pages_rereads_pages_from_an_older_parser(clean, monkeypatch):
    # Pages read before the preview-video parser existed are fetched again once, then wait the normal 7 days.
    from scout import jobs
    app_id, _ = ingest.upsert_app(ios_record())
    db.x("UPDATE apps SET page_fetched_at = now(), priority = 1 WHERE id=%s", (app_id,))
    calls = []

    def fake_page(store_id, country="us"):
        calls.append(store_id)
        return {"info": {}, "similar": [], "more_by_developer": [], "videos": []}

    monkeypatch.setattr(jobs.apple, "page", fake_page)
    jobs.apple_pages()
    assert len(calls) == 1
    assert db.val("SELECT (extra->>'page_v')::int FROM apps WHERE id=%s", (app_id,)) == jobs.apple.PAGE_PARSER_VERSION
    jobs.apple_pages()
    assert len(calls) == 1


def test_xray_auto_queues_big_android_games_once(clean, monkeypatch):
    from scout import jobs, xray
    a1, _ = ingest.upsert_app(android_record())
    ingest.upsert_app(android_record(store_id="com.example.small", title="Small Game", installs_exact=5000))
    monkeypatch.setattr(xray, "extractor_ready", lambda: True)
    monkeypatch.setattr(jobs.shutil, "which", lambda name: "/opt/homebrew/bin/apkeep")
    plenty = shutil.disk_usage("/")._replace(free=500 * 10**9)  # the disk guard reads the real disk otherwise
    monkeypatch.setattr(jobs.shutil, "disk_usage", lambda path: plenty)
    assert jobs.xray_auto(limit=1) == {"queued": 1}
    first = db.q1("SELECT package, input_source, mode FROM xray_reports")
    assert first["input_source"] == "apkpure" and first["mode"] == "xray"
    assert jobs.xray_auto(limit=5) == {"queued": 1}          # the other game; the first is already queued
    assert db.val("SELECT count(DISTINCT package) FROM xray_reports") == 2
    assert jobs.xray_auto(limit=5) == {"queued": 0}
    assert jobs.xray_auto(limit=0)["skipped"] is True
