"""Alert rules -> alert_events -> delivery (in-app, webhook, macOS notification).

Kinds:
  watchlist_any       any change (update, transfer, title/price/monetization, removal, milestone) to apps in a list
  app_update          version updates of apps in a list
  transfer            ownership transfers (all apps, or a list)
  developer_new_app   new apps from given developers (or all watched developers)
  saved_search        new games matching a saved search
  installs_milestone  Play install bucket crossed (all games or a list)
  rank_move           an app from a list enters the top N of any tracked chart
  new_ad              new ad creatives for apps in a list
"""
from __future__ import annotations

import json
import logging
import subprocess

import httpx

from .. import config, db

log = logging.getLogger("scout.alerts")
EVENT_KINDS = {
    "watchlist_any": ("version_update", "developer_change", "title_change", "price_change", "monetization_change",
                      "removed", "relisted", "installs_milestone", "icon_change", "screenshots_change"),
    "app_update": ("version_update",),
    "transfer": ("developer_change",),
    "developer_new_app": ("first_seen",),
    "saved_search": ("first_seen",),
    "installs_milestone": ("installs_milestone",),
}
LABEL = {"version_update": "updated", "developer_change": "changed owner", "title_change": "renamed",
         "price_change": "changed price", "monetization_change": "changed monetization", "removed": "was removed",
         "relisted": "is back", "installs_milestone": "crossed an install milestone", "first_seen": "launched",
         "icon_change": "changed icon", "screenshots_change": "changed screenshots"}


def _list_app_ids(list_id: int | None) -> list[int]:
    if not list_id:
        return []
    return [r["app_id"] for r in db.q("SELECT app_id FROM list_items WHERE list_id=%s AND app_id IS NOT NULL", (list_id,))]


def _list_dev_ids(list_id: int | None) -> list[int]:
    if not list_id:
        return []
    return [r["developer_id"] for r in db.q("SELECT developer_id FROM list_items WHERE list_id=%s AND developer_id IS NOT NULL", (list_id,))]


def _event_rule(rule: dict) -> list[dict]:
    p = rule["params"] or {}
    kinds = list(EVENT_KINDS[rule["kind"]])
    sql = """SELECT e.*, a.title, a.platform, a.store_id, a.developer_id FROM app_events e JOIN apps a ON a.id=e.app_id
             WHERE e.id > %s AND e.kind = ANY(%s)"""
    args: list = [rule["cursor_event_id"], kinds]
    if rule["kind"] in ("watchlist_any", "app_update", "new_ad") or (rule["kind"] in ("transfer", "installs_milestone") and p.get("list_id")):
        sql += " AND e.app_id = ANY(%s)"
        args.append(_list_app_ids(p.get("list_id")) or [0])
    if rule["kind"] == "developer_new_app":
        devs = p.get("developer_ids") or _list_dev_ids(p.get("list_id")) or [
            r["id"] for r in db.q("SELECT id FROM developers WHERE watched OR starred")]
        sql += " AND a.developer_id = ANY(%s)"
        args.append(devs or [0])
    if rule["kind"] in ("saved_search", "developer_new_app"):
        sql += " AND a.is_game"
    sql += " ORDER BY e.id LIMIT 500"
    rows = db.q(sql, args)
    if rule["kind"] == "saved_search" and rows:
        from .. import queries
        ss = db.q1("SELECT params FROM saved_searches WHERE id=%s", (p.get("saved_search_id"),))
        if not ss:
            return []
        match = set(queries.match_app_ids(ss["params"], [r["app_id"] for r in rows]))
        rows = [r for r in rows if r["app_id"] in match] + [{"_cursor_only": True, "id": max(r["id"] for r in rows)}]
    return rows


def _deliver(rule: dict, title: str, body: str, link: str, payload: dict) -> None:
    delivery = {}
    if "webhook" in (rule["channels"] or []) and rule.get("webhook_url"):
        try:
            r = httpx.post(rule["webhook_url"], json={"title": title, "body": body, "link": link, **payload}, timeout=10)
            delivery["webhook"] = r.status_code
        except httpx.HTTPError as e:
            delivery["webhook"] = f"error: {e}"
    if "macos" in (rule["channels"] or []) and config.MACOS_NOTIFICATIONS:
        try:
            script = f"display notification {json.dumps(body[:200])} with title {json.dumps(config.BRAND)} subtitle {json.dumps(title[:120])}"
            subprocess.run(["osascript", "-e", script], timeout=10, check=False, capture_output=True)
            delivery["macos"] = "sent"
        except (OSError, subprocess.SubprocessError) as e:
            delivery["macos"] = f"error: {e}"
    db.x("INSERT INTO alert_events(rule_id, user_id, title, body, link, payload, delivery) VALUES (%s,%s,%s,%s,%s,%s,%s)",
         (rule["id"], rule["user_id"], title, body, link, db.j(payload), db.j(delivery)))


def evaluate() -> dict:
    stats = {"rules": 0, "alerts": 0}
    for rule in db.q("SELECT * FROM alert_rules WHERE active"):
        stats["rules"] += 1
        p = rule["params"] or {}
        if rule["kind"] in EVENT_KINDS:
            rows = _event_rule(rule)
            max_id = rule["cursor_event_id"]
            for r in rows:
                max_id = max(max_id, r["id"])
                if r.get("_cursor_only"):
                    continue
                verb = LABEL.get(r["kind"], r["kind"])
                detail = ""
                if r["kind"] == "version_update":
                    detail = f" to {(r['new'] or {}).get('version') or 'a new build'}"
                elif r["kind"] == "developer_change":
                    detail = f": {(r['old'] or {}).get('name')} -> {(r['new'] or {}).get('name')}"
                elif r["kind"] == "installs_milestone":
                    detail = f": {(r['new'] or {}).get('label')}"
                title = f"{r['title']} {verb}{detail}"
                _deliver(rule, rule["name"], title, f"/apps/{r['platform']}/{r['store_id']}",
                         {"event_id": r["id"], "app_id": r["app_id"], "kind": r["kind"]})
                stats["alerts"] += 1
            db.x("UPDATE alert_rules SET cursor_event_id=%s, last_checked_at=now() WHERE id=%s", (max_id, rule["id"]))
        elif rule["kind"] == "rank_move":
            ids = _list_app_ids(p.get("list_id"))
            top_n = int(p.get("top_n", 10))
            rows = db.q(
                """SELECT DISTINCT ON (x.app_id, r.country, r.chart) x.app_id, x.rank, r.country, r.chart, r.category, a.title, a.platform, a.store_id
                   FROM chart_runs r, unnest(r.app_ids) WITH ORDINALITY AS x(app_id, rank) JOIN apps a ON a.id = x.app_id
                   WHERE r.captured_at > coalesce(%s, now() - interval '1 day') AND x.app_id = ANY(%s) AND x.rank <= %s
                   ORDER BY x.app_id, r.country, r.chart, x.rank""", (rule["last_checked_at"], ids or [0], top_n))
            for r in rows:
                # alert once per app + chart while it stays in the top N (re-arm after 3 days without an alert)
                seen = db.val("""SELECT 1 FROM alert_events WHERE rule_id=%s AND payload->>'app_id' = %s
                                  AND payload->>'chart_key' = %s AND created_at > now() - interval '3 days'""",
                              (rule["id"], str(r["app_id"]), f"{r['country']}/{r['chart']}/{r['category']}"))
                if seen:
                    continue
                _deliver(rule, rule["name"], f"{r['title']} is #{r['rank']} in {r['country'].upper()} {r['chart'].replace('_', ' ')}",
                         f"/apps/{r['platform']}/{r['store_id']}",
                         {"app_id": r["app_id"], "rank": r["rank"], "chart_key": f"{r['country']}/{r['chart']}/{r['category']}"})
                stats["alerts"] += 1
            db.x("UPDATE alert_rules SET last_checked_at=now() WHERE id=%s", (rule["id"],))
        elif rule["kind"] == "new_ad":
            ids = _list_app_ids(p.get("list_id"))
            # One alert per game, for creatives first found since the last check that also started recently: the first
            # search of a studio finds a year of ads at once. Ads may be linked to the game's version on the other store.
            rows = db.q("""SELECT a.id AS app_id, a.title, c.network, count(*) AS n FROM ad_creatives c JOIN apps a ON a.id=c.app_id
                           WHERE c.found_at > coalesce(%s, now() - interval '1 day') AND (a.id = ANY(%s) OR a.counterpart_id = ANY(%s))
                             AND coalesce(c.first_seen, current_date) >= current_date - 14
                           GROUP BY a.id, a.title, c.network ORDER BY n DESC""", (rule["last_checked_at"], ids, ids))
            for r in rows:
                _deliver(rule, rule["name"], f"{r['n']} new {r['network'] or ''} ad{'s' if r['n'] > 1 else ''} for {r['title']}".replace("  ", " "),
                         f"/ads?app_id={r['app_id']}&sort=newest", {"app_id": r["app_id"], "network": r["network"], "ads": r["n"]})
                stats["alerts"] += 1
            db.x("UPDATE alert_rules SET last_checked_at=now() WHERE id=%s", (rule["id"],))
    return stats
