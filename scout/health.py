"""Persist per-source request health (Admin -> Data health)."""
from __future__ import annotations

from . import db, http


def _hook(source: str, ok: bool, error: str | None, robots: bool) -> None:
    db.x(
        """INSERT INTO source_health(source, last_ok_at, last_error_at, last_error, consecutive_failures,
                                     requests_day, requests_today, blocked_by_robots)
           VALUES (%(s)s, CASE WHEN %(ok)s THEN now() END, CASE WHEN NOT %(ok)s THEN now() END, %(err)s,
                   CASE WHEN %(ok)s THEN 0 ELSE 1 END, current_date, 1, CASE WHEN %(rb)s THEN 1 ELSE 0 END)
           ON CONFLICT (source) DO UPDATE SET
             last_ok_at = CASE WHEN %(ok)s THEN now() ELSE source_health.last_ok_at END,
             last_error_at = CASE WHEN NOT %(ok)s THEN now() ELSE source_health.last_error_at END,
             last_error = CASE WHEN NOT %(ok)s THEN %(err)s ELSE source_health.last_error END,
             consecutive_failures = CASE WHEN %(ok)s THEN 0 ELSE source_health.consecutive_failures + 1 END,
             requests_today = CASE WHEN source_health.requests_day = current_date THEN source_health.requests_today + 1 ELSE 1 END,
             requests_day = current_date,
             blocked_by_robots = source_health.blocked_by_robots + CASE WHEN %(rb)s THEN 1 ELSE 0 END""",
        {"s": source, "ok": ok, "err": (error or "")[:500] or None, "rb": robots},
    )


def install() -> None:
    http.health_hook = _hook
