"""Remote access: the hardening that applies behind the Cloudflare tunnel, and the job that keeps the Firebase
launcher pointed at the tunnel (Docs/REMOTE_ACCESS.md). Nothing here talks to Cloudflare or Firebase."""
from __future__ import annotations

import json

import pytest

from conftest import ADMIN_PASSWORD
from scout import config, remote

REMOTE = {"cf-connecting-ip": "203.0.113.7", "cf-ray": "8f00000000000000-AMS", "cf-visitor": '{"scheme":"https"}'}


@pytest.fixture(scope="module")
def api(database):
    from fastapi.testclient import TestClient

    from scout.api.main import app

    with TestClient(app) as client:
        yield client


@pytest.fixture
def fresh_limits(monkeypatch):
    from scout.api import main
    monkeypatch.setattr(main, "_fails", main.defaultdict(list))
    return main


def test_security_headers_everywhere(api):
    r = api.get("/api/healthz")
    assert r.json() == {"ok": True}
    for name, value in (("x-content-type-options", "nosniff"), ("x-frame-options", "DENY"),
                        ("referrer-policy", "no-referrer"), ("x-robots-tag", "noindex, nofollow")):
        assert r.headers[name] == value
    assert "strict-transport-security" not in r.headers  # plain http on the Mac itself
    assert api.get("/api/overview").headers["x-frame-options"] == "DENY"  # error responses too


def test_https_through_the_tunnel_gets_secure_cookies_and_hsts(api, fresh_limits):
    api.cookies.clear()
    r = api.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}, headers=REMOTE)
    assert r.status_code == 200, r.text
    assert "secure" in r.headers["set-cookie"].lower()
    assert r.headers["strict-transport-security"] == "max-age=31536000"
    api.cookies.clear()
    local = api.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})
    assert "secure" not in local.headers["set-cookie"].lower()  # http://127.0.0.1 would drop a Secure cookie
    api.cookies.clear()


def test_api_docs_are_local_only(api):
    assert api.get("/api/openapi.json").status_code == 200
    assert api.get("/api/openapi.json", headers=REMOTE).status_code == 404
    assert api.get("/api/docs", headers={"cf-ray": "x"}).status_code == 404


def test_login_limits_per_visitor_and_for_all_remote_visitors(api, fresh_limits, monkeypatch):
    main = fresh_limits
    bad = {"username": "admin", "password": "wrong-password"}

    def attempt(ip: str, password: str | None = None) -> int:
        body = {"username": "admin", "password": password} if password else bad
        return api.post("/api/auth/login", json=body, headers={**REMOTE, "cf-connecting-ip": ip}).status_code

    # One visitor: blocked after LOGIN_MAX_PER_VISITOR failures, even with the right password.
    assert [attempt("198.51.100.1") for _ in range(main.LOGIN_MAX_PER_VISITOR)] == [401] * main.LOGIN_MAX_PER_VISITOR
    assert attempt("198.51.100.1", ADMIN_PASSWORD) == 429
    # Another visitor is not blocked by the first one, and the Mac itself is never blocked by remote visitors.
    assert attempt("198.51.100.2", ADMIN_PASSWORD) == 200
    api.cookies.clear()
    # Many visitors together hit the global remote limit.
    monkeypatch.setattr(main, "LOGIN_MAX_REMOTE", main.LOGIN_MAX_PER_VISITOR + 3)
    for i in range(3):
        assert attempt(f"198.51.100.{10 + i}") == 401
    assert attempt("198.51.100.99", ADMIN_PASSWORD) == 429
    assert api.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 200
    api.cookies.clear()


def test_xray_on_mac_files_is_local_only(api, clean, fresh_limits):
    api.cookies.clear()
    # Signed in on the Mac: a cookie from a tunnel login is Secure, and the test client talks plain http.
    r = api.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})
    csrf = {"X-CSRF-Token": r.json()["csrf"]}
    for source in ("path", "adb"):
        r = api.post("/api/xray", data={"target": "/etc", "source": source}, headers={**REMOTE, **csrf})
        assert r.status_code == 403 and "Mac itself" in r.json()["detail"]
    # On the Mac the same form goes through to the normal checks.
    r = api.post("/api/xray", data={"target": "/nonexistent/build.apk", "source": "path"}, headers=csrf)
    assert r.status_code == 400 and "not found" in r.json()["detail"]
    api.cookies.clear()


def test_healthz_allows_only_the_launcher_origin(api, monkeypatch):
    monkeypatch.setattr(config, "REMOTE_ORIGINS", ["https://example-app.web.app"])
    r = api.get("/api/healthz", headers={"origin": "https://example-app.web.app"})
    assert r.headers["access-control-allow-origin"] == "https://example-app.web.app"
    assert r.headers["cache-control"] == "no-store"
    r = api.get("/api/healthz", headers={"origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers


# --------------------------------------------------------------------------------------------- publisher
@pytest.fixture
def remote_on(database, monkeypatch, tmp_path):
    database.x("DELETE FROM kv WHERE key=%s", (remote.KV_KEY,))
    monkeypatch.setattr(config, "REMOTE_ENABLED", True)
    monkeypatch.setattr(config, "FIREBASE_PROJECT", "example-app")
    monkeypatch.setattr(remote, "site_dir", lambda: tmp_path / "site")
    state = {"host": "calm-river-quiet-hill.trycloudflare.com", "alive": True, "deploys": [], "fail": None}
    monkeypatch.setattr(remote, "tunnel_hostname", lambda: state["host"])
    monkeypatch.setattr(remote, "tunnel_alive", lambda url: state["alive"])

    def fake_deploy(site):
        if state["fail"]:
            raise RuntimeError(state["fail"])
        endpoint = site / "public" / "endpoint.json"
        state["deploys"].append(json.loads(endpoint.read_text())["url"] if endpoint.exists() else None)

    monkeypatch.setattr(remote, "deploy", fake_deploy)
    yield state
    database.x("DELETE FROM kv WHERE key=%s", (remote.KV_KEY,))


def test_remote_publish_is_off_by_default(database, monkeypatch):
    monkeypatch.setattr(config, "REMOTE_ENABLED", False)
    assert remote.publish()["skipped"] is True


def test_remote_publish_deploys_only_when_the_address_changes(remote_on):
    from scout.jobs import JOBS

    assert "remote_publish" in JOBS
    first = remote.publish()
    assert first == {"url": "https://calm-river-quiet-hill.trycloudflare.com", "published": True,
                     "site": "https://example-app.web.app"}
    site = remote.site_dir()
    index = (site / "public" / "index.html").read_text()
    assert "{{BRAND}}" not in index and config.BRAND in index
    assert json.loads((site / ".firebaserc").read_text()) == {"projects": {"default": "example-app"}}
    assert remote.publish() == {"url": first["url"], "published": False}  # unchanged: no deploy
    assert remote.publish(force=True)["published"] is True
    remote_on["host"] = "new-words-here.trycloudflare.com"  # cloudflared restarted
    assert remote.publish()["published"] is True
    assert remote_on["deploys"] == [first["url"], first["url"], "https://new-words-here.trycloudflare.com"]
    assert remote.last_published()["url"] == "https://new-words-here.trycloudflare.com"


def test_remote_publish_waits_for_a_working_tunnel(remote_on):
    remote_on["alive"] = False
    r = remote.publish()
    assert r["published"] is False and r["errors"] and remote_on["deploys"] == []
    remote_on["alive"] = True
    remote_on["fail"] = "Error: Failed to get Firebase project example-app"
    r = remote.publish()
    assert r["published"] is False and "firebase deploy" in r["errors"][0]
    assert remote.last_published() == {}  # a failed deploy is retried by the next run
    remote_on["host"] = None
    assert remote.publish()["skipped"] is True


def test_tunnel_hostname_accepts_only_plain_hostnames(monkeypatch):
    from conftest import FakeResponse

    answers = iter([{"hostname": "calm-river.trycloudflare.com"}, {"hostname": "evil.example/<script>"}, {}])

    class Resp(FakeResponse):
        def raise_for_status(self):
            pass

    monkeypatch.setattr(remote.httpx, "get", lambda url, timeout: Resp(next(answers)))
    assert remote.tunnel_hostname() == "calm-river.trycloudflare.com"
    assert remote.tunnel_hostname() is None
    assert remote.tunnel_hostname() is None


def test_deploy_page_keeps_the_last_published_address(remote_on):
    site = remote.site_dir()
    assert remote.deploy_page() == {"url": None, "site": "https://example-app.web.app"}
    assert not (site / "public" / "endpoint.json").exists()  # first setup: the page says "not set up yet"
    first = remote.publish()
    published_at = remote.last_published()["published_at"]
    assert remote.deploy_page()["url"] == first["url"]
    endpoint = json.loads((site / "public" / "endpoint.json").read_text())
    assert endpoint["url"] == first["url"] and endpoint["published_at"] == published_at


def test_publish_now_waits_for_a_new_tunnel_to_answer(remote_on, monkeypatch):
    remote_on["alive"] = False
    naps = []

    def nap(seconds):
        naps.append(seconds)
        remote_on["alive"] = len(naps) >= 2  # the new address answers on the third try

    monkeypatch.setattr(remote.time, "sleep", nap)
    r = remote.publish_now(wait_s=60, every_s=10)
    assert r["published"] is True and naps == [10, 10] and len(remote_on["deploys"]) == 1
    remote_on["alive"] = False
    r = remote.publish_now(wait_s=0)  # gives up at the deadline; the worker's job keeps trying
    assert r["published"] is False and r["errors"] == [remote.NOT_ANSWERING]
    remote_on["fail"], remote_on["alive"] = "Error: not logged in", True
    naps.clear()
    assert "firebase deploy" in remote.publish_now(wait_s=60)["errors"][0] and naps == []  # no retry on other errors
