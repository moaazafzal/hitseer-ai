"""Postgres access: one pool, tiny helpers, file-based migrations."""
from __future__ import annotations

import atexit
import contextlib
import threading
from pathlib import Path
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from . import config

_pool: ConnectionPool | None = None
_lock = threading.Lock()
_url_override: str | None = None
MIGRATIONS = Path(__file__).parent / "migrations"


def use_database(url: str) -> None:
    """Point the process at another database (tests)."""
    global _url_override, _pool
    with _lock:
        if _pool is not None:
            _pool.close()
            _pool = None
        _url_override = url


def url() -> str:
    return _url_override or config.DATABASE_URL


def pool() -> ConnectionPool:
    global _pool
    with _lock:
        if _pool is None:
            _pool = ConnectionPool(
                url(), min_size=1, max_size=config.DB_POOL_MAX, kwargs={"row_factory": dict_row, "autocommit": True}, open=True
            )
        return _pool


@atexit.register
def close() -> None:
    global _pool
    with _lock:
        if _pool is not None:
            _pool.close()
            _pool = None


@contextlib.contextmanager
def conn() -> Iterator[psycopg.Connection]:
    with pool().connection() as c:
        yield c


@contextlib.contextmanager
def tx() -> Iterator[psycopg.Connection]:
    with pool().connection() as c:
        with c.transaction():
            yield c


def q(sql: str, params: Any = None, c: psycopg.Connection | None = None) -> list[dict]:
    if c is not None:
        return c.execute(sql, params).fetchall()
    with conn() as cc:
        return cc.execute(sql, params).fetchall()


def q1(sql: str, params: Any = None, c: psycopg.Connection | None = None) -> dict | None:
    rows = q(sql, params, c)
    return rows[0] if rows else None


def val(sql: str, params: Any = None, c: psycopg.Connection | None = None) -> Any:
    row = q1(sql, params, c)
    if not row:
        return None
    return next(iter(row.values()))


def x(sql: str, params: Any = None, c: psycopg.Connection | None = None) -> int:
    if c is not None:
        return c.execute(sql, params).rowcount
    with conn() as cc:
        return cc.execute(sql, params).rowcount


def j(value: Any) -> Jsonb:
    return Jsonb(value)


MIGRATION_LOCK = 718_204_551  # pg advisory lock key: worker and server start together and must not both migrate


def migrate() -> list[str]:
    """Apply migrations/NNN_*.sql in order. Returns the versions applied now.

    The worker and the server both migrate at start. A session advisory lock serialises them: the second one waits,
    then reads schema_migrations again and finds nothing left to do (it used to crash on the duplicate version)."""
    applied: list[str] = []
    with conn() as c:
        c.execute("SELECT pg_advisory_lock(%s)", (MIGRATION_LOCK,))
        try:
            c.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations (version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
            )
            done = {r["version"] for r in c.execute("SELECT version FROM schema_migrations").fetchall()}
            for f in sorted(MIGRATIONS.glob("*.sql")):
                if f.stem in done:
                    continue
                with c.transaction():
                    c.execute(f.read_text())
                    c.execute("INSERT INTO schema_migrations(version) VALUES (%s)", (f.stem,))
                applied.append(f.stem)
        finally:
            c.execute("SELECT pg_advisory_unlock(%s)", (MIGRATION_LOCK,))
    return applied


def ensure_database(target_url: str) -> None:
    """Create the database named in target_url if it is missing. Connects to the `postgres` database of the same
    server (host, port, user, password from target_url: the cloud runs reach Postgres over TCP, not the socket)."""
    name = psycopg.conninfo.conninfo_to_dict(target_url).get("dbname")
    if not name:
        return
    with psycopg.connect(psycopg.conninfo.make_conninfo(target_url, dbname="postgres"), autocommit=True) as c:
        if not c.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,)).fetchone():
            c.execute(f'CREATE DATABASE "{name}"')
