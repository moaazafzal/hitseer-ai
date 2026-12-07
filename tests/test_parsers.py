"""Source adapters: parse saved responses (no network)."""
from __future__ import annotations

import json
from datetime import date

import pytest

from conftest import FIXTURES, FakeResponse, load_json
from scout.analysis.countries import country_from_address
from scout.sources import apple, appads, play, steam


# ----------------------------------------------------------------------------------------- Apple
def test_apple_rss_entries(monkeypatch):
    monkeypatch.setattr(apple, "fetch", lambda url, source, **kw: FakeResponse(load_json("apple_rss.json")))
    rows = apple.rss("us", "new_free")
    assert len(rows) == 2
    game, other = rows
    assert game["store_id"] == "6700000001" and game["bundle_id"] == "com.example.boltsort"
    assert game["developer"] == {"store_dev_id": "1500000001", "name": "Example Studio"}
    assert game["is_game"] is True and game["genre_id"] == "7012"
    assert game["is_free"] is True and game["price"] == 0.0
    assert game["released_at"] == date(2026, 12, 1)
    assert game["icon_url"].endswith("100x100.png")  # largest image wins
    assert game["full"] is False  # RSS rows are partial
    assert other["is_game"] is False and other["is_free"] is False
    assert other["released_at"] is None and other["developer"]["store_dev_id"] is None


def test_apple_rss_single_entry_is_a_dict(monkeypatch):
    feed = load_json("apple_rss.json")
    feed["feed"]["entry"] = feed["feed"]["entry"][0]
    monkeypatch.setattr(apple, "fetch", lambda url, source, **kw: FakeResponse(feed))
    assert [r["store_id"] for r in apple.rss("us", "top_free")] == ["6700000001"]


def test_apple_lookup_normalises(monkeypatch):
    calls = []

    def fake(url, source, **kw):
        calls.append(kw["params"])
        return FakeResponse(load_json("apple_lookup.json"))

    monkeypatch.setattr(apple, "fetch", fake)
    rows = apple.lookup(["6700000001"])
    assert len(rows) == 1  # the artist wrapper is ignored
    r = rows[0]
    assert calls[0]["id"] == "6700000001"
    assert r["full"] is True and r["is_game"] is True and r["market"] == "us"
    assert apple.lookup(["6700000001"], "KR")[0]["market"] == "kr"
    assert r["developer"]["store_dev_id"] == "1500000001"
    assert r["developer"]["website"] == "https://www.example-studio.com"
    assert r["size_bytes"] == 187654321
    assert r["store_url"] == "https://apps.apple.com/us/app/bolt-sort-factory/id6700000001"
    assert r["screenshots"] == ["https://example.invalid/s1.png", "https://example.invalid/s2.png", "https://example.invalid/p1.png"]
    assert r["store_updated_at"].isoformat() == "2026-12-03T10:00:00+00:00"
    assert r["rating"] == 4.61 and r["rating_count"] == 1234


def test_apple_lookup_batches_150(monkeypatch):
    seen = []
    monkeypatch.setattr(apple, "fetch", lambda url, source, **kw: seen.append(kw["params"]["id"]) or FakeResponse({"results": []}))
    apple.lookup([str(i) for i in range(320)])
    assert [len(s.split(",")) for s in seen] == [150, 150, 20]


def test_apple_reviews(monkeypatch):
    monkeypatch.setattr(apple, "fetch", lambda url, source, **kw: FakeResponse(load_json("apple_reviews.json")))
    rows = apple.reviews("6700000001")
    assert [r["rating"] for r in rows] == [5, 2]
    assert rows[0]["source_review_id"] == "11111" and rows[0]["version"] == "1.0.2"


def test_apple_page_histogram_iap_similar(monkeypatch):
    html = (FIXTURES / "apple_page.html").read_text()
    monkeypatch.setattr(apple, "fetch", lambda url, source, **kw: FakeResponse(text=html))
    p = apple.page("6700000001")
    # Apple lists 5..1 stars and mixes floats in; we store 1..5 as ints like Play
    assert p["histogram"] == [34, 30, 70, 200, 900]
    assert all(isinstance(x, int) for x in p["histogram"])
    assert [i["name"] for i in p["iap_items"]] == ["Remove Ads", "Coin Pack", "Mega Bundle"]
    assert p["has_iap"] is True
    assert p["info"]["Seller"] == "Example Studio Ltd"
    assert p["info"]["Languages"] == "English, German"
    assert p["similar"] == [{"store_id": "6700000009", "bundle_id": "com.example.other", "title": "Other Sort"}]
    assert p["more_by_developer"][0]["store_id"] == "6700000010"
    assert apple.iap_range(p["iap_items"]) == "1.99 - 19.99"
    # App previews: HLS stream + poster filled from the artwork template; non-https URLs dropped
    assert p["videos"] == [{"url": "https://apptrailers.itunes.apple.com/itunes-assets/Example/v4/00/P0000000001_default.m3u8",
                            "poster": "https://is1-ssl.mzstatic.com/image/thumb/Example/v4/preview.png/400x867bb.jpg",
                            "device": "phone"}]


def test_apple_page_videos_unknown_without_media_shelf():
    assert apple._videos({"information": {}}) is None
    assert apple._videos({"product_media_phone_": {"items": [{"screenshot": {}}]}}) == []


def test_apple_page_without_server_data_is_not_found(monkeypatch):
    from scout.http import NotFound

    monkeypatch.setattr(apple, "fetch", lambda url, source, **kw: FakeResponse(text="<html></html>"))
    with pytest.raises(NotFound):
        apple.page("1")


def test_iap_range_edge_cases():
    assert apple.iap_range([]) is None
    assert apple.iap_range([{"price": "Free"}]) is None
    assert apple.iap_range([{"price": "$4.99"}, {"price": "$4.99"}]) == "4.99"
    assert apple.iap_range([{"price": "1,099.00 kr"}, {"price": "9.00 kr"}]) == "9.00 - 1099.00"


# ----------------------------------------------------------------------------------------- Play
def test_play_dates_and_package_links():
    assert play._date("Dec 3, 2026") == date(2026, 12, 3)
    assert play._date("3 Dec 2026") == date(2026, 12, 3)
    assert play._date("December 3, 2026") == date(2026, 12, 3)
    assert play._date("soon") is None and play._date(None) is None
    html = ('<a href="/store/apps/details?id=com.a.one">x</a><a href="/store/apps/details?id=com.b.two&hl=en">'
            '<a href="/store/apps/details?id=com.a.one">dup</a><a href="/store/apps/details?id=self.app">')
    assert play.packages_in(html, exclude="self.app") == ["com.a.one", "com.b.two"]


def test_play_studio_pages_are_asked_for_by_their_real_name(monkeypatch):
    """The id is kept as it stands in Play's link; sent like that it was encoded twice and Play answered 404."""
    asked = []
    monkeypatch.setattr(play, "fetch", lambda url, source, **kw: asked.append((url, kw["params"]["id"])) or FakeResponse(text=""))
    for dev_id in ("The+Pok%C3%A9mon+Company", "Crossword+%26+Sudoku+Games+LTD", "Example+Studio", "5700313618786177705"):
        play.developer(dev_id)
    assert [name for _, name in asked] == ["The Pokémon Company", "Crossword & Sudoku Games LTD", "Example Studio", "5700313618786177705"]
    assert [url.rsplit("/", 1)[-1] for url, _ in asked] == ["developer", "developer", "developer", "dev"]


def test_play_details_maps_parse_dom(monkeypatch):
    fake_dom = {
        "title": "Bolt Sort Factory", "genreId": "GAME_PUZZLE", "genre": "Puzzle",
        "categories": [{"name": "Puzzle"}, {"name": "Casual"}, {"name": "Stylized"}],
        "updated": 1764756000, "version": "Varies with device", "developerId": "Example+Studio",
        "developer": "Example Studio", "developerEmail": "s@example-studio.com", "developerAddress": "1 Main St\nBerlin\nGermany",
        "developerLegalName": "BOLT ENTERTAINMENT LTD",
        "free": True, "price": 0, "currency": "USD", "offersIAP": True, "containsAds": True, "inAppProductPrice": "$0.99 - $9.99",
        "released": "Nov 1, 2026", "score": 4.4, "ratings": 1000, "reviews": 50, "histogram": [10, 0, 20, 70, 900],
        "minInstalls": 50000, "realInstalls": 73210, "installs": "50,000+", "screenshots": ["s"] * 20,
    }
    monkeypatch.setattr(play, "parse_dom", lambda dom, app_id, url: fake_dom)
    html = '<a href="/store/apps/dev?id=123456789">dev</a><a href="/store/apps/details?id=com.other.game">x</a>'
    monkeypatch.setattr(play, "fetch", lambda url, source, **kw: FakeResponse(text=html))
    r = play.details("com.example.boltsort")
    assert r["is_game"] is True and r["genre_id"] == "GAME_PUZZLE"
    assert r["store_tags"] == ["Casual", "Stylized"]  # genre chip itself removed
    assert r["version"] is None  # "Varies with device" is not a version
    assert r["developer"]["extra"] == {"numeric_id": "123456789", "legal_name": "BOLT ENTERTAINMENT LTD"}
    assert r["installs_exact"] == 73210 and r["installs_min"] == 50000
    assert r["histogram"] == [10, 0, 20, 70, 900]
    assert len(r["screenshots"]) == 12
    assert r["related"] == ["com.other.game"]
    assert r["released_at"] == date(2026, 11, 1)


@pytest.mark.parametrize("name, kept", [("Supercell Oy", "Supercell Oy"), ("Erika Mustermann", None), (None, None)])
def test_play_verified_name_of_companies_only(monkeypatch, name, kept):
    data = [None, [None, None, [None] * 70]]
    data[1][2][0], data[1][2][69] = ["Bolt Sort Factory"], [None, ["s@example-studio.com"], None, None, [name, ["s@example-studio.com"], ["1 Main St"], "+10000000"]]
    html = f"<script>AF_initDataCallback({{key: 'ds:5', hash: '1', data:{json.dumps(data)}, sideChannel: {{}}}});</script>"
    monkeypatch.setattr(play, "fetch", lambda url, source, **kw: FakeResponse(text=html))
    r = play.details("com.example.boltsort")
    assert r["title"] == "Bolt Sort Factory" and r["developer"]["address"] == "1 Main St"
    assert r["developer"]["extra"].get("legal_name") == kept and "+10000000" not in str(r)  # no phone numbers


def test_play_details_unparsed_page_raises(monkeypatch):
    monkeypatch.setattr(play, "parse_dom", lambda dom, app_id, url: {})
    monkeypatch.setattr(play, "fetch", lambda url, source, **kw: FakeResponse(text="<html></html>"))
    with pytest.raises(ValueError):
        play.details("com.example.missing")


def test_play_empty_histogram_is_none(monkeypatch):
    monkeypatch.setattr(play, "parse_dom", lambda dom, app_id, url: {"title": "x", "histogram": [0, 0, 0, 0, 0]})
    monkeypatch.setattr(play, "fetch", lambda url, source, **kw: FakeResponse(text=""))
    assert play.details("a.b")["histogram"] is None


# ------------------------------------------------------------------------------------- app-ads.txt
def test_appads_parse():
    lines, variables = appads.parse((FIXTURES / "app-ads.txt").read_text())
    assert lines == [
        {"system": "google.com", "account": "pub-1111111111111111", "rel": "DIRECT"},
        {"system": "applovin.com", "account": "abcdefabcdef", "rel": "DIRECT"},
        {"system": "unity.com", "account": "1234567", "rel": "RESELLER"},
    ]
    assert variables == {"CONTACT": ["ads@example-studio.com"], "OWNERDOMAIN": ["example-studio.com"],
                         "MANAGERDOMAIN": ["voodoo.io"]}


@pytest.mark.parametrize("url,domain,root", [
    ("https://www.Example-Studio.com/privacy", "example-studio.com", "example-studio.com"),
    ("games.studio.co.uk", "games.studio.co.uk", "studio.co.uk"),
    ("http://a.b.example.com:8080/x", "a.b.example.com", "example.com"),
    (None, None, None),
])
def test_domains(url, domain, root):
    assert appads.domain_of(url) == domain
    assert appads.root_domain(domain) == root


# ------------------------------------------------------------------------------------------ Steam
def test_steam_app_details(monkeypatch):
    monkeypatch.setattr(steam, "fetch", lambda url, source, **kw: FakeResponse(load_json("steam_appdetails.json")))
    r = steam.app_details("4000001")
    assert r["title"] == "Example Rogue" and r["is_game"] is True
    assert r["price"] == 14.99 and r["currency"] == "USD" and r["is_free"] is False
    assert r["released_at"] == date(2026, 12, 3)
    assert r["genres"] == ["Action", "Indie"] and r["store_tags"] == ["Single-player"]
    assert r["video_url"].endswith("m.mp4")
    assert r["rating_count"] == 321
    assert r["extra"]["publishers"] == ["Example Pub"] and r["extra"]["dlc_count"] == 2
    assert steam.app_details("4000002") is None  # success: false


def test_steam_weekly_top_sellers_keeps_games_only(monkeypatch):
    seen = {}

    def fake(url, source, **kw):
        seen.update(kw.get("params") or {})
        return FakeResponse(load_json("steam_weekly_top_sellers.json"))

    monkeypatch.setattr(steam, "fetch", fake)
    rows = steam.weekly_top_sellers("us")
    # Real response, trimmed: rank 2 is the Steam Deck (hardware), rank 12 a DLC.
    assert [(r["appid"], r["rank"], r["store_rank"]) for r in rows] == [("2272360", 1, 1), ("1091500", 2, 3)]
    assert '"country_code":"US"' in seen["input_json"]


@pytest.mark.parametrize("text,expected", [
    ("1,000,000 .. 2,000,000", (1_000_000, 2_000_000)),
    ("0 .. 20,000", (0, 20_000)),
    ("", (None, None)),
    (None, (None, None)),
    ("unknown", (None, None)),
])
def test_steamspy_owners_range(text, expected):
    assert steam.owners_range(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("3 Dec, 2026", date(2026, 12, 3)),
    ("Dec 3, 2026", date(2026, 12, 3)),
    ("Dec 2026", date(2026, 12, 1)),
    ("Coming soon", None),
])
def test_steam_release_dates(text, expected):
    assert steam._parse_release(text) == expected


# -------------------------------------------------------------------------------------- countries
@pytest.mark.parametrize("address,cc", [
    ("Rue de Rivoli 1\n75001 Paris\nFrance", "FR"),
    ("Example Ltd, 10 High St, London, United Kingdom", "GB"),
    ("1 Infinite Loop, Cupertino, CA 95014", "US"),
    ("대한민국 13557 경기도 성남시\n분당구 느티로 2", "KR"),
    ("中国\n福建省厦门市\n邮政编码: 361000", "CN"),
    ("여수울로 51번길\n중원구, 성남시, 경기도 13434\nSouth Korea", "KR"),
    ("Bosnia & Herzegovina", "BA"),
    ("Somewhere without a country", None),
    (None, None),
])
def test_country_from_address(address, cc):
    assert country_from_address(address) == cc
