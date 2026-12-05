"""Live checks against the real stores: one polite request per source. Opt-in: `pytest -m live`.

They prove the parsers still match today's responses and that the robots.txt rules we rely on still hold.
"""
from __future__ import annotations

import pytest

from scout import http
from scout.sources import apple, play, steam

pytestmark = pytest.mark.live


def test_itunes_lookup_live():
    rows = apple.lookup(["1482155847"])  # Royal Match
    assert rows and rows[0]["title"] and rows[0]["is_game"] is True and rows[0]["version"]


def test_itunes_rss_live():
    rows = apple.rss("us", "top_free", limit=10)
    assert len(rows) == 10 and all(r["store_id"] for r in rows)


def test_play_details_live():
    r = play.details("com.dreamgames.royalmatch")
    assert r["is_game"] is True and (r["installs_exact"] or 0) > 1_000_000


def test_play_disallowed_paths_stay_disallowed():
    assert http.robots_allowed("https://play.google.com/store/apps/details?id=com.dreamgames.royalmatch")
    assert not http.robots_allowed("https://play.google.com/store/search?q=puzzle&c=apps")


def test_steam_appdetails_live():
    r = steam.app_details("730")
    assert r and r["title"] and r["is_game"] is True
