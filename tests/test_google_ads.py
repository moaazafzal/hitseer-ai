"""Ads on Google: the files of the Ads Transparency Center, the weekly read, matching companies with studios, the job and
everything that shows its results. The lines have the form of 2026-12-07 with made-up values."""
from __future__ import annotations

import gzip
import http.server
import json
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from conftest import FakeResponse, android_record, ios_record
from scout import config, db, http as scout_http, ingest, mcp_server, queries, static_export
from scout.analysis.companies import company
from scout.http import HttpError
from scout.jobs import run_job
from scout.sources import google_ads

DAY = date(2026, 12, 7)
OPEN_END = 2 ** 63 - 1  # Google's upper end of "10 million or more"


def ago(days: int) -> str:
    return (DAY - timedelta(days=days)).isoformat()


def ar(n: int) -> str:
    return f"AR{n:020d}"


def line(ad: int, by: int = 1, name: str = "Example Studio Ltd", first: int = 100, last: int = 0, shown=(1000, 2000), tr=None,
         country: str = "CY", legal: str | None = None, format: str = "VIDEO", topic: str = google_ads.TOPIC, places=None, regions=("DE", "FR")) -> bytes:
    """One line of Google's files. `first` and `last` count back in days; `places`: {"PLAY": (low, high)}. An ad has no
    numbers in its first 90 days."""
    def region(code, r):
        days = {"region_code": code, "first_shown": ago(first), "last_shown": ago(last)}
        if first < 90:
            return {**days, "times_shown_availability_date": ago(first - 90)}
        on = {"SEARCH": (0, 1000), "PLAY": (0, 1000), "YOUTUBE": (0, 1000), **(places or {})}
        return {**days, "times_shown_end_date": ago(max(90, last)), "times_shown_lower_bound": str(r[0]), "times_shown_upper_bound": str(r[1]),
                "surface_serving_stats": {"surface_serving_stats": [
                    {"surface": s, "times_shown_upper_bound": str(hi), "times_shown_lower_bound": str(lo)} for s, (lo, hi) in on.items()]}}
    stats = [region("EEA", shown)] if regions else []
    stats += [region(code, (shown[0] // (i + 1), shown[1])) for i, code in enumerate(regions)] + ([region("TR", tr)] if tr else [])
    row = {"advertiser_id": ar(by), "creative_id": f"CR{ad:020d}", "creative_page_url": "https://adstransparency.google.com/x",
           "ad_format_type": format, "advertiser_disclosed_name": name, "advertiser_legal_name": legal or name, "advertiser_location": country,
           "region_stats": stats, "topic": topic, "is_funded_by_google_ad_grants": False}
    return json.dumps(row, separators=(",", ":"), ensure_ascii=False).replace("&", "\\u0026").encode()


def records(rows: list[bytes]) -> dict[str, dict]:
    days = google_ads._days(DAY)
    total, games = google_ads.count(rows, days)
    return {id.decode(): a.record(id.decode(), total[id], days) for id, a in games.items()}


# ------------------------------------------------------------------------------------------ company names
@pytest.mark.parametrize("name, letters, form", [
    ("SayGames Limited", "saygames", {"ltd"}), ("Say Games LTD.", "saygames", {"ltd"}), ("SayGames", "saygames", set()),
    ("Supercell Oy", "supercell", {"oy"}), ("VOODOO S.A.S.", "voodoo", {"sas"}), ("Acme B V", "acme", {"bv"}),
    ("Tripledot Studios Pte. Ltd.", "tripledotstudios", {"pte", "ltd"}), ("Wolves Yazılım Limited Şirketi", "wolvesyazilim", {"ltd"}),
    ("Dream Games Oyun A.Ş.", "dreamgamesoyun", {"as"}), ("Realms Distribution sp. z o. o.", "realmsdistribution", {"spzoo"}),
    ("Bohemia s. r.o.", "bohemia", {"sro"}), ("Ribs Games UG (haftungsbeschränkt)", "ribsgames", {"ug"}), ("Ribs Games UG haftungsbeschraenkt", "ribsgames", {"ug"}),
    ("株式会社サイゲームス", "サイゲームス", {"kk"}), ("(주)키글", "키글", {"kk"}), ("上海米哈游有限公司", "上海米哈游", {"ltd"}),
    ("CÔNG TY TNHH MTV Rainbow", "rainbow", {"ltd"}), ("CÔNG TY CỔ PHẦN Rainbow", "rainbow", {"jsc"}), ("Rainbow Joint Stock Company", "rainbow", {"jsc"}),
    ("UAB Acme", "acme", {"uab"}), ("Acme, UAB", "acme", {"uab"}), ("SAS Institute Inc.", "sasinstitute", {"inc"}), ("ТОВ Акме", "акме", {"tov"}),
    ("Fun.com", "fundotcom", set()), ("Funcom", "funcom", set()), ("Bits & Pieces Co., Ltd.", "bitsandpieces", {"ltd"}),
    ("Limited", "limited", set()), ("Infinity Studio (PK)", "infinitystudio", set()), (None, "", set()),
])
def test_company_names(name, letters, form):
    assert company(name) == (letters, frozenset(form))


def advertiser(n: int = 1, play: int = 50, video: int = 100, **changes) -> dict:
    """A record of the weekly read. `play`: percent of the views in Google Play, `video`: percent of the ads."""
    a = {"id": ar(n), "name": "Acme", "legal": None, "country": "FR", "ads": 20, "all_ads": 20, "new": 0, "before": 0, "views": [1000, 2000],
         "first": ago(99), "last": ago(0), "countries": {"DE": 1}, "months": {}, "top": [], **changes}
    return {**{"all_ads": a["ads"], "running": a["ads"], "month": a["ads"], "formats": {"video": video, "text": 100 - video},
               "shown_on": {"play": play * 1000, "youtube": (100 - play) * 1000}}, **a, "all_ads": changes.get("all_ads", a["ads"])}


def found(advertisers: list[dict], *studios: dict) -> dict[str, set[int]]:
    """The companies to show, by id, with their studios (numbered from 1)."""
    studios = [{"id": i, "platform": "ios", "country": None, "games": 1, "also": [], **s} for i, s in enumerate(studios, 1)]
    return {a["id"]: ours for a, ours in google_ads.companies(advertisers, studios, DAY.isoformat())}


@pytest.mark.parametrize("a, studio, same", [
    # The same name and legal form: the same company, however few its ads and wherever it is.
    ({"name": "Say Games LTD.", "ads": 1, "all_ads": 50, "play": 0}, {"names": ["SayGames Limited"]}, True),
    ({"name": "Acme Ltd", "country": "HK", "ads": 1}, {"names": ["Acme Pte. Ltd."], "country": "SG"}, True),
    ({"name": "Nine", "legal": "Nine Dots Inc.", "ads": 1}, {"names": ["Nine Dots, Inc"]}, True),
    ({"name": "Cygames, Inc.", "ads": 1}, {"names": ["株式会社Cygames"]}, True),
    ({"name": "Acme Ltd", "ads": 1}, {"names": ["Bolt Fun"], "also": ["Acme Limited"]}, True),  # its account on the other store
    ({"name": "JJ Ltd"}, {"names": ["JJ Ltd"]}, False),  # too short to mean one company
    ({"name": "Other Ltd"}, {"names": ["SayGames Ltd", None]}, False),
    # Another legal form: a group of companies when it is large, otherwise two that share a name.
    ({"name": "Acme SAS"}, {"names": ["Acme A.S."]}, True),
    ({"name": "Acme SAS", "play": 0}, {"names": ["Acme A.S."]}, False),
    ({"name": "Acme SAS", "play": 0, "ads": 100}, {"names": ["Acme A.S."], "games": 10}, True),
    ({"name": "Acme SAS", "ads": 9}, {"names": ["Acme A.S."]}, False),
    ({"name": "Acme SAS", "ads": 9}, {"names": ["Acme", "Acme A.S."]}, False),  # its display name does not change that
    # One of them without a legal form.
    ({"name": "Acme SAS", "country": "US"}, {"names": ["Acme"], "country": "NL"}, True),
    ({"name": "Acme SAS", "country": "US", "play": 0}, {"names": ["Acme"], "country": "NL"}, False),
    ({"name": "Acme SAS", "play": 0}, {"names": ["Acme"]}, True),
    ({"name": "Acme SAS", "play": 0, "ads": 9}, {"names": ["Acme"]}, False),
    ({"name": "Acme SAS", "all_ads": 100}, {"names": ["Acme"]}, False),  # mostly other ads: probably another Acme
    ({"name": "Ubisoft", "ads": 7000}, {"names": ["UBI Soft Pvt Ltd"]}, False),  # a French company is no "Pvt"
    ({"name": "Acme", "country": "IN"}, {"names": ["Acme Pvt Ltd"]}, True),
    # Both without one: may be two people.
    ({}, {"names": ["Acme"]}, True),
    ({"play": 0}, {"names": ["Acme"]}, False),
    ({"play": 0, "ads": 100}, {"names": ["Acme"]}, True),
    ({"country": "US"}, {"names": ["Acme"], "country": "TR"}, False),
])
def test_which_studio_a_company_is(a, studio, same):
    assert found([advertiser(**{"video": 0, **a})], studio) == ({ar(1): {1}} if same else {})  # with texts only: not shown when unknown


def test_a_common_name_proves_nothing():
    here, there = advertiser(1), advertiser(2, country="PK")
    few = advertiser(3, country="VN", ads=1, play=0)
    person = {"names": ["Acme"]}
    assert found([here, few], person)[ar(1)] == {1}
    assert found([here, there], person) == {ar(1): set(), ar(2): set()}  # two countries
    assert found([here, there], {**person, "country": "PK"}) == {ar(1): set(), ar(2): {1}}
    assert found([here], person, person) == {ar(1): set()}  # two accounts of one store
    assert found([here], person, {**person, "platform": "android"}) == {ar(1): {1, 2}}


def test_the_accounts_of_a_company_count_together():
    three = [advertiser(n, name=name, ads=4, play=play) for n, name, play in ((7, "Acme SAS", 50), (5, "ACME S.A.S.", 0), (6, "Acme SAS", 0))]
    [(a, ours)] = google_ads.companies(three, [{"id": 1, "platform": "ios", "country": None, "games": 1, "names": ["Acme A.S."], "also": []}], DAY.isoformat())
    assert (a["id"], a["ads"], ours) == (ar(5), 12, {1}) and {x["id"] for x in a["accounts"]} == {ar(5), ar(6), ar(7)}
    # Two people with one name stay two, unless both are the same studio.
    two = [advertiser(1), advertiser(2)]
    assert found(two) == {ar(1): set(), ar(2): set()}
    assert found(two, {"names": ["Acme"]}) == {ar(1): {1}}


@pytest.mark.parametrize("a, shown", [
    ({}, True), ({"video": 40}, False), ({"play": 5}, False), ({"month": 9}, False), ({"all_ads": 50}, False)])
def test_which_unknown_companies_are_shown(a, shown):
    assert (ar(1) in found([advertiser(name="Unknown Ltd", **a)])) == shown


# ------------------------------------------------------------------------------------------ counting
def test_numbers_of_an_advertiser():
    a = records([
        line(1, first=400, last=0, shown=(1_000_000, 1_500_000), tr=(5000, 6000), places={"PLAY": (200_000, 250_000), "YOUTUBE": (700_000, 800_000)}),
        line(2, first=20, last=3, format="IMAGE", regions=("DE",)),
        line(3, first=150, last=10, shown=(10_000_000, OPEN_END), regions=("FR", "IT")),
        line(4, first=200, last=95, shown=(2000, 3000), format="TEXT"),
        line(5, first=45, last=40, regions=("DE",)),
        line(6, topic="Finance"),  # counts for the share of game ads only
    ])[ar(1)]
    assert (a["all_ads"], a["ads"], a["running"], a["month"], a["new"], a["before"]) == (6, 5, 2, 3, 1, 1)
    assert a["views"] == [1_000_000 + 5000 + 10_000_000 + 2000, None]  # one ad has no upper end
    assert a["shown_on"] == {"youtube": 1_400_000, "play": 400_000}  # EEA and Turkey; "0 to 1,000" means nothing
    assert a["formats"] == {"video": 1, "image": 1} and a["countries"] == {"DE": 2, "FR": 1, "TR": 1}  # of the running ones
    assert (a["first"], a["last"]) == (ago(400), ago(0))
    assert a["months"] == {ago(n)[:7]: 1 for n in (200, 150, 45, 20)}  # ads of earlier years are only there when they still ran
    assert [x["id"][-1] for x in a["top"]] == ["1", "2", "3", "4", "5"]  # running first, then by views
    top = a["top"][0]
    assert top["views"] == [1_005_000, 1_506_000] and top["n"] == 3 and set(top["countries"]) == {"DE", "FR", "TR"}
    assert a["top"][2]["views"] == [10_000_000, None] and a["top"][1]["views"] is a["top"][4]["views"] is None  # unknown is not zero


def test_an_advertiser_without_numbers_yet():
    a = records([line(1, first=89, last=0), line(2, first=10, last=0)])[ar(1)]
    assert (a["running"], a["views"], a["shown_on"], a["countries"]) == (2, [0, 0], {}, {"DE": 2, "FR": 2})


def test_the_most_shown_and_the_newest_ads_are_kept():
    rows = [line(i, first=400 - i, last=0, shown=(1000 * (400 - i), 500_000)) for i in range(200)]
    top = records(rows)[ar(1)]["top"]
    ids = {int(x["id"][2:]) for x in top}
    assert ids == set(range(google_ads.TOP_ADS)) | set(range(200 - google_ads.NEW_ADS, 200))
    # the same in parts, as the processes hand them over
    days = google_ads._days(DAY)
    total, games = google_ads.count([], days)
    for i in range(0, 200, 7):
        google_ads._merge(total, games, google_ads.count(rows[i:i + 7], days), days)
    assert games[ar(1).encode()].record(ar(1), 200, days) == records(rows)[ar(1)]


def test_an_unknown_form_stops_the_read():
    with pytest.raises(ValueError, match="unknown form"):
        google_ads.count([b'{"advertiser":"x"}'], google_ads._days(DAY))


# ------------------------------------------------------------------------------------------ Google's files
def listed(n: int, when: datetime, size: int = 10) -> dict:
    return {"name": f"{google_ads.FOLDER}data-{n:012d}.json", "size": str(size), "updated": when.isoformat(), "generation": f"9{n}"}


def test_the_newest_export_without_the_files_of_older_ones(monkeypatch):
    new, old = datetime(2026, 12, 7, 17, 44, tzinfo=timezone.utc), datetime(2025, 10, 15, tzinfo=timezone.utc)
    pages = {None: {"items": [listed(0, new), listed(1, new - timedelta(minutes=20)), {**listed(9, new), "name": "api-data/README.txt"}], "nextPageToken": "p2"},
             "p2": {"items": [listed(2, new), listed(3, old)]}}
    monkeypatch.setattr(google_ads, "fetch", lambda url, source, params: FakeResponse(pages[params.get("pageToken")]))
    written, files = google_ads.export()
    assert written == new and [f["generation"] for f in files] == ["90", "91", "92"]
    pages["p2"]["items"][0] = listed(2, old)  # the export is being written: file 2 is still the old one, file 4 is new
    pages["p2"]["items"].append(listed(4, new))
    with pytest.raises(HttpError, match="not complete"):
        google_ads.export()


class Files(dict):
    """{number: lines of the file, after the errors that its first reads end with}"""


@pytest.fixture
def files(monkeypatch, tmp_path):
    """Google's files for `scan`, with threads instead of processes."""
    content = Files()
    asked = []

    def read(url, source, *, size):
        n = int(url.split("data-")[1].split(".json")[0])
        asked.append((n, url.split("?")[1], size))
        if isinstance(content[n][0], HttpError):
            error = content[n].pop(0)
            yield line(999)  # the connection breaks after some lines: they must not count
            raise error
        yield from content[n]

    when = datetime(2026, 12, 7, 17, 44, tzinfo=timezone.utc)
    monkeypatch.setattr(google_ads, "ProcessPoolExecutor", ThreadPoolExecutor)
    monkeypatch.setattr(google_ads, "BATCH", 2)
    monkeypatch.setattr(google_ads, "export", lambda: (when, [listed(n, when, 100) for n in content]))
    monkeypatch.setattr(google_ads, "lines", read)
    monkeypatch.setattr(google_ads.time, "sleep", lambda s: None)
    content.asked, content.out = asked, tmp_path / "google.jsonl.gz"
    return content


def test_a_read_counts_every_file_once(files):
    files.update({0: [line(1), line(2, by=2, name="Toy Shop", topic="Shopping")], 1: [HttpError("reset"), HttpError("500", 500), line(3), line(4, by=2, name="Toy Shop")],
                  2: [line(5)]})
    meta = google_ads.scan(files.out, workers=2)
    assert (meta["ads"], meta["advertisers"], meta["game_ads"], meta["game_advertisers"]) == (5, 2, 4, 2)
    assert (meta["day"], meta["files"], meta["of_files"]) == ("2026-12-07", 3, 3)
    assert sorted(files.asked) == [(0, "generation=90", 100), *[(1, "generation=91", 100)] * 3, (2, "generation=92", 100)]
    about, rows = google_ads.load(files.out)
    rows = {r["id"]: r for r in rows}
    assert about == meta and rows[ar(1)]["ads"] == 3 and (rows[ar(2)]["ads"], rows[ar(2)]["all_ads"]) == (1, 2)


def test_a_read_fails_when_google_replaces_the_files(files):
    files.update({0: [HttpError("404 gone", 404), line(1)]})
    with pytest.raises(HttpError, match="gone"):
        google_ads.scan(files.out)
    assert len(files.asked) == 1 and not files.out.exists()


def test_lines_of_a_large_file(monkeypatch):
    body = b"\n".join(b"x" * n for n in (3, 1 << 20, 0, 7))

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            assert self.headers["User-Agent"] == config.USER_AGENT
            self.send_response(200 if self.path == "/file" else 404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.path == "/file":
                self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        assert [len(x) for x in scout_http.lines(f"{url}/file", "google_ads", size=len(body))] == [3, 1 << 20, 0, 7]
        with pytest.raises(HttpError, match="bytes"):
            list(scout_http.lines(f"{url}/file", "google_ads", size=len(body) + 1))
        with pytest.raises(HttpError) as e:
            list(scout_http.lines(f"{url}/other", "google_ads"))
        assert e.value.status == 404
    finally:
        server.shutdown()


# ------------------------------------------------------------------------------------------ the job
@pytest.fixture
def google(clean, monkeypatch, tmp_path):
    """A studio with one game on both stores, and a weekly read with its company (two accounts), an unknown company that
    advertises apps and a toy shop."""
    path = tmp_path / "google.jsonl.gz"
    monkeypatch.setattr(config, "GOOGLE_ADS_FILE", str(path))

    def read(rows: list[bytes], day: date = DAY):
        with gzip.open(path, "wt") as f:
            f.write(json.dumps({"day": day.isoformat(), "ads": 1000, "game_ads": len(rows)}) + "\n")
            f.writelines(json.dumps(r) + "\n" for r in records(rows).values())

    play = {"PLAY": (50_000, 60_000)}
    clean.x("DELETE FROM kv WHERE key = 'google_ads'")
    clean.read, clean.rows = read, [
        line(1, by=5, shown=(800_000, 900_000), places=play), line(2, by=5, first=10), line(3, by=3, name="EXAMPLE STUDIO LIMITED", first=40),
        *[line(40 + i, by=8, name="Unknown Games Inc", country="US", first=95, places=play, regions=("IT",)) for i in range(10)],
        *[line(50 + i, by=9, name="Toy Shop GmbH", places=play, format="IMAGE") for i in range(10)]]
    read(clean.rows)
    clean.ios, _ = ingest.upsert_app(ios_record(rating_count=500))
    clean.android, _ = ingest.upsert_app(android_record(rating_count=900, developer={"store_dev_id": "ES", "name": "Example Studio Limited"}))
    db.x("UPDATE apps SET counterpart_id = %s WHERE id = %s", (clean.android, clean.ios))
    db.x("UPDATE apps SET counterpart_id = %s WHERE id = %s", (clean.ios, clean.android))
    db.x("UPDATE developers SET game_count = 1")
    clean.studio = {p: db.val("SELECT developer_id FROM apps WHERE id = %s", (i,)) for p, i in (("ios", clean.ios), ("android", clean.android))}
    return clean


def test_job_matches_companies_with_studios(google):
    res = run_job("google_ads", "test")
    assert (res["status"], res["companies"], res["with_studio"], res["studios"]) == ("ok", 2, 1, 2)
    c = queries.google_company(ar(3))  # the smallest id of the two accounts
    assert (c["name"], c["ads"], c["running"], c["new"], c["new_before"]) == ("Example Studio Ltd", 3, 3, 1, 1)
    assert {a["id"]: a["ads"] for a in c["accounts"]} == {ar(5): 2, ar(3): 1} and c["accounts"][0]["id"] == ar(5)
    assert {x["id"][-1]: x.get("by") for x in c["top"]} == {"1": ar(5), "2": ar(5), "3": None}  # links need the account of the ad
    assert (c["views_min"], c["views_max"]) == (800_000, 900_000) and c["play_views"] == 50_000 and c["countries"] == {"DE": 3, "FR": 3}
    # The iOS account is named "Example Studio": its Android twin has the legal form.
    assert {d["id"] for d in c["studios"]} == set(google.studio.values())
    assert [g["id"] for g in c["games"]] == [google.android]  # one game, the listing with more ratings
    other = queries.google_company(ar(8))
    assert other["studios"] == [] and other["games"] == [] and other["ads"] == 10  # not a studio of ours
    assert queries.google_company(ar(9)) is None


def test_a_studio_is_found_by_its_verified_name_on_google_play(google):
    record = android_record(store_id="com.other.app", bundle_id="com.other.app", developer={"store_dev_id": "OT", "name": "Bright Fun", "extra": {"legal_name": "UNKNOWN GAMES INC"}})
    app, _ = ingest.upsert_app(record)
    db.x("UPDATE developers SET game_count = 1")
    run_job("google_ads", "test")
    assert [c["id"] for c in queries.get_app(app)["google_ads"]] == [ar(8)]


def test_a_new_studio_gets_its_ads_with_the_next_run(google):
    run_job("google_ads", "test")
    app, _ = ingest.upsert_app(ios_record(store_id="6700000088", bundle_id="com.unknown.game", developer={"store_dev_id": "88", "name": "Unknown Games, Inc."}))
    db.x("UPDATE developers SET game_count = 1")
    assert queries.get_app(app)["google_ads"] == []
    run_job("google_ads", "test")
    assert queries.get_app(app)["google_ads"] == [{"id": ar(8), "name": "Unknown Games Inc", "running": 10, "ads": 10, "via": None}]


def test_the_next_weekly_read(google):
    run_job("google_ads", "test")
    run_job("google_ads", "test")  # every hour with the same file
    google.read(google.rows[:2], DAY + timedelta(days=7))
    assert run_job("google_ads", "test")["gone"] == 2
    rows = db.q("SELECT id, day, history FROM google_advertisers")
    assert rows == [{"id": ar(5), "day": DAY + timedelta(days=7), "history": {"2026-12-14": 2}}]  # the other account is gone
    google.read(google.rows[:2], DAY + timedelta(days=14))
    run_job("google_ads", "test")
    assert queries.google_company(ar(5))["history"] == {"2026-12-14": 2, "2026-12-21": 2}
    google.read([])  # a read that found nothing is a broken one
    assert run_job("google_ads", "test")["status"] == "failed" and queries.google_company(ar(5))


def test_without_a_file_the_job_keeps_what_there_is(google, monkeypatch):
    run_job("google_ads", "test")
    for path in ("", "/nonexistent/google.jsonl.gz"):
        monkeypatch.setattr(config, "GOOGLE_ADS_FILE", path)
        assert run_job("google_ads", "test")["status"] == "skipped"
    assert queries.google_companies({})["total"] == 2


# ------------------------------------------------------------------------------------------ what shows it
def test_filters_and_sorts(google):
    run_job("google_ads", "test")
    found = lambda **p: [c["id"] for c in queries.google_companies(p)["items"]]  # noqa: E731
    ours, other = ar(3), ar(8)
    assert found() == found(sort="play") == found(sort="started") == [other, ours] and found(sort="new") == found(sort="growth") == [ours, other]
    assert found(linked="true") == found(q="bolt sort") == found(q="example studio") == found(country="de") == [ours]
    assert found(days="96") == found(country="IT") == found(q="unknown") == [other] and found(q="100%") == []
    res = queries.google_companies({})
    assert res["about"]["day"] == "2026-12-07" and res["items"][1]["countries"] == ["DE", "FR"]


def test_game_and_studio_pages(google):
    assert queries.get_app(google.ios)["google_day"] is None  # Google's files have not been read yet
    run_job("google_ads", "test")
    own = {"id": ar(3), "name": "Example Studio Ltd", "running": 3, "ads": 3, "via": None}
    for page in (queries.get_app(google.ios), queries.get_app(google.android), queries.get_developer(google.studio["ios"])):
        assert page["google_ads"] == [own] and page["google_day"] == "2026-12-07"
    # A partner studio shows the ads of its publisher's own accounts.
    partner, _ = ingest.upsert_app(ios_record(store_id="6700000099", bundle_id="com.partner.game", developer={"store_dev_id": "99", "name": "Partner Studio"}))
    publisher = db.q1("SELECT id, name FROM publishers ORDER BY id LIMIT 1")
    db.x("UPDATE developers SET publisher_id = %s WHERE name = 'Partner Studio'", (publisher["id"],))
    db.x("INSERT INTO publisher_evidence(publisher_id, developer_id, kind, weight) VALUES (%s, %s, 'account_name', 1)", (publisher["id"], google.studio["ios"]))
    assert queries.get_app(partner)["google_ads"] == [{**own, "via": publisher["name"]}]


def test_assistant_tools(google):
    run_job("google_ads", "test")
    res = json.loads(mcp_server.google_advertisers(query="bolt sort"))
    assert [c["id"] for c in res["items"]] == [ar(3)]
    assert json.loads(mcp_server.google_advertiser(ar(3)))["top"][0]["format"] == "video"
    with pytest.raises(ValueError, match="not found"):
        mcp_server.google_advertiser(ar(77))


def test_online_version(google, tmp_path):
    run_job("google_ads", "test")
    static_export.export(tmp_path / "site")
    load = lambda rel: json.loads((tmp_path / "site" / rel).read_text())  # noqa: E731
    same = lambda x: json.loads(static_export.to_json(x))  # noqa: E731
    companies = load("google-ads.json")
    rows = [dict(zip(companies["fields"], r)) for r in companies["rows"]]
    server = same(queries.google_companies({})["items"])
    assert rows == [{**c, "games": [g["id"] for g in c["games"]]} for c in server]
    for c in server:
        assert load(f"google/{c['id'][4:6]}.json")[c["id"]] == {**same(queries.google_company(c["id"])), "games": [g["id"] for g in c["games"]]}
    assert load("meta.json")["google_ads"]["day"] == "2026-12-07"
    game = load(f"app/{google.ios // static_export.APP_SHARD}.json")[str(google.ios)]["detail"]
    studio = load(f"dev/{google.studio['ios'] // static_export.DEV_SHARD}.json")[str(google.studio["ios"])]
    assert game["google_ads"] == studio["google_ads"] == queries.get_app(google.ios)["google_ads"] != []
    assert load("health.json")["integrations"]["google_ads"] == "2026-12-07"


# ------------------------------------------------------------------------------------------ the cloud
ROOT = Path(__file__).parents[1]


def test_the_result_is_stored_encrypted(tmp_path):
    if not shutil.which("openssl"):
        pytest.skip("needs openssl")
    store, work = tmp_path / "release", tmp_path / "work"
    store.mkdir()
    work.mkdir()
    gh = tmp_path / "gh"  # `gh release upload db FILE ...` and `gh release download db --repo R --pattern NAME --dir DIR ...`
    gh.write_text(f'#!/bin/bash\ncase "$2" in upload) cp "$4" "{store}/";; download) cp "{store}/$7" "$9/";; esac\n')
    gh.chmod(0o755)
    plain = tmp_path / "google.jsonl.gz"
    plain.write_bytes(gzip.compress(b'{"name": "Example Studio"}\n'))

    def run(*args, key="a-test-key"):
        return subprocess.run([ROOT / "deploy/cloud/db.sh", *args], capture_output=True, env={
            "PATH": f"{tmp_path}:/usr/bin:/bin", "SCOUT_DB_KEY": key, "GITHUB_REPOSITORY": "o/r", "RUNNER_TEMP": str(work)}).returncode

    assert run("save-google", str(plain)) == 0
    [saved] = store.iterdir()
    assert saved.name == "google-ads.jsonl.gz.enc" and saved.read_bytes().startswith(b"Salted__")
    back = tmp_path / "back.jsonl.gz"
    assert run("fetch-google", str(back)) == 0 and back.read_bytes() == plain.read_bytes()
    back.unlink()
    assert run("fetch-google", str(back), key="wrong") != 0 and not back.exists()
    assert run("save-google", str(gh)) != 0  # not a gzip file
