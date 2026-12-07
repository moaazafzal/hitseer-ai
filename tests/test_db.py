"""Database behaviour: ingest + change detection, effective tags, publisher detection, search filters, alerts."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from conftest import android_record, ios_record
from scout import db, ingest, jobs, queries
from scout.analysis import alerts, publishers
from scout.analysis.tags import TAGS_EXPR


def events(app_id: int) -> list[str]:
    return [r["kind"] for r in db.q("SELECT kind FROM app_events WHERE app_id=%s ORDER BY id", (app_id,))]


def test_worker_and_server_can_migrate_at_the_same_time(database, tmp_path, monkeypatch):
    """Worker and server both run migrations at start; the slower one used to crash on the duplicate version."""
    import threading

    mig = tmp_path / "migrations"
    mig.mkdir()
    for f in sorted(db.MIGRATIONS.glob("*.sql")):
        (mig / f.name).write_text(f.read_text())
    # Not idempotent on purpose: a second application would fail on the existing table.
    (mig / "999_race_probe.sql").write_text("CREATE TABLE race_probe (x int); SELECT pg_sleep(0.4);")
    monkeypatch.setattr(db, "MIGRATIONS", mig)
    results: list = []

    def run():
        try:
            results.append(db.migrate())
        except Exception as e:  # noqa: BLE001 - the test reports any failure
            results.append(e)

    try:
        threads = [threading.Thread(target=run) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not [r for r in results if isinstance(r, Exception)], results
        assert sorted(results) == [[], ["999_race_probe"]]
    finally:
        db.x("DROP TABLE IF EXISTS race_probe")
        db.x("DELETE FROM schema_migrations WHERE version='999_race_probe'")


# ------------------------------------------------------------------------------------------ ingest
def test_new_full_app(clean):
    app_id, ev = ingest.upsert_app(ios_record(), "new_feed")
    assert ev == ["first_seen", "new_release"]
    a = db.q1("SELECT * FROM apps WHERE id=%s", (app_id,))
    assert a["title"] == "Bolt Sort Factory" and a["detail_fetched_at"] is not None
    assert a["tracked_reasons"] == ["new_feed"] and a["priority"] == ingest.REASON_PRIORITY["new_feed"]
    assert {"screw_bolt", "sorting"} <= set(a["tags"])
    assert "free" in a["offer_tags"]
    dev = db.q1("SELECT * FROM developers WHERE id=%s", (a["developer_id"],))
    assert dev["store_dev_id"] == "1500000001" and dev["is_game_dev"] is True
    assert db.val("SELECT count(*) FROM app_versions WHERE app_id=%s", (app_id,)) == 1
    assert db.val("SELECT count(*) FROM app_snapshots WHERE app_id=%s AND day=current_date", (app_id,)) == 1


def test_old_release_is_not_a_new_release(clean):
    _, ev = ingest.upsert_app(ios_record(released_at=date.today() - timedelta(days=400)))
    assert "first_seen" in ev and "new_release" not in ev


def test_store_reported_update_on_first_full_record(clean):
    # Released long ago, current version published by the store 3 days ago: a real update (store date + version)
    upd = datetime.now(timezone.utc) - timedelta(days=3)
    app_id, ev = ingest.upsert_app(ios_record(released_at=date.today() - timedelta(days=400), store_updated_at=upd, version="2.4.0"))
    assert "version_update" in ev
    e = db.q1("SELECT occurred_at, old, new FROM app_events WHERE app_id=%s AND kind='version_update'", (app_id,))
    assert e["old"] is None and e["new"]["version"] == "2.4.0" and e["new"]["first_seen"] is True
    assert abs((e["occurred_at"] - upd).total_seconds()) < 1
    # First seen as a partial RSS row, then the full Lookup: same rule, once
    ingest.upsert_app(ios_record(store_id="6700000077", bundle_id="com.example.p", full=False, version=None, source="itunes_rss"))
    _, ev2 = ingest.upsert_app(ios_record(store_id="6700000077", bundle_id="com.example.p", released_at=date.today() - timedelta(days=90),
                                          store_updated_at=upd, version="1.1"))
    assert ev2.count("version_update") == 1


def test_no_store_reported_update_for_first_release_or_old_update(clean):
    old_upd = datetime.now(timezone.utc) - timedelta(days=45)
    _, ev = ingest.upsert_app(ios_record(released_at=date.today() - timedelta(days=400), store_updated_at=old_upd))
    assert "version_update" not in ev                       # older than 30 days
    _, ev = ingest.upsert_app(ios_record(store_id="6700000078", bundle_id="com.example.q", released_at=date.today(),
                                         store_updated_at=datetime.now(timezone.utc)))
    assert "version_update" not in ev                       # the first release itself


def test_partial_rows_fill_gaps_but_never_overwrite(clean):
    app_id, _ = ingest.upsert_app(ios_record(full=False, title="RSS Title", description=None, version=None, source="itunes_rss"))
    assert db.val("SELECT detail_fetched_at FROM apps WHERE id=%s", (app_id,)) is None
    assert db.val("SELECT count(*) FROM app_snapshots WHERE app_id=%s", (app_id,)) == 0  # partial: no snapshot
    ingest.upsert_app(ios_record(title="Store Title"))  # full listing overwrites
    _, ev = ingest.upsert_app(ios_record(full=False, title="Other RSS Title", source="itunes_rss"))
    assert ev == []
    assert db.val("SELECT title FROM apps WHERE id=%s", (app_id,)) == "Store Title"


def test_change_detection(clean):
    app_id, _ = ingest.upsert_app(ios_record())
    _, ev = ingest.upsert_app(ios_record(
        version="1.1.0", release_notes="New levels", title="Bolt Sort Factory: Nuts",
        price=0.99, is_free=False,
        developer={"store_dev_id": "1600000002", "name": "Big Publisher Ltd"},
        store_updated_at=datetime(2026, 12, 4, 9, tzinfo=timezone.utc)))
    assert set(ev) == {"version_update", "title_change", "developer_change", "price_change"}
    transfer = db.q1("SELECT old, new FROM app_events WHERE app_id=%s AND kind='developer_change'", (app_id,))
    assert transfer["old"]["name"] == "Example Studio" and transfer["new"]["name"] == "Big Publisher Ltd"
    assert [r["version"] for r in db.q("SELECT version FROM app_versions WHERE app_id=%s ORDER BY released_at", (app_id,))] == ["1.0.0", "1.1.0"]
    # same listing again: nothing new
    _, ev = ingest.upsert_app(ios_record(version="1.1.0", title="Bolt Sort Factory: Nuts", price=0.99, is_free=False,
                                         developer={"store_dev_id": "1600000002", "name": "Big Publisher Ltd"},
                                         store_updated_at=datetime(2026, 12, 4, 9, tzinfo=timezone.utc)))
    assert ev == []


def test_other_storefront_is_not_a_change(clean):
    """Regression: the same app looked up in KR and then US must not look like a rename or a price change."""
    app_id, _ = ingest.upsert_app(ios_record(market="kr", title="볼트 정렬", price=800.0, currency="KRW", is_free=False))
    _, ev = ingest.upsert_app(ios_record(market="us", title="Bolt Sort Factory", price=0.99, currency="USD", is_free=False,
                                         version="1.0.1"))
    assert ev == ["version_update"]  # versions are global; titles and prices are per storefront
    assert db.val("SELECT extra->>'market' FROM apps WHERE id=%s", (app_id,)) == "us"
    _, ev = ingest.upsert_app(ios_record(market="us", title="Bolt Sort Factory!", price=1.99, currency="USD",
                                         is_free=False, version="1.0.1"))
    assert set(ev) == {"title_change", "price_change"}  # same market: real changes


def test_storefront_is_sticky(clean):
    app_id, _ = ingest.upsert_app(ios_record(full=False, source="itunes_rss", extra={"storefront": "kr"}))
    ingest.upsert_app(ios_record(full=False, source="itunes_rss", extra={"storefront": "es"}))
    assert db.val("SELECT extra->>'storefront' FROM apps WHERE id=%s", (app_id,)) == "kr"


def test_update_without_version_number(clean):
    """Play hides versions ("Varies with device"); a newer update timestamp still counts as an update."""
    app_id, _ = ingest.upsert_app(android_record(version=None, store_updated_at=datetime(2026, 12, 1, tzinfo=timezone.utc)))
    _, ev = ingest.upsert_app(android_record(version=None, store_updated_at=datetime(2026, 12, 3, tzinfo=timezone.utc)))
    assert ev == ["version_update"]
    _, ev = ingest.upsert_app(android_record(version=None, store_updated_at=datetime(2026, 12, 3, 0, 10, tzinfo=timezone.utc)))
    assert ev == []  # within 30 minutes: same update


def test_android_store_changes(clean):
    app_id, _ = ingest.upsert_app(android_record())
    _, ev = ingest.upsert_app(android_record(icon_url="icon-b", screenshots=["c", "d", "e"], installs_min=100_000,
                                             installs_exact=131_000, installs_label="100,000+", has_ads=False))
    assert set(ev) == {"icon_change", "screenshots_change", "installs_milestone", "monetization_change"}
    snaps = db.q("SELECT installs_exact FROM app_snapshots WHERE app_id=%s", (app_id,))
    assert snaps == [{"installs_exact": 131_000}]  # one snapshot per day, latest value wins


def test_counterparts_link_both_ways(clean):
    ios_id, _ = ingest.upsert_app(ios_record())
    and_id, _ = ingest.upsert_app(android_record())
    assert db.val("SELECT counterpart_id FROM apps WHERE id=%s", (ios_id,)) == and_id
    assert db.val("SELECT counterpart_id FROM apps WHERE id=%s", (and_id,)) == ios_id


def test_ios_page_shows_the_android_xray_of_the_same_game(clean):
    ios_id, _ = ingest.upsert_app(ios_record())
    and_id, _ = ingest.upsert_app(android_record())
    db.x("""INSERT INTO xray_reports(app_id, package, input_source, status, engine, engine_version, sdk_count)
            VALUES (%s, 'com.example.boltsort', 'apkpure', 'done', 'Unity', '6000.0.1f1', 12)""", (and_id,))
    ios = queries.get_app(ios_id)
    assert ios["xray"]["engine"] == "Unity" and ios["xray"]["from_counterpart"] is True
    assert "from_counterpart" not in queries.get_app(and_id)["xray"]


def test_removed_and_relisted(clean):
    app_id, _ = ingest.upsert_app(ios_record())
    ingest.mark_removed(app_id, "itunes_lookup")
    ingest.mark_removed(app_id, "itunes_lookup")  # idempotent
    assert db.val("SELECT status FROM apps WHERE id=%s", (app_id,)) == "removed"
    _, ev = ingest.upsert_app(ios_record())
    assert "relisted" in ev and db.val("SELECT status FROM apps WHERE id=%s", (app_id,)) == "active"
    assert events(app_id).count("removed") == 1


def test_chart_runs_set_best_rank(clean):
    a, _ = ingest.upsert_app(ios_record())
    b, _ = ingest.upsert_app(ios_record(store_id="6700000002", bundle_id="com.example.two", title="Two"))
    ingest.record_chart("ios", "us", "top_free", "6014", [b, a], "itunes_rss")
    ingest.record_chart("ios", "us", "top_free", "6014", [a, b], "itunes_rss")
    ingest.record_chart("ios", "us", "new_free", "6014", [b], "itunes_rss")  # not a ranking chart
    assert db.val("SELECT best_rank FROM apps WHERE id=%s", (a,)) == 1
    assert db.val("SELECT best_rank FROM apps WHERE id=%s", (b,)) == 1
    top = queries.top_chart("ios", "us", "top_free", "6014")
    assert [r["id"] for r in top["items"]] == [a, b]


def test_reviews_deduplicate(clean):
    app_id, _ = ingest.upsert_app(ios_record())
    rows = [{"source_review_id": "1", "rating": 5, "body": "x"}, {"source_review_id": "2", "rating": 1},
            {"source_review_id": None, "rating": 3}]
    assert ingest.save_reviews(app_id, rows) == 2
    assert ingest.save_reviews(app_id, rows) == 0


def test_apply_page_histogram_and_iap(clean):
    app_id, _ = ingest.upsert_app(ios_record())
    ingest.apply_page(app_id, {"iap_items": [{"name": "Coins", "price": "$1.99"}, {"name": "VIP Pass", "price": "$9.99"}],
                               "has_iap": True, "histogram": [1, 2, 3, 4, 5], "info": {}, "similar": []})
    a = db.q1("SELECT iap_range, histogram, has_iap, offer_tags FROM apps WHERE id=%s", (app_id,))
    assert a["iap_range"] == "1.99 - 9.99" and a["histogram"] == [1, 2, 3, 4, 5] and a["has_iap"] is True
    assert {"iap", "subscription"} <= set(a["offer_tags"])  # "VIP pass" reads as a subscription


def test_apply_page_preview_videos(clean):
    app_id, _ = ingest.upsert_app(ios_record())
    vid = {"url": "https://apptrailers.itunes.apple.com/x/P1_default.m3u8", "poster": None, "device": "phone"}
    ingest.apply_page(app_id, {"info": {}, "similar": [], "videos": [vid]})
    assert db.q1("SELECT video_url, extra->'videos' AS v FROM apps WHERE id=%s", (app_id,)) == {"video_url": vid["url"], "v": [vid]}
    ingest.apply_page(app_id, {"info": {}, "similar": []})               # no media shelf: unknown, keep
    assert db.val("SELECT video_url FROM apps WHERE id=%s", (app_id,)) == vid["url"]
    ingest.upsert_app(ios_record(version="1.0.3"))                         # Lookup has no videos: keeps it
    assert db.val("SELECT video_url FROM apps WHERE id=%s", (app_id,)) == vid["url"]
    ingest.apply_page(app_id, {"info": {}, "similar": [], "videos": []})   # shelf without video: removed
    assert db.q1("SELECT video_url, extra->'videos' AS v FROM apps WHERE id=%s", (app_id,)) == {"video_url": None, "v": []}


# ---------------------------------------------------------------------------------- effective tags
def test_manual_tag_removal_survives_refresh(clean):
    app_id, _ = ingest.upsert_app(ios_record())
    assert "sorting" in db.val("SELECT tags FROM apps WHERE id=%s", (app_id,))
    with db.tx() as c:  # what POST /api/apps/{id}/tags {"remove": ["sorting"], "add": ["merge"]} does
        c.execute("DELETE FROM app_tag_sources WHERE app_id=%s AND tag='sorting'", (app_id,))
        c.execute("INSERT INTO app_tag_sources(app_id, tag, source, confidence) VALUES (%s,'sorting','manual_remove',0)", (app_id,))
        c.execute("INSERT INTO app_tag_sources(app_id, tag, source) VALUES (%s,'merge','manual')", (app_id,))
        c.execute(f"UPDATE apps SET tags = {TAGS_EXPR} WHERE id=%s", (app_id, app_id))
    ingest.upsert_app(ios_record(version="1.0.1"))  # a refresh re-runs the rules
    tags = db.val("SELECT tags FROM apps WHERE id=%s", (app_id,))
    assert "sorting" not in tags and "merge" in tags and "screw_bolt" in tags
    # the rule still fires, it is only hidden
    assert db.val("SELECT count(*) FROM app_tag_sources WHERE app_id=%s AND tag='sorting' AND source='rule'", (app_id,)) == 1


# ---------------------------------------------------------------------------------------- publishers
def _dev(name: str, **cols) -> int:
    return db.val("""INSERT INTO developers(platform, store_dev_id, name, website, email, privacy_url)
                     VALUES ('ios', %s, %s, %s, %s, %s) RETURNING id""",
                  (name.lower().replace(" ", "-"), name, cols.get("website"), cols.get("email"), cols.get("privacy_url")))


def _pub(slug: str) -> int:
    return db.val("SELECT id FROM publishers WHERE slug=%s", (slug,))


def test_publisher_noisy_or_threshold(clean):
    dev = _dev("Tiny Studio")
    voodoo = _pub("voodoo")
    with db.conn() as c:
        publishers._evidence(c, voodoo, dev, None, "ad_account", {"admob_publisher": "pub-1"})
    publishers.resolve()
    d = db.q1("SELECT publisher_id, publisher_score FROM developers WHERE id=%s", (dev,))
    assert d["publisher_id"] is None and d["publisher_score"] == pytest.approx(0.5)  # one weak signal: not labelled
    with db.conn() as c:
        publishers._evidence(c, voodoo, dev, None, "transfer", {"from_dev": 1, "to_dev": dev})
    assert publishers.resolve() == 1
    d = db.q1("SELECT publisher_id, publisher_score FROM developers WHERE id=%s", (dev,))
    assert d["publisher_id"] == voodoo and d["publisher_score"] == pytest.approx(0.8)  # 1 - 0.5 * 0.4


def test_publisher_store_evidence_and_generic_hosts(clean):
    by_name = _dev("VOODOO")
    by_privacy = _dev("Studio A", privacy_url="https://www.voodoo.io/privacy")
    generic = _dev("Studio B", privacy_url="https://sites.google.com/view/studio-b", email="studiob@gmail.com")
    publishers.detect_store_evidence()
    publishers.resolve()
    rows = {r["id"]: r["publisher_id"] for r in db.q("SELECT id, publisher_id FROM developers")}
    assert rows[by_name] == _pub("voodoo") and rows[by_privacy] == _pub("voodoo") and rows[generic] is None


def test_website_on_publisher_domain_alone_links(clean):
    """website_domain weighs exactly the threshold (0.7); float rounding (1 - exp(ln 0.3)) must not drop it."""
    dev = _dev("Example Partner", website="https://www.voodoo.io")
    publishers.detect_store_evidence()
    publishers.resolve()
    row = db.q1("SELECT publisher_id, publisher_score FROM developers WHERE id=%s", (dev,))
    assert row["publisher_id"] == _pub("voodoo") and float(row["publisher_score"]) == 0.7


def test_manual_publisher_is_never_overwritten(clean):
    dev = _dev("VOODOO")
    db.x("UPDATE developers SET publisher_id=%s, extra = extra || '{\"publisher_manual\": \"admin\"}' WHERE id=%s", (_pub("homa"), dev))
    publishers.detect_store_evidence()
    publishers.resolve()
    assert db.val("SELECT publisher_id FROM developers WHERE id=%s", (dev,)) == _pub("homa")


def test_app_ads_manager_domain(clean):
    dev = _dev("Partner Studio", website="https://partner-studio.com")
    db.x("""INSERT INTO app_ads_txt(domain, http_status, lines, variables) VALUES ('partner-studio.com', 200, %s, %s)""",
         (db.j([{"system": "google.com", "account": "pub-9", "rel": "DIRECT"}]), db.j({"MANAGERDOMAIN": ["voodoo.io"]})))
    publishers.detect_app_ads_evidence()
    publishers.resolve()
    assert db.val("SELECT publisher_id FROM developers WHERE id=%s", (dev,)) == _pub("voodoo")


def test_app_ads_overlap_evidence_is_stable_between_runs(clean):
    """The shared-lines detail must not depend on set order, or every run adds another evidence row."""
    dev = _dev("Partner Studio", website="https://partner-studio.com")
    shared = [{"system": f"net{i}.com", "account": f"acc-{i}", "rel": "DIRECT"} for i in range(14)]
    db.x("INSERT INTO app_ads_txt(domain, http_status, lines, variables) VALUES ('partner-studio.com', 200, %s, '{}')", (db.j(shared),))
    db.x("INSERT INTO app_ads_txt(domain, http_status, lines, variables) VALUES ('voodoo.io', 200, %s, '{}')", (db.j(shared),))
    for _ in range(3):
        publishers.detect_app_ads_evidence()
    rows = db.q("SELECT detail FROM publisher_evidence WHERE developer_id=%s AND kind='app_ads_overlap'", (dev,))
    assert len(rows) == 1 and rows[0]["detail"]["shared"] == sorted(rows[0]["detail"]["shared"])


def test_sites_that_were_never_asked_are_not_fresh(clean, monkeypatch):
    for n, error in enumerate(["app_ads_txt: paused after repeated failures", "no app-ads.txt", "app_ads_txt:site2.com: paused after repeated failures"]):
        _dev(f"Studio {n}", website=f"https://site{n}.com")
        clean.x("INSERT INTO app_ads_txt(domain, fetched_at, error) VALUES (%s, now(), %s)", (f"site{n}.com", error))
    clean.x("UPDATE developers SET is_game_dev = true")
    asked: list[str] = []
    monkeypatch.setattr(jobs.appads, "fetch_domain", lambda d: asked.append(d) or {
        "http_status": 404, "lines": [], "variables": {}, "sha256": None, "error": "no app-ads.txt"})
    jobs.app_ads_txt()
    assert "site0.com" in asked and not {"site1.com", "site2.com"} & set(asked)
    asked.clear()
    jobs.app_ads_txt()
    assert "site0.com" not in asked


def test_repeated_evidence_of_one_kind_counts_once(clean):
    dev = _dev("Example Partner", website="https://www.voodoo.io")
    publishers.detect_store_evidence()
    db.x("UPDATE developers SET website='https://voodoo.io/studio' WHERE id=%s", (dev,))  # site moved: a 2nd row
    publishers.detect_store_evidence()
    assert db.val("SELECT count(*) FROM publisher_evidence WHERE developer_id=%s AND kind='website_domain'", (dev,)) == 2
    publishers.resolve()
    assert float(db.val("SELECT publisher_score FROM developers WHERE id=%s", (dev,))) == 0.7  # not 0.91


# ------------------------------------------------------------------------------------ search filters
@pytest.fixture
def catalog(clean):
    a, _ = ingest.upsert_app(ios_record())
    b, _ = ingest.upsert_app(android_record())
    c, _ = ingest.upsert_app(ios_record(store_id="6700000003", bundle_id="com.example.space", title="Galaxy Merge",
                                        description="Merge planets into new worlds.",
                                        released_at=date.today() - timedelta(days=60), rating_count=50_000,
                                        developer={"store_dev_id": "1700000003", "name": "Space Co"}))
    d, _ = ingest.upsert_app(ios_record(store_id="6700000004", bundle_id="com.example.notes", title="Notes Pro",
                                        is_game=False, genre="Productivity", genre_id="6007",
                                        developer={"store_dev_id": "1700000004", "name": "Notes Co"}))
    db.x("UPDATE developers SET country='DE' WHERE name='Space Co'")
    return {"bolt_ios": a, "bolt_android": b, "galaxy": c, "notes": d}


def ids(p: dict) -> set[int]:
    return {r["id"] for r in queries.search_apps(p, 100)["items"]}


def test_search_filters(catalog):
    c = catalog
    assert ids({}) == {c["bolt_ios"], c["bolt_android"], c["galaxy"]}  # games only by default
    assert ids({"type": "apps"}) == {c["notes"]}
    assert ids({"type": "all", "q": "notes"}) == {c["notes"]}
    assert ids({"platform": "android"}) == {c["bolt_android"]}
    assert ids({"platform": "ios,android", "tags": "sorting,screw_bolt"}) == {c["bolt_ios"], c["bolt_android"]}
    assert ids({"any_tags": "merge"}) == {c["galaxy"]}
    assert ids({"not_tags": "merge"}) == {c["bolt_ios"], c["bolt_android"]}
    assert ids({"dev_country": "de"}) == {c["galaxy"]}
    assert ids({"released_within_days": "14"}) == {c["bolt_ios"]}
    assert ids({"min_ratings": "10000"}) == {c["galaxy"]}
    assert ids({"min_installs": "60000"}) == {c["bolt_android"]}
    assert ids({"counterpart": "both"}) == {c["bolt_ios"], c["bolt_android"]}
    assert ids({"counterpart": "single"}) == {c["galaxy"]}
    assert ids({"offer_tags": "ads"}) == {c["bolt_android"]}
    assert ids({"q": "Space Co"}) == {c["galaxy"]}  # developer name matches too
    assert queries.match_app_ids({"tags": "merge"}, [c["galaxy"], c["bolt_ios"]]) == [c["galaxy"]]


def test_search_sorts_and_limits(catalog):
    res = queries.search_apps({"sort": "ratings"}, 2)
    assert res["total"] == 3 and len(res["items"]) == 2 and res["items"][0]["id"] == catalog["galaxy"]
    assert queries.search_apps({}, 10_000)["limit"] == 500


# ------------------------------------------------------------------------------------------ alerts
def _admin_id() -> int:
    return db.val("SELECT id FROM users WHERE username='admin'")


def _watchlist(app_ids: list[int]) -> int:
    lid = db.val("INSERT INTO lists(user_id, name) VALUES (%s, 'watch') RETURNING id", (_admin_id(),))
    for a in app_ids:
        db.x("INSERT INTO list_items(list_id, app_id) VALUES (%s,%s)", (lid, a))
    return lid


def test_app_update_alert_uses_cursor(clean):
    app_id, _ = ingest.upsert_app(ios_record())
    lid = _watchlist([app_id])
    cursor = db.val("SELECT max(id) FROM app_events")
    db.x("""INSERT INTO alert_rules(user_id, name, kind, params, cursor_event_id) VALUES (%s,'Updates','app_update',%s,%s)""",
         (_admin_id(), db.j({"list_id": lid}), cursor))
    assert alerts.evaluate()["alerts"] == 0  # history before the rule is ignored
    ingest.upsert_app(ios_record(version="2.0.0"))
    assert alerts.evaluate()["alerts"] == 1
    assert alerts.evaluate()["alerts"] == 0  # cursor moved
    assert db.q1("SELECT title, body, link FROM alert_events") == {
        "title": "Updates", "body": "Bolt Sort Factory updated to 2.0.0", "link": "/apps/ios/6700000001"}


def test_rank_move_alerts_once_per_chart(clean):
    app_id, _ = ingest.upsert_app(ios_record())
    lid = _watchlist([app_id])
    db.x("""INSERT INTO alert_rules(user_id, name, kind, params) VALUES (%s,'Top 10','rank_move',%s)""",
         (_admin_id(), db.j({"list_id": lid, "top_n": 10})))
    ingest.record_chart("ios", "us", "top_free", "6014", [app_id], "itunes_rss")
    assert alerts.evaluate()["alerts"] == 1
    ingest.record_chart("ios", "us", "top_free", "6014", [app_id], "itunes_rss")  # still #1 an hour later
    assert alerts.evaluate()["alerts"] == 0
    ingest.record_chart("ios", "gb", "top_free", "6014", [app_id], "itunes_rss")  # a different chart
    assert alerts.evaluate()["alerts"] == 1


def test_saved_search_alert_filters_new_games(clean):
    sid = db.val("INSERT INTO saved_searches(user_id, name, params) VALUES (%s,'merge games',%s) RETURNING id",
                 (_admin_id(), db.j({"tags": "merge"})))
    db.x("INSERT INTO alert_rules(user_id, name, kind, params) VALUES (%s,'New merge','saved_search',%s)",
         (_admin_id(), db.j({"saved_search_id": sid})))
    ingest.upsert_app(ios_record())  # sorting game: no match
    ingest.upsert_app(ios_record(store_id="6700000003", title="Galaxy Merge", bundle_id="com.example.space",
                                 description="Merge planets."))
    assert alerts.evaluate()["alerts"] == 1
    assert db.val("SELECT body FROM alert_events") == "Galaxy Merge launched"
    assert alerts.evaluate()["alerts"] == 0


# ------------------------------------------------------------------------------------------ release dates / movers
def test_upcoming_preorders_are_not_new_releases(clean):
    today = date.today()
    out_now, _ = ingest.upsert_app(ios_record())
    soon, _ = ingest.upsert_app(ios_record(store_id="6700000009", bundle_id="com.example.soon", title="Soon Sort",
                                           released_at=today + timedelta(days=40)))
    new = queries.search_apps({"released_within_days": 7}, 50, 0)
    assert [r["id"] for r in new["items"]] == [out_now]
    upcoming = queries.search_apps({"upcoming": "true", "sort": "release_soon"}, 50, 0)
    assert [r["id"] for r in upcoming["items"]] == [soon]
    assert queries.upcoming_count() == 1
    assert [r["id"] for r in queries.search_apps({}, 50, 0)["items"]] == [out_now, soon]  # default sort: upcoming last
    counts = queries.overview()
    assert counts["new_7d"] == 1 and counts["upcoming"] == 1
    pulse = queries.pulse(30)
    assert all(str(r["week"]) <= str(today) for r in pulse["tag_trend"])
    assert pulse["current_week"] <= today


def _run_at(chart_ids: list[int], hours_ago: float) -> None:
    ingest.record_chart("ios", "us", "top_free", "6014", chart_ids, "itunes_rss")
    db.x("UPDATE chart_runs SET captured_at = now() - make_interval(secs => %s) WHERE id = (SELECT max(id) FROM chart_runs)",
         (hours_ago * 3600,))


def test_movers_use_the_oldest_capture_while_history_is_short(clean):
    a, _ = ingest.upsert_app(ios_record())
    b, _ = ingest.upsert_app(ios_record(store_id="6700000002", bundle_id="com.example.two", title="Two"))
    _run_at([a, b], 0)
    assert "Only one capture" in queries.top_movers(days=1)["note"]
    db.x("DELETE FROM chart_runs")
    _run_at([a, b], 5)
    _run_at([b, a], 0)
    m = queries.top_movers(days=1)
    assert m["partial"]["window"] == "1 day" and m["partial"]["full_from"] > m["compared_to"]
    assert [r["id"] for r in m["climbers"]] == [b] and [r["id"] for r in m["fallers"]] == [a]
    six = queries.top_movers(hours=6)
    assert six["partial"]["window"] == "6 hours"
    assert queries.top_movers(hours=4)["partial"] is None  # 5 h old run covers a 4 h window
    _run_at([a, b], 26)
    full = queries.top_movers(days=1)
    assert full["partial"] is None and full["compared_to"] < m["compared_to"]
