"""Pure logic: target parsing, rule tags, X-Ray helpers, polite HTTP client (mock transport)."""
from __future__ import annotations

import httpx
import pytest

from scout import http, tracking, xray
from scout.analysis import tags


# ------------------------------------------------------------------------------------- tracking
@pytest.mark.parametrize("text,expected", [
    ("https://apps.apple.com/us/app/royal-match/id1482155847", ("ios", "1482155847")),
    ("https://apps.apple.com/gb/app/id1482155847?platform=iphone", ("ios", "1482155847")),
    ("https://play.google.com/store/apps/details?id=com.dreamgames.royalmatch&hl=en", ("android", "com.dreamgames.royalmatch")),
    ("https://store.steampowered.com/app/730/CounterStrike_2/", ("steam", "730")),
    ("ios:1482155847", ("ios", "1482155847")),
    ("Android: com.example.game ", ("android", "com.example.game")),
    ("steam:730", ("steam", "730")),
    ("id1482155847", ("ios", "1482155847")),
    ("1482155847", ("ios", "1482155847")),
    ("com.example.game", ("android", "com.example.game")),
])
def test_parse_target(text, expected):
    assert tracking.parse_target(text) == expected


@pytest.mark.parametrize("text", ["https://example.com/app/1", "royal match", "12345", "https://play.google.com/store/games"])
def test_parse_target_rejects(text):
    with pytest.raises(ValueError):
        tracking.parse_target(text)


# ------------------------------------------------------------------------------------------ tags
def _tags(**app):
    return [t for t, _ in tags.tags_for(app)]


def test_rule_tags_title_and_store_tags():
    assert "screw_bolt" in _tags(title="Screw Jam Master", is_game=True)
    assert "water_sort" in _tags(title="Water Sort Puzzle") and "sorting" in _tags(title="Water Sort Puzzle")
    assert "bus_jam" in _tags(title="Bus Out", store_tags=["Puzzle"])
    assert "theme_space" in _tags(title="Galaxy Defender")


def test_description_only_counts_for_specific_patterns():
    desc = "Relax with a cozy puzzle where you sort colorful items. Pour water and stack things."
    found = _tags(title="Calm Life", description=desc)
    assert "sorting" in found          # desc=True pattern
    assert "water_sort" not in found   # desc=False: description alone is not enough
    assert "stacking" not in found


def test_brain_teaser_ignores_character_names():
    assert "brain_teaser" not in _tags(title="Subway Surfers", summary="Help Jake, Tricky & Fresh escape from the Inspector!")
    assert "brain_teaser" in _tags(title="Tricky Mind Blow")
    assert "brain_teaser" in _tags(title="Brain Out", summary="Solve tricky puzzles")


def test_strategy_tag_needs_war_phrases_in_descriptions():
    candy = "Match candies, conquer jelly, toffees and jam. Glowing bonus creatures are worth 4x points."
    found = _tags(title="Candy Crush Saga", genre="Puzzle", description=candy, has_ads=False, has_iap=True)
    assert "strategy_4x" not in found and "midcore" not in found
    assert "strategy_4x" not in _tags(title="Turbo Racer", summary="Conquer the tracks at 4x speed!")
    assert "strategy_4x" in _tags(title="Hexarch", description="Hexarch is a complete 4X strategy game for iPhone.")
    assert "strategy_4x" in _tags(title="Age of Lords", description="Build cities and conquer the world with friends.")
    assert "strategy_4x" in _tags(title="Million Lords: World Conquest")


def test_business_heuristics():
    assert "hybrid_casual" in _tags(title="Hexa Sort", has_ads=True, has_iap=True, is_game=True)
    assert "hyper_casual" in _tags(title="Hexa Sort", has_ads=True, has_iap=False, is_game=True)
    assert not {"hybrid_casual", "hyper_casual"} & set(_tags(title="Hexa Sort", has_ads=True, has_iap=True, is_game=False))
    assert "midcore" not in _tags(title="Hexa Sort", has_ads=True, has_iap=True)


def test_mechanic_tags_filter():
    assert tags.mechanic_tags(["sorting", "theme_space", "hybrid_casual", "puzzle", "unknown"]) == ["sorting"]


def test_tag_patterns_compile_and_slugs_unique():
    slugs = [t.slug for t in tags.TAGS]
    assert len(slugs) == len(set(slugs))
    assert all(t.kind in ("mechanic", "theme", "business") for t in tags.TAGS)


# ------------------------------------------------------------------------------------------ X-Ray
@pytest.mark.parametrize("sdk,cat", [
    ("AppLovin MAX", "mediation"), ("Google AdMob", "ads"), ("Unity Ads", "ads"), ("Voodoo TinySauce", "publisher"),
    ("Adjust", "attribution"), ("Firebase Analytics", "analytics"), ("Firebase Crashlytics", "crash"),
    ("Firebase Remote Config", "backend"), ("Google Play Billing", "payments"), ("DOTween", "engine_lib"),
    ("Something Unknown", "other"),
])
def test_xray_category(sdk, cat):
    assert xray.category(sdk) == cat


def test_xray_keys_from_manifest_meta():
    keys = xray._keys({
        "com.google.android.gms.ads.APPLICATION_ID": "ca-app-pub-1111111111111111~2222222222",
        "applovin.sdk.key": "KEY123",
        "AppLovinSdkKey": "@string/applovin",  # resource reference: not a key
        "com.facebook.sdk.ApplicationId": "fb999000111",
    })
    assert keys == {"admob_app_id": "ca-app-pub-1111111111111111~2222222222", "admob_publisher": "pub-1111111111111111",
                    "applovin_sdk_key": "KEY123", "facebook_app_id": "999000111"}
    assert xray._keys({"com.facebook.sdk.ApplicationId": "@string/facebook_app_id"}) == {}


# --------------------------------------------------------------------------------- polite HTTP
@pytest.fixture
def mock_http(monkeypatch):
    """Route scout.http through a MockTransport; no sleeping; fresh robots/breaker state."""
    routes: dict[str, httpx.Response] = {}
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        for prefix, resp in routes.items():
            if url.startswith(prefix):
                return resp
        return httpx.Response(404)

    monkeypatch.setattr(http, "_client", httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(http.time, "sleep", lambda s: None)
    for name in ("_robots", "_open_until", "_fail_counts", "_last_call"):
        monkeypatch.setattr(http, name, {})
    reports = []
    monkeypatch.setattr(http, "health_hook", lambda *a: reports.append(a))
    return routes, calls, reports


def test_fetch_obeys_robots(mock_http):
    routes, calls, reports = mock_http
    routes["https://apps.apple.com/robots.txt"] = httpx.Response(200, text="User-agent: *\nDisallow: /private/\n")
    routes["https://apps.apple.com/us/app/"] = httpx.Response(200, text="ok")
    assert http.fetch("https://apps.apple.com/us/app/id1", "apple_web").text == "ok"
    with pytest.raises(http.Blocked):
        http.fetch("https://apps.apple.com/private/x", "apple_web")
    assert not any("/private/" in c for c in calls)  # never requested
    assert reports[-1][3] is True  # counted as a robots block


def test_fetch_404_and_4xx(mock_http):
    routes, calls, reports = mock_http
    routes["https://itunes.apple.com/gone"] = httpx.Response(404)
    routes["https://itunes.apple.com/forbidden"] = httpx.Response(403)
    with pytest.raises(http.NotFound):
        http.fetch("https://itunes.apple.com/gone", "itunes_api")
    assert http.fetch("https://itunes.apple.com/gone", "itunes_api", allow_404=True).status_code == 404
    with pytest.raises(http.HttpError) as e:
        http.fetch("https://itunes.apple.com/forbidden", "itunes_api")
    assert e.value.status == 403


def test_fetch_retries_then_gives_up(mock_http):
    routes, calls, reports = mock_http
    routes["https://itunes.apple.com/busy"] = httpx.Response(503)
    with pytest.raises(http.HttpError):
        http.fetch("https://itunes.apple.com/busy", "itunes_api")
    assert len(calls) == http.SOURCES["itunes_api"].retries + 1


def test_per_host_breaker_isolates_hosts(mock_http):
    routes, calls, reports = mock_http
    routes["https://dead.example/robots.txt"] = httpx.Response(404)
    routes["https://dead.example/app-ads.txt"] = httpx.Response(500)
    routes["https://alive.example/robots.txt"] = httpx.Response(404)
    routes["https://alive.example/app-ads.txt"] = httpx.Response(200, text="google.com, pub-1, DIRECT")
    for _ in range(5):
        with pytest.raises(http.HttpError):
            http.fetch("https://dead.example/app-ads.txt", "app_ads_txt")
    with pytest.raises(http.Blocked):  # this host is paused...
        http.fetch("https://dead.example/app-ads.txt", "app_ads_txt")
    # ...but the source as a whole keeps working for other hosts
    assert http.fetch("https://alive.example/app-ads.txt", "app_ads_txt").status_code == 200


def test_user_agent_is_generic():
    from scout import config

    assert "@" not in config.USER_AGENT  # no personal contact details sent to stores
    assert http.client().headers["User-Agent"] == config.USER_AGENT


# ------------------------------------------------------------------------------------------ ads
def test_media_expiry_read_from_signed_links():
    from datetime import datetime, timezone

    from scout.sources import ads
    fb = "https://video.xx.fbcdn.net/v/t42/abc.mp4?_nc_cat=1&oe=68B2C5F1&_nc_sid=2"
    assert ads.media_expiry(fb) == datetime.fromtimestamp(0x68B2C5F1, timezone.utc)
    assert ads.media_expiry("https://p16-sign.tiktokcdn.com/x.jpeg?x-expires=1787580257&x-signature=a").year == 2026
    assert ads.media_expiry("https://library.tiktok.com/api/v1/cdn/1787580257/video/aHR0cA==/1?a=1").year == 2026
    assert ads.media_expiry("https://rr2---sn.googlevideo.com/videoplayback?expire=1787361155&ei=x").year == 2026
    assert ads.media_expiry("https://tpc.googlesyndication.com/simgad/2902790435449131149") is None
    ad = ads.with_media_status({"media_url": fb, "thumb_url": None})
    assert ad["media_expired"] is True and ad["media_expires_at"].startswith("2025-")
    assert ads.with_media_status({"media_url": None, "thumb_url": None})["media_expired"] is False


def test_meta_creative_never_keeps_the_access_token():
    from scout.sources import ads
    cr = ads.meta_to_creative({"id": "123", "page_name": "Studio",
                               "ad_snapshot_url": "https://www.facebook.com/ads/archive/render_ad/?id=123&access_token=SECRET"})
    assert "SECRET" not in repr(cr)
    assert cr["view_url"] == "https://www.facebook.com/ads/library/?id=123" and cr["landing_url"] is None


def test_adscope_creative_keeps_library_page_separate_from_landing():
    from scout.sources import ads
    cr = ads.adscope_to_creative({"ad_id": "a1", "platform": "tiktok", "landing_url": None,
                                  "source_url": "https://library.tiktok.com/ads?region=all&ad_id=1"})
    assert cr["view_url"].startswith("https://library.tiktok.com/") and cr["landing_url"] is None
