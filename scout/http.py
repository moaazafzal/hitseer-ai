"""Polite HTTP: per-source pacing, robots.txt, retries with back-off, health bookkeeping.

Every outbound request in the project goes through `fetch()`. Sources and their pacing are declared
in SOURCES so the limits are visible in one place (and in Docs/DATA_SOURCES.md).
"""
from __future__ import annotations

import logging
import threading
import time
import urllib.error
import urllib.request
import urllib.robotparser
from dataclasses import dataclass
from datetime import date
from http.client import HTTPException
from typing import Iterator
from urllib.parse import urlsplit

import httpx

from . import config

log = logging.getLogger("scout.http")


@dataclass(frozen=True)
class Source:
    name: str
    min_interval: float       # seconds between requests to this source
    robots: bool = False      # check robots.txt before each URL
    retries: int = 3
    timeout: float = 30.0
    per_host: bool = False    # many unrelated hosts (app-ads.txt): circuit-break each host separately (pacing stays per source)


SOURCES: dict[str, Source] = {
    s.name: s
    for s in [
        Source("itunes_api", 4.0),                 # Apple documents ~20 calls/min; we use 15
        Source("itunes_rss", 1.0),
        Source("apple_web", 2.0, robots=True),
        Source("play_web", 2.0, robots=True),
        Source("steam_store", 1.6, robots=True),   # ~200 requests / 5 min
        Source("steam_api", 1.0),
        Source("steamspy", 1.2, robots=True),
        Source("app_ads_txt", 0.5, robots=True, retries=1, timeout=15.0, per_host=True),
        Source("meta_api", 1.5),
        Source("snap_api", 1.5),                   # Ads Gallery API, open to third parties; no limit documented
        Source("google_ads", 0.2, timeout=60.0),   # files for free download (Cloud Storage); per reading process
        Source("exodus", 1.0),
        Source("generic", 1.0, robots=True, per_host=True),
    ]
}


class HttpError(Exception):
    def __init__(self, msg: str, status: int | None = None):
        super().__init__(msg)
        self.status = status


class NotFound(HttpError):
    pass


class Blocked(HttpError):
    """robots.txt disallows the URL, or the source circuit is open."""


_client: httpx.Client | None = None
_client_lock = threading.Lock()
_source_locks: dict[str, threading.Lock] = {}
_last_call: dict[str, float] = {}
_robots: dict[str, tuple[float, urllib.robotparser.RobotFileParser | None]] = {}
_robots_lock = threading.Lock()
_open_until: dict[str, float] = {}
health_hook = None  # set by scout.health to persist counters: fn(source, ok: bool, error: str|None, robots: bool)


def client() -> httpx.Client:
    global _client
    with _client_lock:
        if _client is None:
            _client = httpx.Client(
                headers={"User-Agent": config.USER_AGENT, "Accept-Language": "en-US,en;q=0.8"},
                follow_redirects=True,
                http2=False,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return _client


def _pace(source: Source) -> None:
    lock = _source_locks.setdefault(source.name, threading.Lock())
    with lock:
        wait = _last_call.get(source.name, 0) + source.min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_call[source.name] = time.monotonic()


def robots_allowed(url: str) -> bool:
    parts = urlsplit(url)
    base = f"{parts.scheme}://{parts.netloc}"
    with _robots_lock:
        cached = _robots.get(base)
        if cached and time.time() - cached[0] < 24 * 3600:
            parser = cached[1]
        else:
            parser = urllib.robotparser.RobotFileParser()
            try:
                r = client().get(base + "/robots.txt", timeout=15)
                if r.status_code == 200:
                    parser.parse(r.text.splitlines())
                elif r.status_code in (401, 403):
                    parser.disallow_all = True
                else:  # 404 and friends: no rules
                    parser.allow_all = True
            except httpx.HTTPError:
                parser = None  # unknown: allow, but do not cache for long
            _robots[base] = (time.time() if parser else time.time() - 23 * 3600, parser)
    if parser is None:
        return True
    return parser.can_fetch(config.USER_AGENT, url)


def _report(source: str, ok: bool, error: str | None = None, robots: bool = False) -> None:
    if health_hook:
        try:
            health_hook(source, ok, error, robots)
        except Exception:  # health is best-effort; never break a fetch on it
            log.debug("health hook failed", exc_info=True)


def fetch(url: str, source: str = "generic", *, params: dict | None = None, headers: dict | None = None,
          method: str = "GET", data: dict | None = None, json: dict | None = None,
          allow_404: bool = False) -> httpx.Response:
    """One polite request. `data` is sent as a form, `json` as a JSON body."""
    spec = SOURCES[source]
    key = f"{source}:{urlsplit(url).netloc}" if spec.per_host else source
    if _open_until.get(key, 0) > time.time():
        raise Blocked(f"{key}: paused after repeated failures")
    full = str(httpx.URL(url, params=params)) if params else url
    if spec.robots and not robots_allowed(full):
        _report(source, False, f"robots.txt disallows {full}", robots=True)
        raise Blocked(f"robots.txt disallows {full}")
    last_exc: Exception | None = None
    for attempt in range(spec.retries + 1):
        _pace(spec)
        try:
            r = client().request(method, url, params=params, headers=headers, data=data, json=json, timeout=spec.timeout)
        except httpx.HTTPError as e:
            last_exc = e
            time.sleep(min(60, 2 ** (attempt + 1)))
            continue
        if r.status_code == 404:
            _report(source, True)
            if allow_404:
                return r
            raise NotFound(f"404 {full}", 404)
        if r.status_code in (429, 500, 502, 503, 504):
            last_exc = HttpError(f"{r.status_code} {full}", r.status_code)
            retry_after = r.headers.get("Retry-After", "")
            delay = int(retry_after) if retry_after.isdigit() else 2 ** (attempt + 2)
            time.sleep(min(90, delay))
            continue
        if r.status_code >= 400:
            _report(source, False, f"{r.status_code} {full}")
            raise HttpError(f"{r.status_code} {full}", r.status_code)
        _report(source, True)
        return r
    msg = f"{source}: giving up on {full}: {last_exc}"
    _report(source, False, msg)
    _note_failure(key)
    raise HttpError(msg, getattr(last_exc, "status", None))


def lines(url: str, source: str, *, size: int | None = None) -> Iterator[bytes]:
    """The lines of a large public file while it downloads; nothing is stored. One attempt: a broken connection, an error
    status or a file that is not `size` bytes long raises HttpError, and the caller starts that file again. Uses urllib,
    which needs half of httpx's computing time for hundreds of gigabytes."""
    spec = SOURCES[source]
    _pace(spec)
    got, rest = 0, b""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT}), timeout=spec.timeout) as r:
            while chunk := r.read(1 << 20):
                got += len(chunk)
                parts = (rest + chunk).split(b"\n")
                rest = parts.pop()
                yield from parts
    except urllib.error.HTTPError as e:
        raise HttpError(f"{e.code} {url}", e.code) from e
    except (OSError, HTTPException) as e:
        raise HttpError(f"{url}: {type(e).__name__} after {got} bytes") from e
    if size is not None and got != size:
        raise HttpError(f"{url}: {got} of {size} bytes")
    if rest:
        yield rest


_fail_counts: dict[str, list[float]] = {}


def _note_failure(source: str) -> None:
    """Open the circuit for 30 min after 5 exhausted requests within 10 min (per source, or per host)."""
    now = time.time()
    lst = [t for t in _fail_counts.get(source, []) if now - t < 600] + [now]
    _fail_counts[source] = lst
    if len(lst) >= 5:
        _open_until[source] = now + 1800
        _fail_counts[source] = []
        log.warning("source %s paused for 30 minutes after repeated failures", source)


def today() -> date:
    return date.today()
