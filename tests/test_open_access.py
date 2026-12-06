"""Open access (SCOUT_OPEN_ACCESS): the app opens without a sign-in page (Docs/REMOTE_ACCESS.md). On the Mac the
open-access account keeps its role; through the tunnel it never has more than member rights, API keys stay on the Mac,
and AI runs / X-Ray requests are capped per hour."""
from __future__ import annotations

import pytest

from conftest import ADMIN_PASSWORD
from scout import config

# Plain http in the test client: without cf-visitor https the session cookie is not Secure, so the client sends it back.
REMOTE = {"cf-connecting-ip": "203.0.113.9", "cf-ray": "8f00000000000001-AMS"}
LOCAL = {"host": "127.0.0.1:8710"}


@pytest.fixture(scope="module")
def api(database):
    from fastapi.testclient import TestClient

    from scout.api.main import app

    with TestClient(app) as client:
        yield client


@pytest.fixture
def open_access(api, monkeypatch):
    from scout.api import main
    monkeypatch.setattr(config, "OPEN_ACCESS", True)
    monkeypatch.setattr(main, "_open_use", main.defaultdict(list))
    api.cookies.clear()
    yield main
    api.cookies.clear()


def test_off_by_default_the_sign_in_page_stays(api):
    api.cookies.clear()
    assert config.OPEN_ACCESS is False
    assert api.get("/api/auth/me", headers=LOCAL).status_code == 401
    assert api.get("/api/overview", headers=REMOTE).status_code == 401


def test_opens_directly_on_the_mac_with_the_accounts_role(api, open_access):
    r = api.get("/api/auth/me", headers=LOCAL)
    assert r.status_code == 200, r.text
    me = r.json()
    assert (me["username"], me["role"], me["open"]) == ("admin", "admin", True) and me["csrf"]
    assert api.get("/api/overview", headers=LOCAL).status_code == 200
    assert api.get("/api/admin/users", headers=LOCAL).status_code == 200
    # Writes still need the session's CSRF token, so another site cannot post through the open session.
    assert api.post("/api/keys", json={"name": "open test"}, headers=LOCAL).status_code == 403
    r = api.post("/api/keys", json={"name": "open test"}, headers={**LOCAL, "X-CSRF-Token": me["csrf"]})
    assert r.status_code == 200 and r.json()["key"]


def test_through_the_tunnel_member_rights_only(api, open_access):
    me = api.get("/api/auth/me", headers=REMOTE).json()
    assert (me["username"], me["role"], me["open"]) == ("admin", "member", True)
    h = {**REMOTE, "X-CSRF-Token": me["csrf"]}
    assert api.get("/api/overview", headers=REMOTE).status_code == 200
    assert api.get("/api/admin/users", headers=REMOTE).status_code == 403
    assert api.post("/api/admin/jobs/backup/run", headers=h).status_code == 403
    for r in (api.post("/api/keys", json={"name": "stranger"}, headers=h), api.delete("/api/keys/1", headers=h)):
        assert r.status_code == 403 and "only on the Mac" in r.json()["detail"]
    s = api.get("/api/admin/settings", headers=REMOTE).json()
    assert s["data_dir"] == s["ai"]["workspace"] == s["xray"]["extractor"] == "(on the Mac)"


def test_dns_rebinding_gets_no_session(api, open_access):
    # A page that rebinds its own domain to 127.0.0.1 sends its own Host header and no Cloudflare headers.
    assert api.get("/api/auth/me", headers={"host": "evil.example:8710"}).status_code == 401
    assert api.get("/api/auth/me").status_code == 401  # the test client's own host ("testserver") is not loopback
    assert api.get("/api/auth/me", headers={"host": "[::1]:8710"}).status_code == 200


def test_switching_it_off_ends_open_sessions_at_once(api, open_access, monkeypatch):
    assert api.get("/api/auth/me", headers=LOCAL).status_code == 200
    monkeypatch.setattr(config, "OPEN_ACCESS", False)
    assert api.get("/api/auth/me", headers=LOCAL).status_code == 401
    assert api.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 200
    assert api.get("/api/auth/me").json()["open"] is False  # a normal sign-in is unaffected


def test_ai_runs_and_xray_requests_are_capped_through_the_tunnel(api, open_access, monkeypatch):
    from scout.ai import tasks
    monkeypatch.setattr(tasks, "ask", lambda question, user_id=None: {"text": "ok"})
    monkeypatch.setattr(config, "OPEN_AI_PER_HOUR", 2)
    monkeypatch.setattr(config, "OPEN_XRAY_PER_HOUR", 1)
    me = api.get("/api/auth/me", headers=REMOTE).json()
    h = {**REMOTE, "X-CSRF-Token": me["csrf"]}
    codes = [api.post("/api/ai/ask", json={"question": "what is new?"}, headers=h).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert api.post("/api/xray", data={"target": "/etc", "source": "path"}, headers=h).status_code == 403  # Mac-only
    r = api.post("/api/xray", data={"target": "/etc", "source": "path"}, headers=h)
    assert r.status_code == 429 and "try again later" in r.json()["detail"]
    # The Mac itself is not capped.
    api.cookies.clear()
    me = api.get("/api/auth/me", headers=LOCAL).json()
    r = api.post("/api/ai/ask", json={"question": "what is new?"}, headers={**LOCAL, "X-CSRF-Token": me["csrf"]})
    assert r.status_code == 200
