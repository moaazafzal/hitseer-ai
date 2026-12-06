"""Normalised records -> apps / developers / snapshots / versions / events.

A record is the dict the source adapters return. `full=True` means a complete listing (lookup, Play details,
Steam appdetails): it overwrites fields, writes today's snapshot and runs change detection. Partial records
(RSS rows, list pages) only fill gaps and never trigger change events.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

import psycopg

from . import db
from .analysis import tags as tagging
from .analysis.countries import country_from_address

APP_COLUMNS = [
    "bundle_id", "title", "is_game", "genre", "genre_id", "genres", "store_tags", "price", "currency", "is_free",
    "has_iap", "iap_range", "iap_items", "has_ads", "content_rating", "released_at", "store_updated_at", "version",
    "min_os", "size_bytes", "summary", "description", "release_notes", "icon_url", "header_url", "screenshots",
    "video_url", "store_url", "languages", "rating", "rating_count", "review_count", "histogram", "installs_min",
    "installs_exact", "installs_label",
]
JSON_COLUMNS = {"screenshots", "iap_items"}
REASON_PRIORITY = {"watchlist": 1, "manual": 1, "chart": 2, "dev_watch": 2, "new_feed": 3, "steam": 3, "discovery": 5}
PLAY_BUCKETS = [1_000, 10_000, 100_000, 1_000_000, 10_000_000, 100_000_000, 1_000_000_000]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_dt(d: date | datetime | None) -> datetime | None:
    if d is None:
        return None
    if isinstance(d, datetime):
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    return datetime.combine(d, time(12, 0), tzinfo=timezone.utc)


def _val(col: str, v: Any) -> Any:
    if col in JSON_COLUMNS and v is not None:
        return db.j(v)
    return v


def emit(c: psycopg.Connection, app_id: int, kind: str, occurred_at: datetime | None, old: Any = None,
         new: Any = None, source: str | None = None) -> None:
    c.execute(
        "INSERT INTO app_events(app_id, kind, occurred_at, old, new, source) VALUES (%s,%s,%s,%s,%s,%s)",
        (app_id, kind, occurred_at or _now(), db.j(old) if old is not None else None,
         db.j(new) if new is not None else None, source),
    )


# ------------------------------------------------------------------------------------- developers
def upsert_developer(c: psycopg.Connection, platform: str, dev: dict | None, full: bool) -> int | None:
    if not dev or not dev.get("store_dev_id"):
        return None
    store_dev_id = str(dev["store_dev_id"])
    name = dev.get("name") or store_dev_id
    country = country_from_address(dev.get("address")) if dev.get("address") else None
    row = c.execute(
        """
        INSERT INTO developers(platform, store_dev_id, name, website, email, address, privacy_url, country,
                               country_source, extra, last_fetched_at)
        VALUES (%(p)s, %(id)s, %(name)s, %(web)s, %(email)s, %(addr)s, %(priv)s, %(country)s,
                CASE WHEN %(country)s::text IS NOT NULL THEN 'address' END, %(extra)s,
                CASE WHEN %(full)s THEN now() END)
        ON CONFLICT (platform, store_dev_id) DO UPDATE SET
            name = CASE WHEN %(full)s THEN EXCLUDED.name ELSE developers.name END,
            website = coalesce(EXCLUDED.website, developers.website),
            email = coalesce(EXCLUDED.email, developers.email),
            address = coalesce(EXCLUDED.address, developers.address),
            privacy_url = coalesce(EXCLUDED.privacy_url, developers.privacy_url),
            country = CASE WHEN developers.country_source = 'manual' THEN developers.country
                           ELSE coalesce(EXCLUDED.country, developers.country) END,
            country_source = CASE WHEN developers.country_source = 'manual' THEN 'manual'
                                  WHEN EXCLUDED.country IS NOT NULL THEN 'address' ELSE developers.country_source END,
            extra = developers.extra || EXCLUDED.extra,
            last_fetched_at = coalesce(EXCLUDED.last_fetched_at, developers.last_fetched_at)
        RETURNING id
        """,
        {"p": platform, "id": store_dev_id, "name": name, "web": dev.get("website"), "email": dev.get("email"),
         "addr": dev.get("address"), "priv": dev.get("privacy_url"), "country": country,
         "extra": db.j(dev.get("extra") or {}), "full": full},
    ).fetchone()
    return row["id"]


# -------------------------------------------------------------------------------------------- apps
def _offer_tags(rec: dict) -> list[str]:
    out = []
    if rec.get("is_free") is True:
        out.append("free")
    elif rec.get("is_free") is False:
        out.append("paid")
    if rec.get("has_iap"):
        out.append("iap")
    if rec.get("has_ads") is True:
        out.append("ads")
    elif rec.get("has_ads") is False and rec.get("platform") == "android":
        out.append("no_ads")
    text = " ".join(str(x.get("name", "")) for x in rec.get("iap_items") or []) + " " + (rec.get("description") or "")[:4000]
    low = text.lower()
    if any(k in low for k in ("subscription", "subscribe", "auto-renew", "vip pass", "weekly pass", "season pass")):
        out.append("subscription")
    return out


def _shot_hash(shots: list | None) -> str | None:
    if not shots:
        return None
    return hashlib.md5(json.dumps(sorted(shots)).encode()).hexdigest()


def upsert_app(rec: dict, reason: str | None = None) -> tuple[int, list[str]]:
    """Insert or update one app. Returns (app_id, event kinds emitted)."""
    with db.tx() as c:
        return _upsert_app(c, rec, reason)


def _upsert_app(c: psycopg.Connection, rec: dict, reason: str | None) -> tuple[int, list[str]]:
    platform, store_id = rec["platform"], str(rec["store_id"])
    full = bool(rec.get("full"))
    events: list[str] = []
    dev_id = upsert_developer(c, platform, rec.get("developer"), full)
    existing = c.execute("SELECT * FROM apps WHERE platform=%s AND store_id=%s FOR UPDATE", (platform, store_id)).fetchone()
    prio = REASON_PRIORITY.get(reason or "", 5)
    now = _now()
    src = rec.get("source")
    extra = dict(rec.get("extra") or {})
    if full and rec.get("market"):
        extra["market"] = rec["market"]  # storefront of the stored title / price / currency
    if existing is not None and (existing.get("extra") or {}).get("storefront"):
        extra.pop("storefront", None)  # sticky: a chart in another country must not move the lookup market
    rec = {**rec, "extra": extra}

    if existing is None:
        cols = ["platform", "store_id", "developer_id", "tracked_reasons", "priority"]
        vals: list[Any] = [platform, store_id, dev_id, [reason] if reason else [], prio]
        for col in APP_COLUMNS:
            if rec.get(col) is not None:
                cols.append(col)
                vals.append(_val(col, rec[col]))
        if "title" not in cols:
            cols.append("title")
            vals.append(store_id)
        if full:
            cols.append("detail_fetched_at")
            vals.append(now)
        if rec.get("extra"):
            cols.append("extra")
            vals.append(db.j(rec["extra"]))
        ph = ",".join(["%s"] * len(vals))
        app_id = c.execute(f"INSERT INTO apps({','.join(cols)}) VALUES ({ph}) RETURNING id", vals).fetchone()["id"]
        emit(c, app_id, "first_seen", now, None, {"title": rec.get("title"), "reason": reason}, src)
        events.append("first_seen")
        rel = rec.get("released_at")
        if rel and rel >= (date.today() - timedelta(days=21)):
            emit(c, app_id, "new_release", _as_dt(rel), None, {"title": rec.get("title"), "version": rec.get("version")}, src)
            events.append("new_release")
        if full and rec.get("version"):
            _version(c, app_id, rec)
            if _store_reported_update(c, app_id, rec):
                events.append("version_update")
    else:
        app_id = existing["id"]
        if full:
            events += _detect_changes(c, existing, rec, dev_id)
        sets, vals = [], []
        for col in APP_COLUMNS:
            v = rec.get(col)
            if v is None:
                continue
            if not full and existing.get(col) is not None:
                continue  # partial rows never overwrite
            sets.append(f"{col}=%s")
            vals.append(_val(col, v))
        if dev_id and (full or existing["developer_id"] is None):
            sets.append("developer_id=%s")
            vals.append(dev_id)
        if full:
            sets.append("detail_fetched_at=now()")
            if existing["status"] == "removed":
                sets.append("status='active'")
                emit(c, app_id, "relisted", now, None, {"title": rec.get("title")}, src)
                events.append("relisted")
        if rec.get("extra"):
            sets.append("extra = apps.extra || %s")
            vals.append(db.j(rec["extra"]))
        if reason and reason not in (existing["tracked_reasons"] or []):
            sets.append("tracked_reasons = array_append(tracked_reasons, %s)")
            vals.append(reason)
        if prio < existing["priority"]:
            sets.append("priority=%s")
            vals.append(prio)
        if sets:
            c.execute(f"UPDATE apps SET {', '.join(sets)} WHERE id=%s", [*vals, app_id])

    if full:
        _snapshot(c, app_id, rec)
        merged = c.execute("SELECT * FROM apps WHERE id=%s", (app_id,)).fetchone()
        rule_tags = tagging.tags_for(merged)
        c.execute("DELETE FROM app_tag_sources WHERE app_id=%s AND source IN ('rule','store')", (app_id,))
        for tag, source in rule_tags:
            c.execute("INSERT INTO app_tag_sources(app_id, tag, source) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                      (app_id, tag, source))
        c.execute(
            f"""UPDATE apps SET tags = {tagging.TAGS_EXPR}, offer_tags = %s WHERE id=%s""",
            (app_id, _offer_tags({**merged, **rec}), app_id),
        )
        if dev_id and rec.get("is_game"):
            c.execute("UPDATE developers SET is_game_dev=true WHERE id=%s AND NOT is_game_dev", (dev_id,))
    _link_counterpart(c, app_id, platform, store_id, rec.get("bundle_id"))
    return app_id, events


def _detect_changes(c: psycopg.Connection, old: dict, rec: dict, dev_id: int | None) -> list[str]:
    app_id, src, out = old["id"], rec.get("source"), []
    when = rec.get("store_updated_at") or _now()
    if rec.get("version") and old.get("version") and rec["version"] != old["version"]:
        emit(c, app_id, "version_update", when, {"version": old["version"]},
             {"version": rec["version"], "notes": (rec.get("release_notes") or "")[:4000]}, src)
        out.append("version_update")
        _version(c, app_id, rec)
    elif (rec.get("store_updated_at") and old.get("store_updated_at")
          and rec["store_updated_at"] - old["store_updated_at"] > timedelta(minutes=30)):
        emit(c, app_id, "version_update", when, {"updated": old["store_updated_at"].isoformat()},
             {"updated": rec["store_updated_at"].isoformat(), "version": rec.get("version")}, src)
        out.append("version_update")
    elif rec.get("version") and not old.get("version"):
        _version(c, app_id, rec)
        if _store_reported_update(c, app_id, rec):
            out.append("version_update")
    # App Store titles, prices and currencies are per storefront: compare them only within the same market.
    same_market = old["platform"] != "ios" or (
        bool((old.get("extra") or {}).get("market")) and (old.get("extra") or {}).get("market") == rec.get("market"))
    if same_market and rec.get("title") and old.get("title") and rec["title"] != old["title"]:
        emit(c, app_id, "title_change", _now(), {"title": old["title"]}, {"title": rec["title"]}, src)
        out.append("title_change")
    if dev_id and old.get("developer_id") and dev_id != old["developer_id"]:
        prev = c.execute("SELECT id, name, store_dev_id FROM developers WHERE id=%s", (old["developer_id"],)).fetchone()
        nxt = c.execute("SELECT id, name, store_dev_id FROM developers WHERE id=%s", (dev_id,)).fetchone()
        emit(c, app_id, "developer_change", _now(), prev, nxt, src)
        out.append("developer_change")
    if (same_market and rec.get("price") is not None and old.get("price") is not None
            and float(rec["price"]) != float(old["price"])):
        emit(c, app_id, "price_change", _now(), {"price": float(old["price"])}, {"price": float(rec["price"]), "currency": rec.get("currency")}, src)
        out.append("price_change")
    for col in ("has_iap", "has_ads"):
        if rec.get(col) is not None and old.get(col) is not None and rec[col] != old[col]:
            emit(c, app_id, "monetization_change", _now(), {col: old[col]}, {col: rec[col]}, src)
            out.append("monetization_change")
    if old["platform"] == "android":
        if rec.get("icon_url") and old.get("icon_url") and rec["icon_url"] != old["icon_url"]:
            emit(c, app_id, "icon_change", _now(), {"icon_url": old["icon_url"]}, {"icon_url": rec["icon_url"]}, src)
            out.append("icon_change")
        if rec.get("screenshots") and _shot_hash(rec["screenshots"]) != _shot_hash(old.get("screenshots")) and old.get("screenshots"):
            emit(c, app_id, "screenshots_change", _now(), {"count": len(old["screenshots"])}, {"count": len(rec["screenshots"])}, src)
            out.append("screenshots_change")
        new_i, old_i = rec.get("installs_min"), old.get("installs_min")
        if new_i and old_i and new_i > old_i:
            crossed = [b for b in PLAY_BUCKETS if old_i < b <= new_i]
            if crossed:
                emit(c, app_id, "installs_milestone", _now(), {"installs": old_i}, {"installs": new_i, "label": rec.get("installs_label")}, src)
                out.append("installs_milestone")
    return out


STORE_UPDATE_DAYS = 30


def _store_reported_update(c: psycopg.Connection, app_id: int, rec: dict) -> bool:
    """First full record of an app: when the store says its current version came out after the first release and
    within STORE_UPDATE_DAYS, that is a real update (store date + version). The previous version is unknown, so the
    event carries first_seen=True and no old version."""
    upd, rel = _as_dt(rec.get("store_updated_at")), _as_dt(rec.get("released_at"))
    if not (upd and rec.get("version")) or upd < _now() - timedelta(days=STORE_UPDATE_DAYS):
        return False
    if rel is None or upd - rel < timedelta(days=1):
        return False
    emit(c, app_id, "version_update", upd, None,
         {"version": rec["version"], "notes": (rec.get("release_notes") or "")[:4000], "first_seen": True}, rec.get("source"))
    return True


def _version(c: psycopg.Connection, app_id: int, rec: dict) -> None:
    c.execute(
        """INSERT INTO app_versions(app_id, version, released_at, notes, min_os, size_bytes, source)
           VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (app_id, version) DO UPDATE SET
           notes = coalesce(EXCLUDED.notes, app_versions.notes), released_at = coalesce(app_versions.released_at, EXCLUDED.released_at)""",
        (app_id, rec["version"], rec.get("store_updated_at"), (rec.get("release_notes") or None),
         rec.get("min_os"), rec.get("size_bytes"), rec.get("source") or "unknown"),
    )


def _snapshot(c: psycopg.Connection, app_id: int, rec: dict) -> None:
    metrics = dict(rec.get("metrics") or {})
    if rec.get("histogram"):
        metrics["histogram"] = rec["histogram"]
    c.execute(
        """INSERT INTO app_snapshots(app_id, day, rating, rating_count, review_count, installs_min, installs_exact,
                                     price, version, metrics)
           VALUES (%s, current_date, %s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (app_id, day) DO UPDATE SET captured_at=now(),
             rating=coalesce(EXCLUDED.rating, app_snapshots.rating),
             rating_count=coalesce(EXCLUDED.rating_count, app_snapshots.rating_count),
             review_count=coalesce(EXCLUDED.review_count, app_snapshots.review_count),
             installs_min=coalesce(EXCLUDED.installs_min, app_snapshots.installs_min),
             installs_exact=coalesce(EXCLUDED.installs_exact, app_snapshots.installs_exact),
             price=coalesce(EXCLUDED.price, app_snapshots.price),
             version=coalesce(EXCLUDED.version, app_snapshots.version),
             metrics=app_snapshots.metrics || EXCLUDED.metrics""",
        (app_id, rec.get("rating"), rec.get("rating_count"), rec.get("review_count"), rec.get("installs_min"),
         rec.get("installs_exact"), rec.get("price"), rec.get("version"), db.j(metrics)),
    )


def _link_counterpart(c: psycopg.Connection, app_id: int, platform: str, store_id: str, bundle: str | None) -> None:
    """The same id on both stores is the same game; studios often write it with other capitals on iOS."""
    if platform == "ios" and bundle:
        other = c.execute("""SELECT id FROM apps WHERE platform='android' AND lower(store_id)=lower(%s)
                             ORDER BY store_id=%s DESC LIMIT 1""", (bundle, bundle)).fetchone()
    elif platform == "android":
        other = c.execute("""SELECT id FROM apps WHERE platform='ios' AND lower(bundle_id)=lower(%s)
                             ORDER BY bundle_id=%s DESC LIMIT 1""", (store_id, store_id)).fetchone()
    else:
        return
    if other:
        c.execute("UPDATE apps SET counterpart_id=%s WHERE id=%s AND counterpart_id IS DISTINCT FROM %s", (other["id"], app_id, other["id"]))
        c.execute("UPDATE apps SET counterpart_id=%s WHERE id=%s AND counterpart_id IS DISTINCT FROM %s", (app_id, other["id"], app_id))


def mark_removed(app_id: int, source: str) -> None:
    with db.tx() as c:
        row = c.execute("UPDATE apps SET status='removed', detail_fetched_at=now() WHERE id=%s AND status<>'removed' RETURNING title", (app_id,)).fetchone()
        if row:
            emit(c, app_id, "removed", _now(), None, {"title": row["title"]}, source)


def apply_page(app_id: int, page: dict) -> None:
    """Merge App Store web-page extras (IAP list, histogram, preview videos) into an iOS app."""
    from .sources.apple import PAGE_PARSER_VERSION, iap_range

    videos = page.get("videos")  # None: the page had no media shelf, keep what we have
    extra = {"page_info": page.get("info", {}), "similar": page.get("similar", [])[:20],
             "more_by_developer": page.get("more_by_developer", [])[:20], "page_v": PAGE_PARSER_VERSION}
    if videos is not None:
        extra["videos"] = videos
    with db.tx() as c:
        c.execute(
            """UPDATE apps SET iap_items = coalesce(%s, iap_items), has_iap = coalesce(%s, has_iap),
                   iap_range = coalesce(%s, iap_range), histogram = coalesce(%s, histogram),
                   video_url = CASE WHEN %s THEN %s ELSE video_url END,
                   page_fetched_at = now(), extra = extra || %s WHERE id=%s""",
            (db.j(page["iap_items"]) if page.get("iap_items") else None, page.get("has_iap"),
             iap_range(page.get("iap_items") or []), page.get("histogram"),
             videos is not None, videos[0]["url"] if videos else None, db.j(extra), app_id),
        )
        if page.get("histogram"):
            c.execute("UPDATE app_snapshots SET metrics = metrics || %s WHERE app_id=%s AND day=current_date",
                      (db.j({"histogram": page["histogram"]}), app_id))
        row = c.execute("SELECT * FROM apps WHERE id=%s", (app_id,)).fetchone()
        c.execute("UPDATE apps SET offer_tags=%s WHERE id=%s", (_offer_tags(row), app_id))


def record_chart(platform: str, country: str, chart: str, category: str, app_ids: list[int], source: str) -> int:
    with db.tx() as c:
        run_id = c.execute(
            "INSERT INTO chart_runs(platform, country, chart, category, source, app_ids) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
            (platform, country, chart, category, source, app_ids),
        ).fetchone()["id"]
        if chart.startswith("top_") and app_ids:
            c.execute(
                """UPDATE apps a SET last_chart_at = now(),
                       best_rank = LEAST(coalesce(a.best_rank, 100000), r.rank)
                   FROM unnest(%s::bigint[]) WITH ORDINALITY AS r(app_id, rank) WHERE a.id = r.app_id""",
                (app_ids,),
            )
    return run_id


def save_reviews(app_id: int, rows: list[dict]) -> int:
    n = 0
    with db.tx() as c:
        for r in rows:
            if not r.get("source_review_id"):
                continue
            n += c.execute(
                """INSERT INTO reviews(app_id, source_review_id, country, author, rating, title, body, version, created_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                (app_id, r["source_review_id"], r.get("country"), r.get("author"), r.get("rating"), r.get("title"),
                 r.get("body"), r.get("version"), r.get("created_at")),
            ).rowcount
    return n
