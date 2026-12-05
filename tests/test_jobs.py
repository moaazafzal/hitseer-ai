"""Scheduler wiring and the offline analysis jobs (no network)."""
from __future__ import annotations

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
