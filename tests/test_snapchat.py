"""Snapchat Ads Gallery: search names, the API's answers, the hourly job and everything that shows its ads. The answers in
fixtures/snap_ads.json have the API's form of 2026-12-06 with made-up values."""
from __future__ import annotations

import copy
import itertools
import json
from datetime import date, timedelta

import pytest

from conftest import FakeResponse, android_record, ios_record, load_json
from scout import db, ingest, jobs, mcp_server, queries, static_export
from scout.analysis import alerts
from scout.http import HttpError
from scout.jobs import run_job
from scout.sources import snap

TODAY = date(2026, 12, 6)


def answers() -> list[dict]:
    return copy.deepcopy(load_json("snap_ads.json"))


def ads_of(pages: list[dict]) -> list[dict]:
    return [x["ad_preview"] for p in pages for x in p["ad_previews"]]


def rows_of(ads: list[dict], **kw) -> list[dict]:
    return snap.creatives([snap.parse(a) for a in ads], TODAY, **kw)


# ------------------------------------------------------------------------------------------ names
@pytest.mark.parametrize("names, terms", [
    (["Dream Games, Ltd."], ["Dream Games"]),
    (["Circle Games", "Circle Games Teknoloji Anonim Sirketi"], ["Circle Games"]),  # the shorter one finds both
    (["Habby (Singapore) PTE. LTD."], ["Habby"]),
    (["FUN GAMES FOR FREE", "Wildlife Studios Limited"], ["FUN GAMES FOR FREE", "Wildlife Studios"]),
    (["King", "King.com Limited"], ["King", "King.com"]),
    (["EA", "Electronic Arts Inc."], ["Electronic Arts"]),  # two letters would match half the gallery
    (["网易"], ["网易"]),
    (["Games"], []), (["AI"], []), ([None, ""], []),
])
def test_search_terms(names, terms):
    assert snap.search_terms(*names) == terms


def test_search_terms_use_the_names_searched_anyway():
    assert snap.search_terms("Voodoo Games Studio", covered_by=["Voodoo"]) == ["Voodoo"]
    assert snap.search_terms("Homa Cooking", covered_by=["Homa"]) == ["Homa Cooking"]  # too short to stand for others


# ------------------------------------------------------------------------------------------ answers
def test_pages_post_the_name_and_follow_the_links(monkeypatch):
    sent, pages = [], answers()

    def fake(url, source, **kw):
        sent.append((url, source, kw))
        return FakeResponse(pages[len(sent) - 1])

    monkeypatch.setattr(snap, "fetch", fake)
    got = list(snap.pages("Example Studio"))
    assert [len(ads) for ads, _ in got] == [4, 3] and got[0][1] == pages[0]["paging"]["next_link"] and got[1][1] is None
    assert sent[0] == (snap.API, "snap_api", {"method": "POST", "json": {"paying_advertiser_name": "Example Studio"}})
    assert sent[1][0] == pages[0]["paging"]["next_link"] and sent[1][2] == sent[0][2]
    assert got[0][0][0] == snap.parse(pages[0]["ad_previews"][0]["ad_preview"])
    assert len(json.dumps(got[0][0])) < len(json.dumps(pages[0])) / 3  # a long read waits in the database between two runs

    sent.clear()
    pages[0]["paging"]["next_link"] = "https://elsewhere.example/next"
    assert [link for _, link in snap.pages("Example Studio")] == [None] and len(sent) == 1


def test_one_row_per_video_and_game():
    rows = {r["source_ad_id"]: r for r in rows_of(ads_of(answers()))}
    assert set(rows) == {"boltvideo1/6700000001", "storypart1/6700000001", "lens1/6700000001",
                         "newpicture/com.example.newgame", "othervideo/6799999999"}  # the web page ad names no app
    v = rows["boltvideo1/6700000001"]  # an iPhone and an Android ad with the same video
    assert (v["impressions"], v["ads"], v["status"], v["format"]) == (6500, 2, "active", "video")
    assert v["first_seen"] == date(2026, 9, 20) and v["last_seen"] is None
    assert v["countries"] == ["TR", "FR", "DE", "GR"] and v["platforms"] == ["android", "ios"]
    assert v["media_url"] == "https://cf-st.sc-cdn.net/d/boltvideo1.67"  # works without the long signature
    assert v["playable_url"] == "https://cf-st.sc-cdn.net/d/play1/index.html?go=Signed%3D%3D"  # needs it
    assert v["title"] == "Sort the bolts" and v["advertiser"] == "Example Studio Ltd"
    assert v["view_url"] == "https://adsgallery.snap.com/?adId=video-ios"  # the most seen of the two
    assert v["raw"]["headlines"] == ["Sort the bolts", "Triez les boulons"] and v["raw"]["languages"] == ["en", "fr"]
    assert v["raw"]["views"] == {"TR": 3000, "FR": 2000, "DE": 1000, "GR": 500} and v["raw"]["cta"] == "INSTALL NOW"

    story = rows["storypart1/6700000001"]  # not paused, but its last day has passed
    assert story["status"] == "stopped" and story["last_seen"] == date(2026, 7, 15)
    assert [u.rsplit("/", 1)[-1] for u in story["raw"]["story"]] == ["storypart1.67", "storypart2.67"]
    lens = rows["lens1/6700000001"]
    assert lens["format"] == "lens" and lens["media_url"].endswith("lens1.mp4") and lens["thumb_url"].endswith("lens1.png")
    picture = rows["newpicture/com.example.newgame"]
    assert picture["format"] == "image" and picture["thumb_url"] == picture["media_url"]


def test_a_running_ad_hides_the_last_day_of_its_twin():
    ads = ads_of(answers())[:2]
    ads[1] |= {"status": "ACTIVE", "end_date": "2026-11-01T00:00:00.000Z"}
    assert [r["last_seen"] for r in rows_of(ads)] == [None]


def test_ads_that_name_one_store_each_are_joined():
    ads = ads_of(answers())[:2]
    del ads[0]["app_install_preview"]["android_app_url"], ads[1]["app_install_preview"]["ios_app_id"]
    assert len(rows_of(ads)) == 2
    joined = rows_of(ads, twins={"com.example.boltsort": "6700000001"})
    assert [(r["source_ad_id"], r["ads"]) for r in joined] == [("boltvideo1/6700000001", 2)]


# ------------------------------------------------------------------------------------------ the job
class Gallery:
    """Answers like the API: `pages` for "Example Studio", nothing for every other name. `endless`: names with more pages
    than anyone would read, each with one ad paid by the given company."""

    def __init__(self):
        self.pages, self.asked, self.fail, self.endless, self.cursor = answers(), [], {}, {}, itertools.count(1)

    def fetch(self, url, source, *, method, json):
        name = json["paying_advertiser_name"]
        self.asked.append((name, url))
        if name in self.fail:
            raise HttpError(f"HTTP {self.fail[name]}", self.fail[name])
        if name in self.endless:
            n = next(self.cursor)
            ad = {"id": f"{name}-{n}", "paying_advertiser_name": self.endless[name], "status": "ACTIVE", "impressions_total": 5}
            return FakeResponse({"ad_previews": [{"ad_preview": ad}], "paging": {"next_link": f"{snap.API}?cursor={n}"}})
        if name != "Example Studio":
            return FakeResponse({"ad_previews": [], "paging": {}})
        return FakeResponse(self.pages[0 if url == snap.API else 1])

    def ad(self, ad_id) -> dict:
        return next(a for a in ads_of(self.pages) if a["id"] == ad_id)

    def more_views(self, ad_id, n):
        ad = self.ad(ad_id)
        ad["impressions_total"] += n
        ad["impressions_map"]["de"] += n

    def add_video(self, name, views):
        """A new video of the tracked game that started yesterday."""
        ad = copy.deepcopy(self.ad("video-ios")) | {
            "id": name, "start_date": f"{date.today() - timedelta(days=1)}T08:00:00.000Z", "impressions_total": views,
            "impressions_map": {"de": views}, "top_snap_media_download_link": f"https://cf-st.sc-cdn.net/d/{name}.67?mo=x"}
        self.pages[0]["ad_previews"].append({"ad_preview": ad})

    def names(self) -> list[str]:
        return list(dict.fromkeys(name for name, _ in self.asked))


@pytest.fixture
def gallery(clean, monkeypatch):
    db.x("DELETE FROM kv WHERE starts_with(key, 'snap_read')")
    g = Gallery()
    monkeypatch.setattr(snap, "fetch", g.fetch)
    g.ios, _ = ingest.upsert_app(ios_record())
    g.android, _ = ingest.upsert_app(android_record())
    return g


def creatives() -> dict[str, dict]:
    return {r["source_ad_id"].split("/")[0]: r for r in db.q("SELECT * FROM ad_creatives")}


def search() -> dict:
    return db.q1("SELECT *, next_check::date - checked_at::date AS again FROM ad_searches WHERE term = 'example studio'")


def three_days_later():
    """Move everything the job remembers three days back."""
    db.x("UPDATE ad_searches SET checked_at = checked_at - interval '3 days', next_check = now() - interval '1 minute' WHERE term = 'example studio'")
    for r in db.q("SELECT id, raw FROM ad_creatives"):
        seen = {(date.fromisoformat(d) - timedelta(days=3)).isoformat(): v for d, v in r["raw"]["seen"].items()}
        db.x("UPDATE ad_creatives SET raw = raw || %s, gain_since = gain_since - 3, fetched_at = fetched_at - interval '3 days', "
             "found_at = found_at - interval '3 days' WHERE id = %s", (db.j({"seen": seen}), r["id"]))


def test_job_saves_the_ads_of_tracked_games(gallery):
    res = run_job("snap_ads", "test")
    assert res["status"] == "ok" and (res["videos"], res["games"], res["queued"], res["waiting"]) == (3, 1, 1, 0)
    rows = creatives()
    assert set(rows) == {"boltvideo1", "storypart1", "lens1"} and {r["app_id"] for r in rows.values()} == {gallery.ios}
    assert all(r["impressions_gain"] is None and r["gain_since"] is None for r in rows.values())  # nothing to compare with
    s = search()
    assert (s["found"], s["matched"], s["complete"], s["error"]) == (7, 4, True, None)
    assert s["again"] == 1  # the studio advertises a game we did not know: its ads are saved once it is tracked
    queue = {(r["platform"], r["store_id"]) for r in db.q("SELECT platform, store_id FROM discovery_queue WHERE source='snap_ads'")}
    assert queue == {("android", "com.example.newgame")}  # not the app of another company whose name contains the words
    assert db.val("SELECT count(*) FROM ad_searches WHERE found = 0") == len(gallery.names()) - 1 > 20  # the publishers

    gallery.asked.clear()
    assert run_job("snap_ads", "test")["searches"] == 0 and not gallery.asked  # nothing is due twice


def test_growth_between_two_checks(gallery):
    run_job("snap_ads", "test")
    three_days_later()
    gallery.add_video("newvideo", 4500)
    gallery.more_views("video-ios", 250)
    assert run_job("snap_ads", "test")["searches"] == 1
    rows, today = creatives(), db.val("SELECT (now() AT TIME ZONE 'UTC')::date")
    then = today - timedelta(days=3)
    assert (rows["boltvideo1"]["impressions"], rows["boltvideo1"]["impressions_gain"], rows["boltvideo1"]["gain_since"]) == (6750, 250, then)
    assert rows["boltvideo1"]["last_seen"] == today  # new views: it is still shown
    assert (rows["lens1"]["impressions_gain"], rows["lens1"]["last_seen"]) == (0, None)
    assert (rows["newvideo"]["impressions_gain"], rows["newvideo"]["gain_since"]) == (4500, then)  # started after the check
    assert rows["boltvideo1"]["raw"]["seen"] == {then.isoformat(): 6500, today.isoformat(): 6750}
    assert search()["again"] == 3
    order = lambda sort: [x["impressions"] for x in queries.ads({"sort": sort, "app_id": gallery.ios})["items"]]  # noqa: E731
    assert order("growth") == [4500, 6750, 900, 700] and order("views") == [6750, 4500, 900, 700]


def test_views_never_go_down(gallery):
    run_job("snap_ads", "test")
    three_days_later()
    gallery.pages[0]["ad_previews"] = [x for x in gallery.pages[0]["ad_previews"] if x["ad_preview"]["id"] != "video-android"]
    run_job("snap_ads", "test")  # an ad older than 12 months leaves the gallery
    v = creatives()["boltvideo1"]
    assert (v["impressions"], v["impressions_gain"], v["ads"]) == (6500, 0, 1)


def test_an_incomplete_read_measures_no_growth(gallery, monkeypatch):
    run_job("snap_ads", "test")
    three_days_later()
    gallery.more_views("video-ios", 250)
    run_job("snap_ads", "test")
    three_days_later()
    monkeypatch.setattr(jobs, "SNAP_PAGES", 1)  # more ads than the job reads
    gallery.more_views("video-ios", 1000)
    run_job("snap_ads", "test")
    rows = creatives()
    assert search()["complete"] is False and len(rows) == 3  # the unread lens ad stays
    assert (rows["boltvideo1"]["impressions"], rows["boltvideo1"]["impressions_gain"]) == (7750, 250)
    assert len(rows["boltvideo1"]["raw"]["seen"]) == 2


def test_growth_of_a_video_first_seen_in_an_unfinished_read(gallery, monkeypatch):
    run_job("snap_ads", "test")
    three_days_later()
    gallery.add_video("newvideo", 4500)
    with monkeypatch.context() as m:
        m.setattr(jobs, "SNAP_TURN", 1)
        assert run_job("snap_ads", "test")["unfinished"] == 1
    assert creatives()["newvideo"]["impressions_gain"] is None  # saved, but growth is measured on complete reads only
    run_job("snap_ads", "test")
    assert search()["complete"] and creatives()["newvideo"]["impressions_gain"] == 4500
    db.x("UPDATE ad_searches SET next_check = now() WHERE term = 'example studio'")
    run_job("snap_ads", "test")  # a second read on one day, as when two names of a company find the same ads
    assert creatives()["newvideo"]["impressions_gain"] == 4500


def unfinished() -> list[str]:
    return [r["term"] for r in db.q("SELECT value->>'term' AS term FROM kv WHERE starts_with(key, 'snap_read:') ORDER BY updated_at")]


def test_a_read_cut_off_by_the_deadline_goes_on_in_the_next_run(gallery, monkeypatch):
    late = []
    monkeypatch.setattr(jobs, "_out_of_time", lambda stats=None: bool(gallery.asked and gallery.asked[-1][0] == "Example Studio") and not late)
    res = run_job("snap_ads", "test")
    assert (res["unfinished"], res["waiting"]) == (1, 1) and search() is None and unfinished() == ["Example Studio"]
    assert set(creatives()) == {"boltvideo1", "storypart1"}  # what was read is shown already
    gallery.asked.clear()
    late.append(True)  # from now on there is time
    assert run_job("snap_ads", "test")["searches"] == 1
    assert gallery.asked == [("Example Studio", gallery.pages[0]["paging"]["next_link"])]  # the second page only
    assert len(creatives()) == 3 and search()["found"] == 7 and search()["complete"] and not unfinished()


def test_long_lists_are_read_in_turns(gallery, monkeypatch):
    """A company with thousands of ads must not hold up the others (the first cloud run read nothing but Easybrain)."""
    monkeypatch.setattr(jobs, "SNAP_TURN", 1)
    names = jobs._snap_due()
    giants = names[:4]
    gallery.endless = {g: f"{g} Ltd" for g in giants}
    monkeypatch.setattr(jobs, "SNAP_OTHER", 99)
    run_job("snap_ads", "test")
    assert gallery.names() == names and unfinished() == [*giants, "Example Studio"]  # one page each, then the next name
    gallery.asked.clear()
    run_job("snap_ads", "test")
    assert gallery.names() == giants[:3]  # those that waited longest
    gallery.asked.clear()
    run_job("snap_ads", "test")
    assert gallery.names() == [giants[3], "Example Studio", giants[0]] and search()["complete"]
    db.x("UPDATE kv SET updated_at = now() - interval '13 hours' WHERE starts_with(key, 'snap_read:')")
    gallery.asked.clear()
    run_job("snap_ads", "test")
    assert gallery.asked == [(g, snap.API) for g in giants]  # page links that old are not trusted: from the start


def test_names_not_worth_reading_to_the_end(gallery, monkeypatch):
    stray, brand, short = [n for n in jobs._snap_due() if n != "Example Studio"][:2] + ["Peak"]
    gallery.endless = {stray: "Another Company", brand: f"{brand} Ltd", short: "Peak Ltd"}
    monkeypatch.setattr(jobs, "SNAP_PAGES_SHORT", 8)
    run_job("snap_ads", "test")
    read = {r["term"]: (r["found"], r["complete"], r["matched"]) for r in db.q("SELECT * FROM ad_searches WHERE found > 0 AND matched = 0")}
    assert read == {stray.lower(): (jobs.SNAP_STRAY, False, 0),  # only other companies whose names contain the words
                    brand.lower(): (jobs.SNAP_OTHER, False, 0),  # its ads show none of our games
                    "peak": (8, False, 0)}
    assert len(creatives()) == 3 and not unfinished()


def test_a_page_link_that_expired_is_read_from_the_start(gallery):
    jobs._kv_put("snap_read:example studio", {"term": "Example Studio", "link": snap.API + "?cursor=old", "pages": 1, "ads": []})
    answer = gallery.fetch

    def fetch(url, source, **kw):
        if "cursor=old" in url:
            raise HttpError("HTTP 400", 400)
        return answer(url, source, **kw)

    snap.fetch = fetch  # the fixture's monkeypatch restores the real one
    run_job("snap_ads", "test")
    assert len(creatives()) == 3 and search()["found"] == 7 and not unfinished()


def test_errors_of_the_api(gallery):
    gallery.fail["Example Studio"] = 400
    res = run_job("snap_ads", "test")
    s = search()
    assert res["errors"] == 1 and "400" in s["error"] and s["again"] == 14  # this name is refused; the others went on
    assert db.val("SELECT count(*) FROM ad_searches WHERE error IS NULL") > 20
    assert queries.ad_checks()[db.val("SELECT developer_id FROM apps WHERE id=%s", (gallery.ios,))]["checked_at"] is None

    db.x("TRUNCATE ad_searches")
    gallery.asked.clear()
    first = jobs._snap_due()[0]
    gallery.fail[first] = 503
    run_job("snap_ads", "test")
    assert gallery.names() == [first] and db.val("SELECT count(*) FROM ad_searches") == 0  # down: try again next hour


def test_search_order(gallery):
    """Known publishers, then marked studios, then by turns a studio with a new hit and a big one."""
    def studio(n, name, **over):
        app_id, _ = ingest.upsert_app(ios_record(store_id=f"68000000{n:02}", bundle_id=f"com.studio{n}.game", title=f"Game {n}",
                                                 developer={"store_dev_id": f"16000000{n:02}", "name": name}, **over))
        return app_id

    old = {"released_at": date.today() - timedelta(days=900)}
    studio(1, "Biggest Old", rating_count=9_000_000, **old)
    studio(2, "Second Old", rating_count=5_000_000, **old)
    for n, name, rank in ((3, "Fresh Nine", 9), (4, "Fresh One", 1)):
        db.x("UPDATE apps SET best_rank = %s WHERE id = %s", (rank, studio(n, name, rating_count=10)))
    db.x("UPDATE developers SET starred = true WHERE id = (SELECT developer_id FROM apps WHERE id = %s)", (studio(5, "Marked Small", rating_count=1, **old),))
    due = jobs._snap_due()
    publishers = queries.publisher_ad_names()
    assert due[:len(publishers)] == list({t.lower(): t for t in publishers}.values())
    assert due[len(publishers):][:5] == ["Marked Small", "Fresh One", "Biggest Old", "Fresh Nine", "Second Old"]


def test_a_studio_with_a_new_hit_is_asked_for_again_soon(gallery):
    gallery.pages = [{"ad_previews": [], "paging": {}}]
    run_job("snap_ads", "test")
    assert search()["again"] == 14
    db.x("UPDATE ad_searches SET checked_at = now() - interval '3 days'")
    assert jobs._snap_due() == []
    db.x("UPDATE apps SET best_rank = 5, released_at = now() - interval '18 days' WHERE id = %s", (gallery.ios,))
    assert jobs._snap_due() == ["Example Studio"]
    run_job("snap_ads", "test")
    assert jobs._snap_due() == []


# ------------------------------------------------------------------------------------------ one game on two stores
def test_an_ad_that_names_both_listings_joins_them(clean, monkeypatch):
    g = Gallery()
    monkeypatch.setattr(snap, "fetch", g.fetch)
    ios, _ = ingest.upsert_app(ios_record(bundle_id="com.example.boltsort.ios"))
    android, _ = ingest.upsert_app(android_record(title="Bolt Sort: Nuts"))
    assert db.val("SELECT counterpart_id FROM apps WHERE id=%s", (ios,)) is None
    assert run_job("snap_ads", "test")["paired"] == 1
    assert [db.val("SELECT counterpart_id FROM apps WHERE id=%s", (i,)) for i in (ios, android)] == [android, ios]
    assert queries.get_app(android)["ads_count"] == 3


@pytest.mark.parametrize("android_title, same_video, paired", [
    ("Bolt Sort Factory", False, True),  # one payer, equal titles
    ("Bolt Sort Factory - Nuts", True, True),  # titles that begin alike and a shared video
    ("Bolt Sort Factory - Nuts", False, False),
    ("Screw Jam", True, False),
])
def test_listings_advertised_one_store_at_a_time(clean, monkeypatch, android_title, same_video, paired):
    g = Gallery()
    monkeypatch.setattr(snap, "fetch", g.fetch)
    ios, _ = ingest.upsert_app(ios_record(bundle_id="com.example.other", title="Bolt Sort Factory"))
    android, _ = ingest.upsert_app(android_record(title=android_title))
    a, b = g.ad("video-ios"), g.ad("video-android")
    del a["app_install_preview"]["android_app_url"], b["app_install_preview"]["ios_app_id"]
    if not same_video:
        b["top_snap_media_download_link"] = "https://cf-st.sc-cdn.net/d/differentvideo.67"
    g.pages = [{"ad_previews": [{"ad_preview": a}, {"ad_preview": b}], "paging": {}}]
    run_job("snap_ads", "test")
    assert (db.val("SELECT counterpart_id FROM apps WHERE id=%s", (ios,)) == android) is paired


def test_store_ids_that_differ_in_capitals_are_one_game(clean):
    ios, _ = ingest.upsert_app(ios_record(bundle_id="com.Example.BoltSort"))
    android, _ = ingest.upsert_app(android_record())
    assert [db.val("SELECT counterpart_id FROM apps WHERE id=%s", (i,)) for i in (ios, android)] == [android, ios]


# ------------------------------------------------------------------------------------------ where the ads are shown
def test_ad_library_filters(gallery):
    run_job("snap_ads", "test")
    db.x("INSERT INTO ad_creatives(source, source_ad_id, network, advertiser, body) VALUES ('adscope', 'old', 'meta', 'Novel App', 'a text')")
    found = lambda **p: {r["source_ad_id"].split("/")[0] for x in queries.ads(p)["items"]  # noqa: E731
                         for r in [db.q1("SELECT source_ad_id FROM ad_creatives WHERE id=%s", (x["id"],))]}
    assert found() == {"boltvideo1", "storypart1", "lens1", "old"}
    assert found(linked="true") == found(network="snapchat") == found(q="bolt sort") == {"boltvideo1", "storypart1", "lens1"}
    assert found(status="stopped") == {"storypart1"} and found(playable="true") == {"boltvideo1"}
    assert found(country="NL") == {"storypart1"} and found(format="lens") == {"lens1"}
    assert found(days=(date.today() - date(2026, 9, 25)).days) == {"lens1"}  # the video began on 20 September
    assert found(app_id=gallery.android) == found(app_id=gallery.ios) == {"boltvideo1", "storypart1", "lens1"}
    cov = {r["source"]: r for r in queries.ads({})["coverage"]}
    assert (cov["snap_api"]["n"], cov["snap_api"]["linked"], cov["snap_api"]["games"]) == (3, 3, 1)
    assert (cov["adscope"]["n"], cov["adscope"]["linked"]) == (1, 0)


def test_a_game_page_says_what_was_checked(gallery):
    check = queries.get_app(gallery.ios)["ad_check"]
    assert check["names"] == ["Example Studio"] and check["checked_at"] is None  # its turn has not come yet
    run_job("snap_ads", "test")
    game = queries.get_app(gallery.android)  # the ads are saved with the iOS version
    assert (game["ads_count"], game["ads_views"]) == (3, 8100)
    assert game["ad_check"]["found"] == 7 and game["ad_check"]["complete"] and game["ad_check"]["checked_at"]
    quiet, _ = ingest.upsert_app(ios_record(store_id="6700000077", bundle_id="com.quiet.game", developer={"store_dev_id": "77", "name": "Games"}))
    assert queries.get_app(quiet)["ad_check"]["names"] == []  # too general to search for


def test_assistant_tools(gallery):
    run_job("snap_ads", "test")
    res = json.loads(mcp_server.search_ads(app="android:com.example.boltsort", active_only=True))
    assert [x["impressions"] for x in res["items"]] == [6500, 700]
    ad = json.loads(mcp_server.get_ad(res["items"][0]["id"]))
    assert ad["details"]["views"]["TR"] == 3000 and ad["details"]["names"] and "raw" not in ad


def test_new_ad_alert_once_per_game(gallery):
    user = db.val("SELECT id FROM users WHERE username='admin'")
    lid = db.val("INSERT INTO lists(user_id, name) VALUES (%s, 'Watch') RETURNING id", (user,))
    db.x("INSERT INTO list_items(list_id, app_id) VALUES (%s, %s)", (lid, gallery.android))
    db.x("INSERT INTO alert_rules(user_id, name, kind, params) VALUES (%s, 'Ads', 'new_ad', %s)", (user, db.j({"list_id": lid})))
    run_job("snap_ads", "test")
    assert alerts.evaluate()["alerts"] == 0  # the first search finds a year of ads: that is no news
    three_days_later()
    gallery.add_video("new1", 10)
    gallery.add_video("new2", 20)
    run_job("snap_ads", "test")
    assert alerts.evaluate()["alerts"] == 1
    ev = db.q1("SELECT body, link FROM alert_events")
    assert ev == {"body": "2 new snapchat ads for Bolt Sort Factory", "link": f"/ads?app_id={gallery.ios}&sort=newest"}
    three_days_later()
    gallery.more_views("new1", 10)
    run_job("snap_ads", "test")  # refreshed, not new
    assert alerts.evaluate()["alerts"] == 0


def test_online_version(gallery, tmp_path):
    run_job("snap_ads", "test")
    dead = "https://video.xx.fbcdn.net/v/t42/abc.mp4?_nc_cat=1&oe=68B2C5F1&_nc_sid=2"
    db.x("""INSERT INTO ad_creatives(source, source_ad_id, network, advertiser, body, media_url, app_id)
            VALUES ('adscope', 'old', 'meta', 'Example Studio', %s, %s, %s), ('adscope', 'novel', 'meta', 'Novel App', 'UNRELATED-TEXT', %s, NULL)""",
         ("x" * 5000, dead, gallery.ios, dead))
    static_export.export(tmp_path / "site")
    load = lambda rel: json.loads((tmp_path / "site" / rel).read_text())  # noqa: E731
    library = load("ads.json")
    rows = [dict(zip(library["fields"], r)) for r in library["rows"]]
    assert [r["impressions"] for r in rows] == [6500, 900, 700, None]
    assert "UNRELATED-TEXT" not in (tmp_path / "site" / "ads.json").read_text()  # ads of tracked games only
    assert rows[3]["media_expired"] and rows[3]["media_url"] is None and len(rows[3]["body"]) == static_export.AD_TEXT_CHARS
    bundle = lambda i: load(f"app/{i // static_export.APP_SHARD}.json")[str(i)]  # noqa: E731
    ios, android = bundle(gallery.ios), bundle(gallery.android)
    assert len(ios["ads"]) == 4 and android["ads"] == []  # the browser adds those of the other version
    assert ios["ads"][0]["raw"]["views"]["TR"] == 3000 and "seen" not in ios["ads"][0]["raw"] and len(ios["ads"][3]["body"]) == 5000
    server = queries.get_app(gallery.android)
    for key in ("ads_count", "ads_views"):
        assert android["detail"][key] == ios["detail"][key] == server[key]
    assert android["detail"]["ad_check"]["names"] == server["ad_check"]["names"] == ["Example Studio"]
