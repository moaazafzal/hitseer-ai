"""Shared test setup.

Tests never touch the live database or data folder: before `scout` is imported we point it at
`aquascout_test` (dropped and recreated per session) and at a temporary data directory. DB tests are skipped
when no local Postgres is reachable.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
_TMP = Path(tempfile.mkdtemp(prefix="aquascout-test-"))
TEST_DB = os.environ.get("SCOUT_TEST_DATABASE_URL", "postgresql:///aquascout_test")
ADMIN_PASSWORD = "test-admin-password-1"

os.environ.update({
    "SCOUT_DATABASE_URL": TEST_DB,
    "SCOUT_TEST_DATABASE_URL": TEST_DB,
    "SCOUT_DATA_DIR": str(_TMP / "data"),
    "SCOUT_AI_WORKSPACE": str(_TMP / "ai"),
    "SCOUT_ADMIN_USER": "admin",
    "SCOUT_ADMIN_PASSWORD": ADMIN_PASSWORD,
    "SCOUT_AI_PROVIDER": "none",
    "SCOUT_AI_DAILY_DIGEST": "false",
    "SCOUT_MACOS_NOTIFICATIONS": "false",
    "SCOUT_SECRET_KEY": "test-secret-key-not-for-production",
    # The owner's .env must not switch remote access on inside tests.
    "SCOUT_REMOTE_ENABLED": "false", "SCOUT_OPEN_ACCESS": "false",
    "SCOUT_FIREBASE_PROJECT": "",
    "SCOUT_FIREBASE_ACCOUNT": "",
})

# Tables holding collected data; seeds (tags, publishers), users and migrations survive between tests.
DATA_TABLES = (
    "apps, developers, app_snapshots, app_versions, app_events, chart_runs, reviews, app_tag_sources, "
    "publisher_evidence, app_ads_txt, xray_reports, xray_sdks, ad_creatives, ad_searches, google_advertisers, "
    "google_advertiser_studios, lists, list_items, saved_searches, alert_rules, alert_events, ai_runs, ideas, radar_days, "
    "opportunities, job_runs, source_health, discovery_queue"
)


def load_json(name: str):
    return json.loads((FIXTURES / name).read_text())


class FakeResponse:
    def __init__(self, payload=None, text: str | None = None, status_code: int = 200):
        self._payload = payload
        self.text = text if text is not None else json.dumps(payload)
        self.status_code = status_code

    def json(self):
        return self._payload if self._payload is not None else json.loads(self.text)


@pytest.fixture(scope="session")
def database():
    import psycopg

    from scout import db, setup

    name = psycopg.conninfo.conninfo_to_dict(TEST_DB).get("dbname") or ""
    assert name.endswith("_test"), f"refusing to use {name!r} as the test database (name must end in _test)"
    try:
        with psycopg.connect("dbname=postgres", autocommit=True, connect_timeout=3) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    except psycopg.OperationalError as e:
        pytest.skip(f"no local Postgres for DB tests: {e}")
    setup.init(TEST_DB, quiet=True)
    yield db
    db.close()


@pytest.fixture
def clean(database):
    database.x(f"TRUNCATE {DATA_TABLES} RESTART IDENTITY CASCADE")
    database.x("UPDATE developers SET publisher_id = NULL")  # (emptied above; kept for clarity)
    yield database


def ios_record(**over) -> dict:
    """A complete iOS listing like apple._norm_lookup returns."""
    from datetime import date, datetime, timezone

    rec = {
        "platform": "ios", "store_id": "6700000001", "bundle_id": "com.example.boltsort", "title": "Bolt Sort Factory",
        "developer": {"store_dev_id": "1500000001", "name": "Example Studio", "website": "https://example-studio.com"},
        "is_game": True, "genre": "Puzzle", "genre_id": "7012", "genres": ["Games", "Puzzle"], "price": 0.0,
        "currency": "USD", "is_free": True, "released_at": date.today(), "version": "1.0.0",
        "store_updated_at": datetime(2026, 12, 1, 10, tzinfo=timezone.utc), "description": "Unscrew bolts and sort nuts.",
        "rating": 4.5, "rating_count": 100, "screenshots": ["s1", "s2"], "market": "us", "full": True,
        "source": "itunes_lookup",
    }
    rec.update(over)
    return rec


def android_record(**over) -> dict:
    from datetime import date

    rec = {
        "platform": "android", "store_id": "com.example.boltsort", "bundle_id": "com.example.boltsort",
        "title": "Bolt Sort Factory", "developer": {"store_dev_id": "Example+Studio", "name": "Example Studio",
                                                    "email": "support@example-studio.com"},
        "is_game": True, "genre": "Puzzle", "genre_id": "GAME_PUZZLE", "genres": ["Puzzle"], "is_free": True,
        "has_iap": True, "has_ads": True, "released_at": date(2026, 11, 1), "version": "1.0.0",
        "installs_min": 50_000, "installs_exact": 73_210, "installs_label": "50,000+", "icon_url": "icon-a",
        "screenshots": ["a", "b"], "full": True, "source": "play_details",
    }
    rec.update(over)
    return rec
