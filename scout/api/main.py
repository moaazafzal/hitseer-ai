"""Web app + REST API. `python -m scout serve` (127.0.0.1:8710 by default).

Auth: session cookie after /api/auth/login (browser), or `X-API-Key: sk_scout_...` (scripts, any /api route).
Roles: viewer (read), member (read + workspace + AI + X-Ray + track/refresh), admin (jobs, users, settings).
Browser writes need the `X-CSRF-Token` header from /api/auth/me. OpenAPI docs: /api/docs.
"""
from __future__ import annotations

import contextlib
import csv
import io
import secrets
import shutil
import threading
import time
import uuid
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from .. import auth, config, db, health, queries, setup

WEB_DIST = config.ROOT / "web" / "dist"
ROLE_RANK = {"viewer": 0, "member": 1, "admin": 2}
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}

@contextlib.asynccontextmanager
async def _lifespan(_app: FastAPI):
    setup.init(quiet=True)
    health.install()
    yield


app = FastAPI(title=f"{config.BRAND} API", version="1.0.0", docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json",
              lifespan=_lifespan)
app.add_middleware(SessionMiddleware, secret_key=config.secret_key(), session_cookie="scout_session",
                   max_age=14 * 24 * 3600, same_site="lax", https_only=False)

# ------------------------------------------------------------------------------------------ remote access
# The server only listens on 127.0.0.1. Remote visitors arrive through the Cloudflare tunnel (see
# Docs/REMOTE_ACCESS.md), which adds Cloudflare's headers and overwrites any the visitor sent.
LOCAL_ONLY_PATHS = {"/api/docs", "/api/docs/oauth2-redirect", "/api/openapi.json"}
SECURITY_HEADERS = [(b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"no-referrer"), (b"content-security-policy", b"frame-ancestors 'none'"),
                    (b"x-robots-tag", b"noindex, nofollow")]


def _is_remote_headers(h: dict[str, str]) -> bool:
    return "cf-connecting-ip" in h or "cf-ray" in h


def is_remote(request: Request) -> bool:
    return _is_remote_headers(request.headers)


def client_ip(request: Request) -> str:
    if is_remote(request):
        return request.headers.get("cf-connecting-ip") or "remote"
    return request.client.host if request.client else "?"


class EdgeMiddleware:
    """Security headers on every response. Over HTTPS (the tunnel) cookies get `Secure` and HSTS is sent. The API
    docs stay local-only."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.inner(scope, receive, send)
        h = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        https = h.get("x-forwarded-proto") == "https" or '"scheme":"https"' in h.get("cf-visitor", "").replace(" ", "")
        if _is_remote_headers(h) and scope["path"] in LOCAL_ONLY_PATHS:
            return await JSONResponse({"detail": "Not Found"}, status_code=404)(scope, receive, send)

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = []
                for k, v in message.get("headers", []):
                    if https and k.lower() == b"set-cookie" and b"secure" not in v.lower():
                        v = v + b"; Secure"
                    headers.append((k, v))
                headers += SECURITY_HEADERS
                if https:
                    headers.append((b"strict-transport-security", b"max-age=31536000"))
                message = {**message, "headers": headers}
            await send(message)

        await self.inner(scope, receive, send_wrapper)


# Compressed responses: the UI bundle is ~1.5 MB and remote visitors come through the tunnel.
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(EdgeMiddleware)


# ------------------------------------------------------------------------------------------ JSON
def _clean(o: Any) -> Any:
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [_clean(v) for v in o]
    if isinstance(o, (datetime, date)):
        return o.isoformat()
    if isinstance(o, Decimal):
        return float(o)
    if isinstance(o, (bytes, memoryview)):
        return bytes(o).hex()
    return o


def ok(data: Any) -> JSONResponse:
    return JSONResponse(_clean(data))


# ------------------------------------------------------------------------------------------ auth
_fails: dict[str, list[float]] = defaultdict(list)
LOGIN_WINDOW_S = 300
LOGIN_MAX_PER_VISITOR = 8   # failed logins per visitor (IP) per window
LOGIN_MAX_REMOTE = 40       # all remote visitors together: a distributed guess stays slow


LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
_open_use: dict[str, list[float]] = defaultdict(list)


def _loopback_host(request: Request) -> bool:
    host = (request.headers.get("host") or "").strip().lower()
    name = host.split("]")[0] + "]" if host.startswith("[") else host.rsplit(":", 1)[0]
    return name in LOOPBACK_HOSTS


def _open_session(request: Request) -> dict | None:
    """Open access (SCOUT_OPEN_ACCESS): a visitor without a session gets one for the open-access account, without a
    sign-in page. Only through the tunnel (Cloudflare headers) or with a loopback Host header: a page that rebinds its
    own domain to 127.0.0.1 (DNS rebinding) gets no session, so it cannot reach the Mac-side account."""
    if not config.OPEN_ACCESS or not (is_remote(request) or _loopback_host(request)):
        return None
    u = db.q1("SELECT id, username, role FROM users WHERE username=%s", (config.OPEN_ACCESS_USER,))
    if u:
        request.session.clear()
        request.session.update({"uid": u["id"], "csrf": secrets.token_urlsafe(24), "open": True})
    return u


def current_user(request: Request) -> dict:
    key = request.headers.get("x-api-key")
    if key:
        u = auth.user_for_key(key)
        if not u:
            raise HTTPException(401, "invalid API key")
        return u
    if request.session.get("open") and not config.OPEN_ACCESS:
        request.session.clear()  # open access was switched off: its sessions end at once
    uid = request.session.get("uid")
    u = db.q1("SELECT id, username, role FROM users WHERE id=%s", (uid,)) if uid else None
    if not u:
        request.session.clear()
        u = _open_session(request)
        if not u:
            raise HTTPException(401, "login required")
    if request.session.get("open"):
        u = {**u, "open": True}
        if is_remote(request) and ROLE_RANK.get(u["role"], -1) > ROLE_RANK["member"]:
            u["role"] = "member"  # through the tunnel open access never has admin rights
    if request.method in UNSAFE and request.headers.get("x-csrf-token") != request.session.get("csrf"):
        raise HTTPException(403, "missing or wrong X-CSRF-Token header")
    return u


def open_quota(request: Request, user: dict, what: str, per_hour: int) -> None:
    """Open access through the tunnel: cap AI runs and X-Ray requests per hour for all tunnel visitors together, so
    someone who finds the link cannot use up the owner's Claude plan or the Mac's disk. The Mac itself is not capped."""
    if not (user.get("open") and is_remote(request)):
        return
    now = time.time()
    used = _open_use[what] = [t for t in _open_use[what] if now - t < 3600]
    if len(used) >= per_hour:
        raise HTTPException(429, f"open access allows {per_hour} {what} an hour through the internet; "
                                 "try again later or use the Mac")
    used.append(now)


def no_open_remote(request: Request, user: dict, what: str) -> None:
    if user.get("open") and is_remote(request):
        raise HTTPException(403, f"{what} only on the Mac itself while open access is on")


def role(minimum: str):
    def dep(user: dict = Depends(current_user)) -> dict:
        if ROLE_RANK.get(user["role"], -1) < ROLE_RANK[minimum]:
            raise HTTPException(403, f"needs role {minimum}")
        return user
    return dep


viewer = role("viewer")
member = role("member")
admin = role("admin")


class Login(BaseModel):
    username: str
    password: str


@app.post("/api/auth/login")
def login(body: Login, request: Request):
    # Behind the tunnel every request comes from 127.0.0.1, so visitors are told apart by Cloudflare's client IP.
    now = time.time()
    keys = [f"ip:{client_ip(request)}"] + (["remote:all"] if is_remote(request) else [])
    for k in keys:
        _fails[k] = [t for t in _fails[k] if now - t < LOGIN_WINDOW_S]
    if len(_fails[keys[0]]) >= LOGIN_MAX_PER_VISITOR or (len(keys) > 1 and len(_fails[keys[1]]) >= LOGIN_MAX_REMOTE):
        raise HTTPException(429, "too many failed logins; wait 5 minutes")
    u = auth.authenticate(body.username, body.password)
    if not u:
        for k in keys:
            _fails[k].append(now)
        raise HTTPException(401, "wrong username or password")
    request.session.clear()
    request.session.update({"uid": u["id"], "csrf": secrets.token_urlsafe(24)})
    return ok({"id": u["id"], "username": u["username"], "role": u["role"], "csrf": request.session["csrf"]})


@app.post("/api/auth/logout")
def logout(request: Request):
    request.session.clear()
    return ok({"ok": True})


@app.get("/api/auth/me")
def me(request: Request, user: dict = Depends(current_user)):
    return ok({**{k: user[k] for k in ("id", "username", "role")}, "csrf": request.session.get("csrf"),
               "open": bool(user.get("open"))})


class PasswordChange(BaseModel):
    current: str
    new: str = Field(min_length=8)


@app.post("/api/auth/password")
def change_password(body: PasswordChange, user: dict = Depends(viewer)):
    full = db.q1("SELECT * FROM users WHERE id=%s", (user["id"],))
    if not auth.verify_password(body.current, full["password_hash"]):
        raise HTTPException(400, "current password is wrong")
    db.x("UPDATE users SET password_hash=%s WHERE id=%s", (auth.hash_password(body.new), user["id"]))
    return ok({"ok": True})


# ------------------------------------------------------------------------------------------ export helper
EXPORT_COLS = ["id", "platform", "store_id", "title", "developer", "publisher", "developer_country", "genre", "tags",
               "released_at", "store_updated_at", "version", "rating", "rating_count", "installs_exact", "installs_label",
               "best_rank", "price", "has_iap", "has_ads", "iap_range", "status", "store_url"]


def export(rows: list[dict], fmt: str, name: str, cols: list[str] | None = None) -> Response:
    rows = _clean(rows)
    cols = cols or [c for c in EXPORT_COLS if any(c in r for r in rows[:5])] or (list(rows[0].keys()) if rows else ["empty"])
    flat = [{c: (", ".join(map(str, r.get(c))) if isinstance(r.get(c), list) else r.get(c)) for c in cols} for r in rows]
    stamp = date.today().isoformat()
    if fmt == "xlsx":
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = name[:30]
        ws.append(cols)
        for r in flat:
            ws.append([r[c] if not isinstance(r[c], (dict, list)) else str(r[c]) for c in cols])
        buf = io.BytesIO()
        wb.save(buf)
        return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{name}-{stamp}.xlsx"'})
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols)
    w.writeheader()
    for r in flat:
        w.writerow({c: (str(v) if isinstance(v, (dict, list)) else v) for c, v in r.items()})
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}-{stamp}.csv"'})


def params(request: Request) -> dict:
    """Query string -> filter dict (repeated keys become comma lists)."""
    out: dict[str, Any] = {}
    for k in request.query_params.keys():
        vals = request.query_params.getlist(k)
        out[k] = ",".join(vals) if len(vals) > 1 else vals[0]
    return out


# ------------------------------------------------------------------------------------------ overview / search
@app.get("/api/overview")
def overview(user: dict = Depends(viewer)):
    radar = db.q1("SELECT day, stats - 'all' AS stats, picks, summary, generated_at FROM radar_days ORDER BY day DESC LIMIT 1")
    # A day's AI digest is written once the day is over (evening radar), so today's radar has none yet: show the newest.
    digest = db.q1("SELECT day, summary FROM radar_days WHERE summary IS NOT NULL ORDER BY day DESC LIMIT 1")
    return ok({"counts": queries.overview(), "radar": radar, "digest": digest,
               "chart": queries.top_chart("ios", "us", "top_free", "6014", limit=10),
               "grossing": queries.top_chart("ios", "us", "top_grossing", "6014", limit=10),
               "installs": queries.install_movers(7, 10),
               "transfers": queries.transfers({"since_days": 14}, 8)["items"],
               "pulse": queries.pulse(14)["releases"]})


@app.get("/api/apps")
def apps(request: Request, limit: int = 50, offset: int = 0, format: str = "", user: dict = Depends(viewer)):
    p = params(request)
    if format in ("csv", "xlsx"):
        return export(queries.search_apps(p, 5000, 0, max_limit=5000)["items"], format, "apps")
    return ok(queries.search_apps(p, limit, offset))


@app.get("/api/search")
def global_search(q: str, user: dict = Depends(viewer)):
    q = q.strip()
    if len(q) < 2:
        return ok({"apps": [], "developers": [], "publishers": []})
    return ok({
        "apps": queries.search_apps({"q": q, "type": "all"}, 8)["items"],
        "developers": queries.search_developers({"q": q, "games_only": False}, 6)["items"],
        "publishers": db.q("SELECT slug, name FROM publishers WHERE name ILIKE %s OR slug ILIKE %s LIMIT 5", (f"%{q}%", f"%{q}%")),
    })


@app.get("/api/apps/{app_id}")
def app_detail(app_id: int, user: dict = Depends(viewer)):
    a = queries.get_app(app_id)
    if not a:
        raise HTTPException(404, "app not found")
    return ok(a)


@app.get("/api/apps/by-key/{platform}/{store_id:path}")
def app_by_key(platform: str, store_id: str, user: dict = Depends(viewer)):
    r = queries.app_by_key(platform, store_id)
    if not r:
        raise HTTPException(404, "not tracked")
    return ok(r)


@app.get("/api/apps/{app_id}/history")
def app_history(app_id: int, days: int = 365, user: dict = Depends(viewer)):
    return ok({"daily": queries.app_history(app_id, days), "ranks": queries.app_ranks(app_id, min(days, 365))})


@app.get("/api/apps/{app_id}/timeline")
def app_timeline(app_id: int, user: dict = Depends(viewer)):
    return ok(queries.app_timeline(app_id))


@app.get("/api/apps/{app_id}/reviews")
def app_reviews(app_id: int, rating: int | None = None, limit: int = 100, user: dict = Depends(viewer)):
    return ok(queries.app_reviews(app_id, limit, rating))


@app.get("/api/apps/{app_id}/similar")
def app_similar(app_id: int, user: dict = Depends(viewer)):
    return ok(queries.similar_apps(app_id, 24))


@app.post("/api/apps/{app_id}/refresh")
def app_refresh(app_id: int, user: dict = Depends(member)):
    from .. import tracking
    try:
        return ok(tracking.refresh(app_id))
    except LookupError as e:
        raise HTTPException(404, str(e)) from None


class TagEdit(BaseModel):
    add: list[str] = []
    remove: list[str] = []


@app.post("/api/apps/{app_id}/tags")
def app_tags(app_id: int, body: TagEdit, user: dict = Depends(member)):
    from ..analysis.tags import TAGS_EXPR
    known = {r["slug"] for r in db.q("SELECT slug FROM tags")}
    bad = [t for t in body.add if t not in known]
    if bad:
        raise HTTPException(400, f"unknown tags: {bad}")
    with db.tx() as c:
        for t in body.add:
            c.execute("DELETE FROM app_tag_sources WHERE app_id=%s AND tag=%s AND source='manual_remove'", (app_id, t))
            c.execute("INSERT INTO app_tag_sources(app_id, tag, source) VALUES (%s,%s,'manual') ON CONFLICT DO NOTHING", (app_id, t))
        for t in body.remove:
            c.execute("DELETE FROM app_tag_sources WHERE app_id=%s AND tag=%s", (app_id, t))
            c.execute("INSERT INTO app_tag_sources(app_id, tag, source, confidence) VALUES (%s,%s,'manual_remove',0) ON CONFLICT DO NOTHING", (app_id, t))
        c.execute(f"UPDATE apps SET tags = {TAGS_EXPR} WHERE id=%s", (app_id, app_id))
    return ok({"tags": db.val("SELECT tags FROM apps WHERE id=%s", (app_id,))})


class Track(BaseModel):
    target: str


@app.post("/api/track")
def track(body: Track, user: dict = Depends(member)):
    from .. import tracking
    try:
        return ok(tracking.track(body.target))
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except LookupError as e:
        raise HTTPException(404, str(e)) from None


@app.get("/api/store-search")
def store_search(q: str, user: dict = Depends(viewer)):
    from .. import tracking
    return ok({"items": tracking.store_search(q), "note": "App Store only: Google Play search is disallowed by its robots.txt"})


@app.get("/api/compare")
def compare(ids: str, user: dict = Depends(viewer)):
    return ok(queries.compare([int(x) for x in ids.split(",") if x.strip().isdigit()]))


# ------------------------------------------------------------------------------------------ developers / publishers
@app.get("/api/developers")
def developers(request: Request, limit: int = 50, offset: int = 0, format: str = "", user: dict = Depends(viewer)):
    p = params(request)
    if format in ("csv", "xlsx"):
        rows = queries.search_developers(p, 5000, 0)["items"]
        return export(rows, format, "studios", ["id", "platform", "store_dev_id", "name", "country", "website", "email",
                                                "game_count", "app_count", "publisher", "last_release", "last_update"])
    return ok(queries.search_developers(p, limit, offset))


@app.get("/api/developers/{dev_id}")
def developer(dev_id: int, user: dict = Depends(viewer)):
    d = queries.get_developer(dev_id)
    if not d:
        raise HTTPException(404, "developer not found")
    return ok(d)


class DevFlags(BaseModel):
    starred: bool | None = None
    watched: bool | None = None
    publisher_id: int | None = None
    clear_publisher: bool = False


@app.patch("/api/developers/{dev_id}")
def developer_update(dev_id: int, body: DevFlags, user: dict = Depends(member)):
    if body.starred is not None:
        db.x("UPDATE developers SET starred=%s WHERE id=%s", (body.starred, dev_id))
    if body.watched is not None:
        db.x("UPDATE developers SET watched=%s WHERE id=%s", (body.watched, dev_id))
    if body.publisher_id or body.clear_publisher:
        pid = None if body.clear_publisher else body.publisher_id
        db.x("""UPDATE developers SET publisher_id=%s, publisher_score=%s,
                extra = extra || jsonb_build_object('publisher_manual', true, 'publisher_manual_by', %s::text) WHERE id=%s""",
             (pid, 1.0 if pid else None, user["username"], dev_id))
        if pid:
            db.x("""INSERT INTO publisher_evidence(publisher_id, developer_id, kind, weight, detail)
                    VALUES (%s,%s,'manual',1.0,%s) ON CONFLICT DO NOTHING""", (pid, dev_id, db.j({"by": user["username"]})))
    return ok(queries.get_developer(dev_id))


@app.get("/api/publishers")
def publishers(user: dict = Depends(viewer)):
    return ok(queries.list_publishers())


@app.get("/api/publishers/{slug}")
def publisher(slug: str, user: dict = Depends(viewer)):
    p = queries.get_publisher(slug)
    if not p:
        raise HTTPException(404, "publisher not found")
    return ok(p)


class PublisherIn(BaseModel):
    name: str
    slug: str | None = None
    domains: list[str] = []
    sdk_markers: list[str] = []
    account_names: list[str] = []
    starred: bool = True


@app.post("/api/publishers")
def publisher_add(body: PublisherIn, user: dict = Depends(member)):
    import re
    slug = body.slug or re.sub(r"[^a-z0-9]+", "-", body.name.lower()).strip("-")
    db.x("""INSERT INTO publishers(slug, name, domains, sdk_markers, account_names, starred, kind) VALUES (%s,%s,%s,%s,%s,%s,'custom')
            ON CONFLICT (slug) DO UPDATE SET name=EXCLUDED.name, domains=EXCLUDED.domains, sdk_markers=EXCLUDED.sdk_markers,
            account_names=EXCLUDED.account_names, starred=EXCLUDED.starred""",
         (slug, body.name, [d.lower().strip() for d in body.domains if d.strip()], body.sdk_markers, body.account_names, body.starred))
    threading.Thread(target=_run_job_bg, args=("publishers", user["username"]), daemon=True).start()
    return ok(queries.get_publisher(slug))


@app.get("/api/transfers")
def transfers(request: Request, limit: int = 100, offset: int = 0, format: str = "", user: dict = Depends(viewer)):
    p = params(request)
    res = queries.transfers(p, 5000 if format else limit, 0 if format else offset)
    if format in ("csv", "xlsx"):
        for r in res["items"]:
            r["from"] = (r.get("old") or {}).get("name")
            r["to"] = (r.get("new") or {}).get("name")
        return export(res["items"], format, "transfers", ["occurred_at", "title", "platform", "store_id", "from", "to", "installs_exact"])
    return ok(res)


# ------------------------------------------------------------------------------------------ charts / feeds / market
@app.get("/api/charts/options")
def chart_options(user: dict = Depends(viewer)):
    return ok({"runs": queries.chart_options(), "apple_genres": config.APPLE_GAME_GENRES})


@app.get("/api/charts")
def chart(platform: str = "ios", country: str = "us", chart: str = "top_free", category: str = "6014",
          at: datetime | None = None, limit: int = 200, format: str = "", user: dict = Depends(viewer)):
    res = queries.top_chart(platform, country, chart, category, at, limit)
    if format in ("csv", "xlsx"):
        return export(res["items"], format, f"chart-{platform}-{country}-{chart}-{category}", ["rank", "delta", *EXPORT_COLS])
    return ok(res)


@app.get("/api/charts/movers")
def movers(platform: str = "ios", country: str = "us", chart: str = "top_free", category: str = "6014", days: int = 1,
           hours: int | None = None, user: dict = Depends(viewer)):
    return ok(queries.top_movers(platform, country, chart, category, days, 40, hours=hours))


@app.get("/api/charts/installs")
def install_movers(days: int = 7, limit: int = 100, format: str = "", user: dict = Depends(viewer)):
    rows = queries.install_movers(days, limit)
    if format in ("csv", "xlsx"):
        return export(rows, format, "install-movers", ["gain", "gain_pct", "installs_then", "installs_now", *EXPORT_COLS])
    return ok({"items": rows, "days": days})


@app.get("/api/feeds/new")
def feed_new(request: Request, days: str = "7", limit: int = 60, offset: int = 0, format: str = "", user: dict = Depends(viewer)):
    """New releases of the last `days` days, or `days=upcoming`: announced pre-orders with a future release date."""
    upcoming = days == "upcoming"
    n = 0 if upcoming else max(1, int(days) if days.isdigit() else 7)
    p = {**params(request), "sort": request.query_params.get("sort") or ("release_soon" if upcoming else "released")}
    p.update({"upcoming": "true"} if upcoming else {"released_within_days": n})
    p.pop("days", None)
    if format in ("csv", "xlsx"):
        return export(queries.search_apps(p, 5000, 0)["items"], format, "upcoming" if upcoming else "new-releases")
    by_day = queries.upcoming_days(p) if upcoming else queries.release_days(p, n)
    return ok({**queries.search_apps(p, limit, offset), "by_day": by_day, "upcoming_total": queries.upcoming_count()})


@app.get("/api/feeds/events")
def feed_events(request: Request, kinds: str = "version_update", limit: int = 100, offset: int = 0, format: str = "",
                user: dict = Depends(viewer)):
    p = params(request)
    res = queries.events_feed([k for k in kinds.split(",") if k], p, 5000 if format else limit, 0 if format else offset)
    if format in ("csv", "xlsx"):
        for r in res["items"]:
            r["old_value"], r["new_value"] = str(r.get("old")), str(r.get("new"))
        return export(res["items"], format, "events", ["occurred_at", "kind", "title", "platform", "store_id", "developer",
                                                       "old_value", "new_value"])
    return ok(res)


@app.get("/api/radar")
def radar(day: date | None = None, user: dict = Depends(viewer)):
    row = db.q1("SELECT * FROM radar_days WHERE day=%s", (day,)) if day else db.q1("SELECT * FROM radar_days ORDER BY day DESC LIMIT 1")
    days = db.q("SELECT day, (stats->>'total')::int AS total, summary IS NOT NULL AS has_digest FROM radar_days ORDER BY day DESC LIMIT 60")
    return ok({"radar": row, "days": days})


@app.get("/api/pulse")
def pulse(days: int = 30, user: dict = Depends(viewer)):
    return ok(queries.pulse(days))


@app.get("/api/opportunities")
def opportunities(kind: str | None = None, user: dict = Depends(viewer)):
    from ..analysis import opportunity
    rows = opportunity.latest(kind, 400)
    note = None
    days = db.val("SELECT count(DISTINCT day) FROM app_snapshots")
    if (days or 0) < 7:
        note = f"Only {days} day(s) of history so far: momentum and rising scores get reliable after 7-14 days of collection."
    return ok({"items": rows, "computed_at": rows[0]["computed_at"] if rows else None, "note": note})


@app.get("/api/catalog")
def catalog(user: dict = Depends(viewer)):
    return ok({"tags": queries.tag_list(), "categories": queries.categories(), "store_tags": queries.store_tag_list(150),
               "apple_genres": config.APPLE_GAME_GENRES})


@app.get("/api/steam")
def steam_lists(user: dict = Depends(viewer)):
    return ok(queries.steam_overview())


@app.get("/api/showcase")
def showcase(request: Request, limit: int = 48, offset: int = 0, user: dict = Depends(viewer)):
    return ok(queries.showcase(params(request), limit, offset))


# ------------------------------------------------------------------------------------------ ads
@app.get("/api/ads")
def ads(request: Request, limit: int = 60, offset: int = 0, user: dict = Depends(viewer)):
    return ok(queries.ads(params(request), limit, offset))


@app.get("/api/ads/{ad_id}")
def ad(ad_id: int, user: dict = Depends(viewer)):
    a = queries.get_ad(ad_id)
    if not a:
        raise HTTPException(404, "ad not found")
    return ok(a)


@app.get("/api/google-ads")
def google_companies(request: Request, limit: int = 50, offset: int = 0, user: dict = Depends(viewer)):
    return ok(queries.google_companies(params(request), limit, offset))


@app.get("/api/google-ads/{company_id}")
def google_company(company_id: str, user: dict = Depends(viewer)):
    g = queries.google_company(company_id)
    if not g:
        raise HTTPException(404, "company not found")
    return ok(g)


# ------------------------------------------------------------------------------------------ X-Ray
@app.get("/api/xray")
def xray_list(request: Request, limit: int = 50, offset: int = 0, user: dict = Depends(viewer)):
    from .. import xray
    p = params(request)
    return ok({**queries.xray_reports(p, limit, offset), "integrations": queries.xray_integrations(),
               "extractor_ready": xray.extractor_ready(),
               "queued": db.val("SELECT count(*) FROM xray_reports WHERE status IN ('queued','running')")})


@app.get("/api/xray/{report_id}")
def xray_get(report_id: int, user: dict = Depends(viewer)):
    from .. import xray
    r = queries.xray_report(report_id)
    if not r:
        raise HTTPException(404, "report not found")
    r["diff"] = xray.diff(report_id)
    return ok(r)


@app.post("/api/xray")
def xray_new(request: Request, target: str = Form(""), source: str = Form("path"), dna: bool = Form(False),
             file: UploadFile | None = File(None), user: dict = Depends(member)):
    from .. import xray
    open_quota(request, user, "X-Ray requests", config.OPEN_XRAY_PER_HOUR)
    uploading = file is not None and bool(file.filename)
    if is_remote(request) and not uploading and source in ("path", "adb"):
        raise HTTPException(403, "files on the Mac and the phone (adb) can only be used on the Mac itself; "
                                 "upload the build or download it from APKPure")
    if uploading:
        if shutil.disk_usage(config.XRAY_DIR).free / 1e9 < config.DISK_MIN_FREE_GB + 2:
            raise HTTPException(507, "disk guard: not enough free space for an upload")
        ext = Path(file.filename).suffix.lower()
        if ext not in (".apk", ".xapk", ".apks", ".apkm"):
            raise HTTPException(400, "upload an .apk, .xapk, .apks or .apkm file")
        up = config.XRAY_DIR / "uploads"
        up.mkdir(exist_ok=True)
        dest = up / f"{uuid.uuid4().hex[:10]}{ext}"
        with dest.open("wb") as f:
            shutil.copyfileobj(file.file, f, 1024 * 1024)
        target, source = str(dest), "path"
    if source == "path" and target and not Path(target).expanduser().exists():
        raise HTTPException(400, "file or folder not found on this computer")
    try:
        rid = xray.queue(target, source, dna)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    threading.Thread(target=_run_job_bg, args=("xray_queue", user["username"]), daemon=True).start()
    return ok({"id": rid, "status": "queued"})


# ------------------------------------------------------------------------------------------ workspace: lists
class ListIn(BaseModel):
    name: str
    kind: str = "watchlist"


class ListItemIn(BaseModel):
    app_id: int | None = None
    developer_id: int | None = None
    publisher_id: int | None = None
    note: str | None = None


def _own_list(list_id: int, user: dict) -> dict:
    lst = db.q1("SELECT * FROM lists WHERE id=%s", (list_id,))
    if not lst or (lst["user_id"] != user["id"] and user["role"] != "admin"):
        raise HTTPException(404, "list not found")
    return lst


@app.get("/api/lists")
def lists(user: dict = Depends(viewer)):
    return ok(db.q("""SELECT l.*, (SELECT count(*) FROM list_items i WHERE i.list_id=l.id) AS items FROM lists l
                      WHERE l.user_id=%s ORDER BY l.kind, l.name""", (user["id"],)))


@app.post("/api/lists")
def list_add(body: ListIn, user: dict = Depends(member)):
    if body.kind not in ("watchlist", "bookmarks", "collection"):
        raise HTTPException(400, "kind: watchlist | bookmarks | collection")
    return ok({"id": db.val("INSERT INTO lists(user_id, name, kind) VALUES (%s,%s,%s) RETURNING id", (user["id"], body.name, body.kind))})


@app.get("/api/lists/{list_id}")
def list_get(list_id: int, user: dict = Depends(viewer)):
    lst = _own_list(list_id, user)
    lst["apps"] = queries.search_apps({"list_id": list_id, "type": "all", "sort": "updated"}, 500)["items"]
    lst["developers"] = db.q("""SELECT i.id AS item_id, i.note, d.id, d.name, d.platform, d.country, d.game_count FROM list_items i
                                JOIN developers d ON d.id=i.developer_id WHERE i.list_id=%s""", (list_id,))
    lst["publishers"] = db.q("""SELECT i.id AS item_id, i.note, p.id, p.slug, p.name FROM list_items i
                                JOIN publishers p ON p.id=i.publisher_id WHERE i.list_id=%s""", (list_id,))
    lst["items"] = db.q("SELECT id, app_id, developer_id, publisher_id, note, added_at FROM list_items WHERE list_id=%s", (list_id,))
    return ok(lst)


@app.delete("/api/lists/{list_id}")
def list_delete(list_id: int, user: dict = Depends(member)):
    _own_list(list_id, user)
    db.x("DELETE FROM lists WHERE id=%s", (list_id,))
    return ok({"ok": True})


@app.post("/api/lists/{list_id}/items")
def list_item_add(list_id: int, body: ListItemIn, user: dict = Depends(member)):
    _own_list(list_id, user)
    if sum(x is not None for x in (body.app_id, body.developer_id, body.publisher_id)) != 1:
        raise HTTPException(400, "give exactly one of app_id, developer_id, publisher_id")
    exists = db.val("""SELECT id FROM list_items WHERE list_id=%s AND app_id IS NOT DISTINCT FROM %s
                       AND developer_id IS NOT DISTINCT FROM %s AND publisher_id IS NOT DISTINCT FROM %s""",
                    (list_id, body.app_id, body.developer_id, body.publisher_id))
    if exists:
        return ok({"id": exists, "existing": True})
    iid = db.val("""INSERT INTO list_items(list_id, app_id, developer_id, publisher_id, note) VALUES (%s,%s,%s,%s,%s) RETURNING id""",
                 (list_id, body.app_id, body.developer_id, body.publisher_id, body.note))
    if body.app_id:  # watched apps refresh first
        db.x("UPDATE apps SET priority=1, tracked_reasons = (SELECT array_agg(DISTINCT r) FROM unnest(tracked_reasons || ARRAY['watchlist']) r) WHERE id=%s", (body.app_id,))
    if body.developer_id:
        db.x("UPDATE developers SET watched=true WHERE id=%s", (body.developer_id,))
    return ok({"id": iid})


@app.delete("/api/lists/{list_id}/items/{item_id}")
def list_item_delete(list_id: int, item_id: int, user: dict = Depends(member)):
    _own_list(list_id, user)
    db.x("DELETE FROM list_items WHERE id=%s AND list_id=%s", (item_id, list_id))
    return ok({"ok": True})


# ------------------------------------------------------------------------------------------ saved searches
class SavedSearchIn(BaseModel):
    name: str
    params: dict


@app.get("/api/saved-searches")
def saved_searches(user: dict = Depends(viewer)):
    return ok(db.q("SELECT * FROM saved_searches WHERE user_id=%s ORDER BY name", (user["id"],)))


@app.post("/api/saved-searches")
def saved_search_add(body: SavedSearchIn, user: dict = Depends(member)):
    clean = {k: v for k, v in body.params.items() if v not in (None, "", [])}
    return ok({"id": db.val("INSERT INTO saved_searches(user_id, name, params) VALUES (%s,%s,%s) RETURNING id",
                            (user["id"], body.name, db.j(clean)))})


@app.delete("/api/saved-searches/{sid}")
def saved_search_delete(sid: int, user: dict = Depends(member)):
    db.x("DELETE FROM saved_searches WHERE id=%s AND user_id=%s", (sid, user["id"]))
    return ok({"ok": True})


# ------------------------------------------------------------------------------------------ alerts
ALERT_KINDS = ["watchlist_any", "app_update", "transfer", "developer_new_app", "saved_search", "installs_milestone",
               "rank_move", "new_ad"]


class AlertIn(BaseModel):
    name: str
    kind: str
    params: dict = {}
    channels: list[str] = ["inapp"]
    webhook_url: str | None = None
    active: bool = True


def _check_alert(body: AlertIn) -> None:
    if body.kind not in ALERT_KINDS:
        raise HTTPException(400, f"kind must be one of {ALERT_KINDS}")
    if any(c not in ("inapp", "webhook", "macos") for c in body.channels):
        raise HTTPException(400, "channels: inapp, webhook, macos")
    if "webhook" in body.channels and not (body.webhook_url or "").startswith(("https://", "http://")):
        raise HTTPException(400, "webhook channel needs an http(s) webhook_url")


@app.get("/api/alerts/rules")
def alert_rules(user: dict = Depends(viewer)):
    return ok({"rules": db.q("SELECT * FROM alert_rules WHERE user_id=%s ORDER BY created_at DESC", (user["id"],)),
               "kinds": ALERT_KINDS})


@app.post("/api/alerts/rules")
def alert_add(body: AlertIn, user: dict = Depends(member)):
    _check_alert(body)
    cursor = db.val("SELECT coalesce(max(id), 0) FROM app_events")  # only alert on what happens from now on
    rid = db.val("""INSERT INTO alert_rules(user_id, name, kind, params, channels, webhook_url, active, cursor_event_id, last_checked_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,now()) RETURNING id""",
                 (user["id"], body.name, body.kind, db.j(body.params), body.channels, body.webhook_url, body.active, cursor))
    return ok({"id": rid})


@app.put("/api/alerts/rules/{rid}")
def alert_update(rid: int, body: AlertIn, user: dict = Depends(member)):
    _check_alert(body)
    db.x("""UPDATE alert_rules SET name=%s, kind=%s, params=%s, channels=%s, webhook_url=%s, active=%s WHERE id=%s AND user_id=%s""",
         (body.name, body.kind, db.j(body.params), body.channels, body.webhook_url, body.active, rid, user["id"]))
    return ok({"ok": True})


@app.delete("/api/alerts/rules/{rid}")
def alert_delete(rid: int, user: dict = Depends(member)):
    db.x("DELETE FROM alert_rules WHERE id=%s AND user_id=%s", (rid, user["id"]))
    return ok({"ok": True})


@app.get("/api/alerts/events")
def alert_events(unread: bool = False, limit: int = 100, user: dict = Depends(viewer)):
    rows = db.q("""SELECT * FROM alert_events WHERE user_id=%s AND (NOT %s OR read_at IS NULL)
                   ORDER BY created_at DESC LIMIT %s""", (user["id"], unread, limit))
    return ok({"items": rows, "unread": db.val("SELECT count(*) FROM alert_events WHERE user_id=%s AND read_at IS NULL", (user["id"],))})


@app.post("/api/alerts/events/read")
def alert_read(user: dict = Depends(viewer)):
    db.x("UPDATE alert_events SET read_at=now() WHERE user_id=%s AND read_at IS NULL", (user["id"],))
    return ok({"ok": True})


# ------------------------------------------------------------------------------------------ AI
class Ask(BaseModel):
    question: str = Field(min_length=3, max_length=4000)


class IdeasIn(BaseModel):
    focus: str = ""
    platform: str = ""
    count: int = 5
    constraints: str = ""


class ArtIn(BaseModel):
    app_id: int


@app.get("/api/ai/status")
def ai_status(user: dict = Depends(viewer)):
    from ..ai import provider
    return ok(provider.status())


@app.post("/api/ai/ask")
def ai_ask(body: Ask, request: Request, user: dict = Depends(member)):
    from ..ai import tasks
    open_quota(request, user, "AI runs", config.OPEN_AI_PER_HOUR)
    return ok(tasks.ask(body.question, user["id"]))


@app.post("/api/ai/ideas")
def ai_ideas(body: IdeasIn, request: Request, user: dict = Depends(member)):
    from ..ai import tasks
    open_quota(request, user, "AI runs", config.OPEN_AI_PER_HOUR)
    res = tasks.generate_ideas(body.focus, body.platform, body.count, body.constraints, user["id"])
    res["ideas"] = db.q("SELECT * FROM ideas WHERE id = ANY(%s) ORDER BY id", (res.get("idea_ids") or [0],))
    return ok(res)


@app.get("/api/ai/ideas")
def ai_idea_list(starred: bool = False, user: dict = Depends(viewer)):
    return ok(db.q("""SELECT i.*, r.created_at AS run_at, (i.gdd_run_id IS NOT NULL) AS has_gdd FROM ideas i
                      LEFT JOIN ai_runs r ON r.id=i.run_id WHERE (NOT %s OR i.starred) ORDER BY i.id DESC LIMIT 300""", (starred,)))


class IdeaFlags(BaseModel):
    starred: bool | None = None
    in_showcase: bool | None = None


@app.patch("/api/ai/ideas/{idea_id}")
def ai_idea_update(idea_id: int, body: IdeaFlags, user: dict = Depends(member)):
    if body.starred is not None:
        db.x("UPDATE ideas SET starred=%s WHERE id=%s", (body.starred, idea_id))
    if body.in_showcase is not None:
        db.x("UPDATE ideas SET in_showcase=%s WHERE id=%s", (body.in_showcase, idea_id))
    return ok(db.q1("SELECT * FROM ideas WHERE id=%s", (idea_id,)))


@app.post("/api/ai/ideas/{idea_id}/gdd")
def ai_gdd(idea_id: int, request: Request, user: dict = Depends(member)):
    from ..ai import tasks
    open_quota(request, user, "AI runs", config.OPEN_AI_PER_HOUR)
    try:
        return ok(tasks.gdd(idea_id, user["id"]))
    except ValueError as e:
        raise HTTPException(404, str(e)) from None


@app.post("/api/ai/art-style")
def ai_art(body: ArtIn, request: Request, user: dict = Depends(member)):
    from ..ai import tasks
    open_quota(request, user, "AI runs", config.OPEN_AI_PER_HOUR)
    try:
        return ok(tasks.art_style(body.app_id, user["id"]))
    except ValueError as e:
        raise HTTPException(404, str(e)) from None


@app.get("/api/ai/runs")
def ai_runs(kind: str | None = None, limit: int = 50, user: dict = Depends(viewer)):
    return ok(db.q("""SELECT id, kind, status, provider, model, created_at, duration_ms, left(coalesce(output,''), 300) AS preview,
                             input, error FROM ai_runs WHERE (%s::text IS NULL OR kind=%s) ORDER BY id DESC LIMIT %s""",
                   (kind, kind, limit)))


@app.get("/api/ai/runs/{run_id}")
def ai_run(run_id: int, user: dict = Depends(viewer)):
    r = db.q1("SELECT * FROM ai_runs WHERE id=%s", (run_id,))
    if not r:
        raise HTTPException(404, "run not found")
    return ok(r)


# ------------------------------------------------------------------------------------------ admin
def _run_job_bg(name: str, who: str) -> None:
    from ..jobs import run_job
    try:
        run_job(name, f"api:{who}")
    except Exception:  # noqa: BLE001 - recorded in job_runs
        pass


@app.get("/api/admin/health")
def admin_health(user: dict = Depends(viewer)):
    from ..ai import provider
    h = queries.admin_health()
    h["ai"] = provider.status()
    return ok(h)


@app.post("/api/admin/jobs/{name}/run")
def admin_run_job(name: str, user: dict = Depends(admin)):
    from ..jobs import JOBS
    if name not in JOBS:
        raise HTTPException(404, "unknown job")
    threading.Thread(target=_run_job_bg, args=(name, user["username"]), daemon=True).start()
    return ok({"started": name})


@app.get("/api/admin/jobs/{name}/runs")
def admin_job_runs(name: str, user: dict = Depends(viewer)):
    return ok(db.q("SELECT * FROM job_runs WHERE job=%s ORDER BY id DESC LIMIT 50", (name,)))


class UserIn(BaseModel):
    username: str = Field(min_length=2, max_length=60)
    password: str = Field(min_length=8)
    role: str = "member"


@app.get("/api/admin/users")
def users(user: dict = Depends(admin)):
    return ok(db.q("SELECT id, username, role, created_at, last_login_at FROM users ORDER BY id"))


@app.post("/api/admin/users")
def user_add(body: UserIn, user: dict = Depends(admin)):
    import psycopg
    try:
        return ok({"id": auth.create_user(body.username, body.password, body.role)})
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except psycopg.errors.UniqueViolation:
        raise HTTPException(400, "username already exists") from None


@app.delete("/api/admin/users/{uid}")
def user_delete(uid: int, user: dict = Depends(admin)):
    if uid == user["id"]:
        raise HTTPException(400, "you cannot delete yourself")
    db.x("DELETE FROM users WHERE id=%s", (uid,))
    return ok({"ok": True})


class KeyIn(BaseModel):
    name: str


@app.get("/api/keys")
def keys(user: dict = Depends(viewer)):
    return ok(db.q("SELECT id, name, prefix, created_at, last_used_at, revoked_at FROM api_keys WHERE user_id=%s ORDER BY id DESC", (user["id"],)))


@app.post("/api/keys")
def key_add(body: KeyIn, request: Request, user: dict = Depends(member)):
    no_open_remote(request, user, "API keys are made")  # a key would outlive open access
    return ok({"key": auth.create_api_key(user["id"], body.name), "note": "Shown once. Send it as the X-API-Key header."})


@app.delete("/api/keys/{kid}")
def key_revoke(kid: int, request: Request, user: dict = Depends(member)):
    no_open_remote(request, user, "API keys are revoked")
    db.x("UPDATE api_keys SET revoked_at=now() WHERE id=%s AND user_id=%s", (kid, user["id"]))
    return ok({"ok": True})


@app.get("/api/admin/settings")
def settings(request: Request, user: dict = Depends(viewer)):
    def path(p: Any) -> str:  # folder names on the Mac include the owner's account name: not shown over the tunnel
        return "(on the Mac)" if is_remote(request) else str(p)
    return ok({
        "database": db.url().split("@")[-1], "data_dir": path(config.DATA_DIR), "host": config.HOST, "port": config.PORT,
        "user_agent": config.USER_AGENT, "disk_guard_gb": config.DISK_MIN_FREE_GB,
        "apple": {"chart_countries_full": config.APPLE_CHART_COUNTRIES_FULL, "chart_countries_basic": config.APPLE_CHART_COUNTRIES_BASIC,
                  "hourly": config.APPLE_HOURLY_COUNTRIES, "new_app_storefronts": len(config.APPLE_NEW_APP_COUNTRIES),
                  "review_countries": config.APPLE_REVIEW_COUNTRIES},
        "play": {"country": config.PLAY_COUNTRY, "lang": config.PLAY_LANG, "discovery_countries": config.PLAY_DISCOVERY_COUNTRIES,
                 "daily_detail_budget": config.PLAY_DAILY_DETAIL_BUDGET, "discovery_budget": config.PLAY_DISCOVERY_BUDGET},
        "tokens": {"meta": bool(config.META_ACCESS_TOKEN), "exodus": bool(config.EXODUS_TOKEN), "steam_key": bool(config.STEAM_API_KEY)},
        "ai": {"provider": config.AI_PROVIDER, "model": config.CLAUDE_MODEL or "Claude Code default",
               "daily_digest": config.AI_DAILY_DIGEST, "workspace": path(config.AI_WORKSPACE)},
        "xray": {"extractor": path(config.EXTRACTOR_DIR), "keep_apk": config.XRAY_KEEP_APK, "adb": path(config.ADB_PATH)},
        "edit_hint": "Change settings in .env (see .env.example), then restart the worker and server.",
    })


@app.get("/api/sources")
def sources(user: dict = Depends(viewer)):
    from ..http import SOURCES
    health_rows = {r["source"]: r for r in db.q("SELECT * FROM source_health")}
    return ok({"sources": [{"name": s.name, "min_interval_s": s.min_interval, "robots": s.robots, **(health_rows.get(s.name) or {})}
                           for s in SOURCES.values()]})


@app.get("/api/healthz")
def healthz(request: Request):
    """Liveness for the Firebase launcher page, which checks the tunnel before it sends a visitor there."""
    resp = JSONResponse({"ok": True})
    origin = request.headers.get("origin")
    if origin and origin in config.REMOTE_ORIGINS:
        resp.headers["access-control-allow-origin"] = origin
        resp.headers["vary"] = "Origin"
    resp.headers["cache-control"] = "no-store"
    return resp


# ------------------------------------------------------------------------------------------ SPA
if (WEB_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404, "not found")
    f = WEB_DIST / path
    if path and f.is_file() and WEB_DIST in f.resolve().parents:
        return FileResponse(f)
    index = WEB_DIST / "index.html"
    if index.exists():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return JSONResponse({"error": "web UI not built: cd web && npm install && npm run build"}, status_code=503)


_ = (Query, StreamingResponse)  # re-exported for route modules
