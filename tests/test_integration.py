"""X-Ray report parsing, the MCP tools and the REST API, against the test database."""
from __future__ import annotations

import io
import json

import pytest

from conftest import ADMIN_PASSWORD, FIXTURES, android_record, ios_record
from scout import db, ingest, mcp_server, xray
from scout.analysis import publishers


# ------------------------------------------------------------------------------------------ X-Ray
def test_xray_queue_validates_targets(clean, tmp_path):
    with pytest.raises(ValueError):
        xray.queue(str(tmp_path / "missing.apk"))
    (tmp_path / "notes.txt").write_text("x")
    with pytest.raises(ValueError):
        xray.queue(str(tmp_path / "notes.txt"))  # not a build
    with pytest.raises(ValueError):
        xray.queue(str(tmp_path))  # folder without APKs
    with pytest.raises(ValueError):
        xray.queue("not a package", "apkpure")
    with pytest.raises(ValueError):
        xray.queue("com.example.game", "ftp")
    (tmp_path / "game.apk").write_bytes(b"PK")
    rid = xray.queue(str(tmp_path / "game.apk"))
    assert db.q1("SELECT status, mode, input_source FROM xray_reports WHERE id=%s", (rid,)) == {
        "status": "queued", "mode": "xray", "input_source": "path"}
    assert xray.next_queued() == rid


def test_xray_parse_report_and_publisher_link(clean, monkeypatch):
    app_id, _ = ingest.upsert_app(android_record())
    monkeypatch.setattr(xray, "_link_app", lambda pkg: db.val("SELECT id FROM apps WHERE platform='android' AND store_id=%s", (pkg,)))
    rid = db.val("""INSERT INTO xray_reports(input_source, input_ref, status, mode) VALUES ('path', %s, 'running', 'xray')
                    RETURNING id""", (str(FIXTURES / "xray"),))
    info = xray._parse(rid, FIXTURES / "xray", "xray")
    assert info == {"package": "com.example.boltsort", "app_id": app_id, "engine": "Unity", "sdks": 6}
    r = db.q1("SELECT * FROM xray_reports WHERE id=%s", (rid,))
    assert r["engine_version"] == "6000.0.40f1" and r["scripting_backend"] == "IL2CPP"
    assert r["version_name"] == "1.0.2" and r["abis"] == ["arm64-v8a", "armeabi-v7a"]
    assert r["keys"]["admob_publisher"] == "pub-1111111111111111" and r["keys"]["applovin_sdk_key"] == "TESTKEY123"
    assert r["summary"]["billing_library"] == "7.1.1"
    sdks = {s["sdk"]: s["category"] for s in db.q("SELECT sdk, category FROM xray_sdks WHERE report_id=%s", (rid,))}
    assert sdks == {"AppLovin MAX": "mediation", "Google AdMob": "ads", "Firebase Analytics": "analytics",
                    "Adjust": "attribution", "DOTween": "engine_lib", "Voodoo TinySauce": "publisher"}
    # the publisher SDK is strong evidence on its own (0.9)
    publishers.detect_sdk_evidence()
    publishers.resolve()
    dev = db.q1("SELECT d.publisher_id, d.publisher_score FROM apps a JOIN developers d ON d.id=a.developer_id WHERE a.id=%s", (app_id,))
    assert dev["publisher_id"] == db.val("SELECT id FROM publishers WHERE slug='voodoo'")
    # parsing twice replaces the SDK rows instead of duplicating them
    xray._parse(rid, FIXTURES / "xray", "xray")
    assert db.val("SELECT count(*) FROM xray_sdks WHERE report_id=%s", (rid,)) == 6


def test_xray_without_extractor_fails_cleanly(clean, monkeypatch, tmp_path):
    from scout import config

    (tmp_path / "game.apk").write_bytes(b"PK")
    rid = xray.queue(str(tmp_path / "game.apk"))
    monkeypatch.setattr(config, "EXTRACTOR_DIR", tmp_path / "no-extractor")
    res = xray.run(rid)
    assert res["status"] == "failed"
    assert "extractor not installed" in db.val("SELECT error FROM xray_reports WHERE id=%s", (rid,))


# --------------------------------------------------------------------------------------------- MCP
@pytest.fixture
def mcp_data(clean):
    ios_id, _ = ingest.upsert_app(ios_record())
    and_id, _ = ingest.upsert_app(android_record())
    steam_id, _ = ingest.upsert_app({"platform": "steam", "store_id": "730", "title": "Steam Game", "is_game": True,
                                     "developer": {"store_dev_id": "Dev", "name": "Dev"}, "full": True, "source": "steam_appdetails"})
    return {"ios": ios_id, "android": and_id, "steam": steam_id}


def test_mcp_resolve_app_references(mcp_data):
    m = mcp_data
    assert mcp_server._resolve(str(m["ios"])) == m["ios"]
    assert mcp_server._resolve("ios:6700000001") == m["ios"]
    assert mcp_server._resolve("android:com.example.boltsort") == m["android"]
    assert mcp_server._resolve("steam:730") == m["steam"]
    assert mcp_server._resolve("6700000001") == m["ios"]
    assert mcp_server._resolve("com.example.boltsort") == m["android"]  # bare package prefers Android
    assert mcp_server._resolve("bolt sort factory") in (m["ios"], m["android"])
    assert mcp_server._resolve("nothing like this") is None
    with pytest.raises(ValueError):
        mcp_server._need_app("nothing like this")


def test_mcp_tools_return_json(mcp_data):
    res = json.loads(mcp_server.search_apps(query="bolt"))
    assert res["total"] == 2
    app = json.loads(mcp_server.get_app("ios:6700000001"))
    assert app["title"] == "Bolt Sort Factory"
    cov = json.loads(mcp_server.data_coverage())
    assert "google_play_top_charts" in cov["not_available"]
    assert json.loads(mcp_server.list_tags())


def test_run_sql_is_read_only(mcp_data):
    rows = json.loads(mcp_server.run_sql("SELECT platform, count(*) AS n FROM apps GROUP BY 1 ORDER BY 1"))["rows"]
    assert rows == [{"platform": "android", "n": 1}, {"platform": "ios", "n": 1}, {"platform": "steam", "n": 1}]
    like = json.loads(mcp_server.run_sql("SELECT title FROM apps WHERE title LIKE '%Sort%' ORDER BY id"))["rows"]
    assert len(like) == 2  # literal % signs work
    import psycopg

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        mcp_server.run_sql("SELECT * FROM users")  # accounts are not readable
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        mcp_server.run_sql("SELECT * FROM api_keys")
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        mcp_server.run_sql("DELETE FROM apps")
    with pytest.raises(ValueError):
        mcp_server.run_sql("SET statement_timeout = 0; SELECT 1")  # one statement only
    assert db.val("SELECT count(*) FROM apps") == 3
    truncated = json.loads(mcp_server.run_sql("SELECT generate_series(1, 10) AS n", max_rows=3))
    assert len(truncated["rows"]) == 3 and truncated["truncated"] is True


# --------------------------------------------------------------------------------------------- API
@pytest.fixture(scope="module")
def api(database):
    from fastapi.testclient import TestClient

    from scout.api.main import app

    with TestClient(app) as client:
        yield client


def login(api_client, username="admin", password=ADMIN_PASSWORD) -> dict:
    r = api_client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"X-CSRF-Token": r.json()["csrf"]}


@pytest.fixture
def admin_client(api, clean):
    api.cookies.clear()
    return api, login(api)


def new_client():
    from fastapi.testclient import TestClient

    from scout.api.main import app
    return TestClient(app)


def test_api_needs_login(api):
    api.cookies.clear()
    assert api.get("/api/healthz").json() == {"ok": True}
    assert api.get("/api/overview").status_code == 401
    assert api.get("/api/apps", headers={"X-API-Key": "sk_scout_wrong"}).status_code == 401
    assert api.post("/api/auth/login", json={"username": "admin", "password": "wrong-password"}).status_code == 401
    assert api.post("/api/auth/login", json={"username": "nobody", "password": "wrong-password"}).status_code == 401
    assert api.get("/api/nope").status_code == 404  # unknown API routes are not swallowed by the SPA


def test_csrf_required_for_session_writes(admin_client):
    api, csrf = admin_client
    assert api.get("/api/auth/me").json()["role"] == "admin"
    assert api.post("/api/lists", json={"name": "No token"}).status_code == 403
    assert api.post("/api/lists", json={"name": "With token"}, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert api.post("/api/lists", json={"name": "With token"}, headers=csrf).status_code == 200


def test_roles(admin_client):
    api, csrf = admin_client
    assert api.post("/api/admin/users", json={"username": "vic", "password": "viewer-pass-1", "role": "viewer"}, headers=csrf).status_code == 200
    assert api.post("/api/admin/users", json={"username": "mia", "password": "member-pass-1", "role": "member"}, headers=csrf).status_code == 200
    dup = api.post("/api/admin/users", json={"username": "mia", "password": "member-pass-1"}, headers=csrf)
    assert dup.status_code == 400 and "exists" in dup.json()["detail"]
    assert api.post("/api/admin/users", json={"username": "x1", "password": "short"}, headers=csrf).status_code == 422
    assert api.post("/api/admin/users", json={"username": "x2", "password": "long-enough-1", "role": "god"}, headers=csrf).status_code == 400
    with new_client() as viewer:
        h = login(viewer, "vic", "viewer-pass-1")
        assert viewer.get("/api/apps").status_code == 200
        assert viewer.post("/api/lists", json={"name": "v"}, headers=h).status_code == 403
        assert viewer.post("/api/ai/ask", json={"question": "hi"}, headers=h).status_code == 403
    with new_client() as member:
        h = login(member, "mia", "member-pass-1")
        assert member.post("/api/lists", json={"name": "m"}, headers=h).status_code == 200
        assert member.post("/api/admin/jobs/apple_charts/run", headers=h).status_code == 403
        assert member.get("/api/admin/users").status_code == 403
        # a member cannot open someone else's list
        other = api.post("/api/lists", json={"name": "admin only"}, headers=csrf).json()["id"]
        assert member.get(f"/api/lists/{other}").status_code == 404
    db.x("DELETE FROM users WHERE username IN ('vic', 'mia')")


def test_api_keys(admin_client):
    api, csrf = admin_client
    key = api.post("/api/keys", json={"name": "script"}, headers=csrf).json()["key"]
    assert key.startswith("sk_scout_")
    with new_client() as script:
        assert script.get("/api/apps", headers={"X-API-Key": key}).status_code == 200
        assert script.post("/api/lists", json={"name": "from script"}, headers={"X-API-Key": key}).status_code == 200  # no CSRF for keys
        kid = api.get("/api/keys").json()[0]["id"]
        api.delete(f"/api/keys/{kid}", headers=csrf)
        assert script.get("/api/apps", headers={"X-API-Key": key}).status_code == 401
    assert "password_hash" not in str(db.q("SELECT * FROM api_keys"))


def test_read_endpoints_with_data(admin_client):
    api, csrf = admin_client
    ios_id, _ = ingest.upsert_app(ios_record())
    and_id, _ = ingest.upsert_app(android_record())
    ingest.record_chart("ios", "us", "top_free", "6014", [ios_id], "itunes_rss")
    paths = [
        "/api/overview", "/api/apps", "/api/apps?platform=ios&tags=sorting", f"/api/apps/{ios_id}",
        f"/api/apps/{ios_id}/history", f"/api/apps/{ios_id}/timeline", f"/api/apps/{ios_id}/reviews", f"/api/apps/{ios_id}/similar",
        "/api/apps/by-key/android/com.example.boltsort", "/api/search?q=bolt", f"/api/compare?ids={ios_id},{and_id}",
        "/api/developers", "/api/publishers", "/api/publishers/voodoo", "/api/transfers", "/api/charts/options",
        "/api/charts?country=us&chart=top_free&category=6014", "/api/charts/movers", "/api/charts/movers?hours=6", "/api/charts/installs", "/api/feeds/new", "/api/feeds/new?days=upcoming",
        "/api/feeds/events?kinds=version_update", "/api/radar", "/api/pulse", "/api/opportunities", "/api/catalog",
        "/api/steam", "/api/showcase", "/api/ads", "/api/xray", "/api/lists", "/api/saved-searches", "/api/alerts/rules",
        "/api/alerts/events", "/api/ai/status", "/api/ai/ideas", "/api/ai/runs", "/api/admin/health",
        "/api/admin/settings", "/api/sources", "/api/keys", "/api/admin/users",
    ]
    bad = {p: api.get(p).status_code for p in paths}
    assert {p: s for p, s in bad.items() if s != 200} == {}
    assert api.get(f"/api/apps/{ios_id}").json()["title"] == "Bolt Sort Factory"
    assert api.get("/api/apps/999999").status_code == 404
    assert api.get("/api/ai/status").json()["provider"] == "none"
    ask = api.post("/api/ai/ask", json={"question": "Top puzzle games?"}, headers=csrf).json()
    assert ask["status"] == "unavailable"  # AI off in tests: recorded, not raised


def test_exports(admin_client):
    api, _ = admin_client
    ingest.upsert_app(ios_record())
    ingest.upsert_app(android_record())
    r = api.get("/api/apps?format=csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    lines = r.text.strip().splitlines()
    assert "title" in lines[0] and len(lines) == 3
    r = api.get("/api/apps?format=xlsx")
    from openpyxl import load_workbook

    ws = load_workbook(io.BytesIO(r.content)).active
    assert ws.max_row == 3
    assert api.get("/api/developers?format=csv").status_code == 200


def test_tag_editing(admin_client):
    api, csrf = admin_client
    app_id, _ = ingest.upsert_app(ios_record())
    assert api.post(f"/api/apps/{app_id}/tags", json={"add": ["not_a_tag"]}, headers=csrf).status_code == 400
    tags = api.post(f"/api/apps/{app_id}/tags", json={"add": ["merge"], "remove": ["sorting"]}, headers=csrf).json()["tags"]
    assert "merge" in tags and "sorting" not in tags
    ingest.upsert_app(ios_record(version="9.9"))
    assert "sorting" not in api.get(f"/api/apps/{app_id}").json()["tags"]
    tags = api.post(f"/api/apps/{app_id}/tags", json={"add": ["sorting"]}, headers=csrf).json()["tags"]
    assert "sorting" in tags  # adding back clears the removal


def test_watchlist_and_alert_rule(admin_client):
    api, csrf = admin_client
    app_id, _ = ingest.upsert_app(ios_record())
    lid = api.post("/api/lists", json={"name": "Watch"}, headers=csrf).json()["id"]
    assert api.post(f"/api/lists/{lid}/items", json={"app_id": app_id, "developer_id": 1}, headers=csrf).status_code == 400
    first = api.post(f"/api/lists/{lid}/items", json={"app_id": app_id}, headers=csrf).json()
    again = api.post(f"/api/lists/{lid}/items", json={"app_id": app_id}, headers=csrf).json()
    assert again == {"id": first["id"], "existing": True}
    assert db.val("SELECT priority FROM apps WHERE id=%s", (app_id,)) == 1  # watched apps refresh first
    assert api.post("/api/alerts/rules", json={"name": "x", "kind": "bogus"}, headers=csrf).status_code == 400
    assert api.post("/api/alerts/rules", json={"name": "x", "kind": "app_update", "channels": ["webhook"]}, headers=csrf).status_code == 400
    rid = api.post("/api/alerts/rules", json={"name": "Updates", "kind": "app_update", "params": {"list_id": lid}}, headers=csrf).json()["id"]
    from scout.analysis import alerts

    ingest.upsert_app(ios_record(version="3.0"))
    alerts.evaluate()
    ev = api.get("/api/alerts/events").json()
    items = ev["items"] if isinstance(ev, dict) else ev
    assert any(e["rule_id"] == rid and "3.0" in e["body"] for e in items)


def test_spa_fallback(api):
    from scout.api.main import WEB_DIST

    if not (WEB_DIST / "index.html").exists():
        pytest.skip("web UI not built")
    r = api.get("/apps/android/com.example.game")
    assert r.status_code == 200 and "<div id=\"root\">" in r.text
    assert api.get("/../../etc/passwd").status_code in (200, 404)  # never a file outside web/dist
    assert "root:" not in api.get("/..%2f..%2f..%2fetc%2fpasswd").text


def test_exodus_import(clean, monkeypatch):
    from conftest import FakeResponse, load_json
    from scout import config, jobs
    from scout.sources import ads

    app_id, _ = ingest.upsert_app(android_record())
    assert jobs.exodus_trackers()["skipped"] is True  # no token: the job says so instead of pretending
    monkeypatch.setattr(config, "EXODUS_TOKEN", "test-token")
    seen_headers = []

    def fake(url, source, **kw):
        seen_headers.append(kw["headers"]["Authorization"])
        if url.endswith("/trackers"):
            return FakeResponse(load_json("exodus_trackers.json"))
        return FakeResponse(load_json("exodus_details.json"))

    monkeypatch.setattr(ads, "fetch", fake)
    stats = jobs.exodus_trackers()
    assert stats["imported"] == 1 and set(seen_headers) == {"Token test-token"}
    r = db.q1("SELECT * FROM xray_reports WHERE app_id=%s", (app_id,))
    assert (r["mode"], r["status"], r["version_code"], r["sdk_count"]) == ("exodus", "done", "42", 4)  # newest report
    sdks = {s["sdk"]: s["category"] for s in db.q("SELECT sdk, category FROM xray_sdks WHERE report_id=%s", (r["id"],))}
    assert sdks == {"Google AdMob": "ads", "AppLovin (MAX and SparkLabs)": "ads", "Google Firebase Analytics": "analytics",
                    "Tracker 999": "other"}
    assert jobs.exodus_trackers() == {"imported": 0, "no_report": 0}  # checked within 30 days: not asked again
