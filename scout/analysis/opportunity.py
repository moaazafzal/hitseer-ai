"""Game Opportunity Engine.

Five signals, each stored with its evidence so every score can be checked:
  rising_app       Play install gain per day (exact counter deltas) or App Store rank climb in the last 7 days
  tag_momentum     new releases per mechanic, last 14 days vs the previous 8 weeks
  tag_combo        mechanic pairs that are over-represented among risers / charting games (lift)
  niche_gap        mechanics whose recent games pull high installs but few studios are releasing them
  publisher_focus  which mechanics each publisher shipped in the last 30 days
Scores need history: with less than 7 days of snapshots, rising_app says so instead of guessing.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from itertools import combinations
from statistics import median

from .. import db
from .tags import TAG_BY_SLUG, mechanic_tags


def _name(slug: str) -> str:
    return TAG_BY_SLUG[slug].name if slug in TAG_BY_SLUG else slug


def rising_apps(days: int = 7, limit: int = 150) -> list[dict]:
    android = db.q(
        """WITH w AS (
             SELECT app_id, min(day) AS d0, max(day) AS d1 FROM app_snapshots
             WHERE day >= current_date - %s AND installs_exact IS NOT NULL GROUP BY app_id HAVING count(*) >= 2)
           SELECT a.id, a.title, a.platform, a.tags, a.icon_url, a.released_at, s1.installs_exact AS now_i, s0.installs_exact AS then_i,
                  (w.d1 - w.d0) AS span
           FROM w JOIN app_snapshots s0 ON s0.app_id=w.app_id AND s0.day=w.d0
                  JOIN app_snapshots s1 ON s1.app_id=w.app_id AND s1.day=w.d1
                  JOIN apps a ON a.id=w.app_id
           WHERE a.is_game AND w.d1 > w.d0 AND s1.installs_exact > s0.installs_exact""", (days,))
    out = []
    for r in android:
        gain = r["now_i"] - r["then_i"]
        per_day = gain / max(1, r["span"])
        rel = gain / max(1000, r["then_i"])
        score = math.log10(per_day + 1) + min(3.0, rel * 10)
        out.append({"app_id": r["id"], "title": r["title"], "platform": "android", "tags": r["tags"], "icon_url": r["icon_url"],
                    "score": round(score, 3), "evidence": {"installs_per_day": round(per_day), "gain": gain,
                                                         "days": r["span"], "installs_now": r["now_i"]}})
    ios = db.q(
        """WITH runs AS (
             SELECT id, captured_at, app_ids FROM chart_runs
             WHERE platform='ios' AND chart IN ('top_free','top_grossing') AND category='6014' AND country='us'
               AND captured_at > now() - (%s || ' days')::interval - interval '1 day'),
           ranks AS (
             SELECT r.captured_at, x.app_id, x.rank FROM runs r, unnest(r.app_ids) WITH ORDINALITY AS x(app_id, rank))
           SELECT app_id, min(rank) FILTER (WHERE captured_at > now() - interval '1 day') AS rank_now,
                  min(rank) FILTER (WHERE captured_at < now() - (%s || ' days')::interval + interval '1 day') AS rank_then
           FROM ranks GROUP BY app_id""", (days, days))
    meta = {r["id"]: r for r in db.q("SELECT id, title, tags, icon_url FROM apps WHERE id = ANY(%s)", ([r["app_id"] for r in ios],))}
    for r in ios:
        if r["rank_now"] is None:
            continue
        then = r["rank_then"] or 201
        climb = then - r["rank_now"]
        if climb <= 0:
            continue
        m = meta.get(r["app_id"])
        if not m:
            continue
        score = math.log2(climb + 1) + (100 - r["rank_now"]) / 50
        out.append({"app_id": r["app_id"], "title": m["title"], "platform": "ios", "tags": m["tags"], "icon_url": m["icon_url"],
                    "score": round(score, 3), "evidence": {"rank_now": r["rank_now"], "rank_then": r["rank_then"], "climb": climb,
                                                         "chart": "US top free / grossing, Games"}})
    out.sort(key=lambda x: -x["score"])
    return out[:limit]


def compute() -> dict:
    rows: list[tuple[str, str, str, float, dict]] = []
    risers = rising_apps()
    history_days = db.val("SELECT count(DISTINCT day) FROM app_snapshots") or 0
    for r in risers[:100]:
        rows.append(("rising_app", str(r["app_id"]), r["title"], r["score"], {**r["evidence"], "platform": r["platform"],
                                                                             "tags": r["tags"], "icon_url": r["icon_url"]}))
    # tag momentum
    recent = Counter()
    base = Counter()
    for g in db.q("SELECT tags, released_at >= current_date - 14 AS recent FROM apps WHERE is_game AND released_at >= current_date - 70"):
        (recent if g["recent"] else base).update(mechanic_tags(g["tags"] or []))
    for tag, n in recent.items():
        if n < 3:
            continue
        prev = base[tag] / 4  # 8 weeks -> per 14 days
        ratio = (n + 1) / (prev + 1)
        rows.append(("tag_momentum", tag, f"{_name(tag)}: {n} new games in 14 days", round(math.log2(ratio) + math.log10(n), 3),
                     {"recent_14d": n, "baseline_per_14d": round(prev, 1), "ratio": round(ratio, 2)}))
    # tag combos among risers + charting games
    hot_ids = [r["app_id"] for r in risers[:150]]
    hot = db.q("""SELECT tags FROM apps WHERE id = ANY(%s) OR (best_rank <= 50 AND last_chart_at > now() - interval '3 days')""", (hot_ids,))
    allg = db.q("SELECT tags FROM apps WHERE is_game AND detail_fetched_at IS NOT NULL")
    def pairs(rows_):
        c = Counter()
        for r in rows_:
            c.update(combinations(sorted(set(mechanic_tags(r["tags"] or []))), 2))
        return c
    hp, ap = pairs(hot), pairs(allg)
    n_hot, n_all = max(1, len(hot)), max(1, len(allg))
    for pair, n in hp.items():
        if n < 2:
            continue
        lift = (n / n_hot) / ((ap[pair] or 1) / n_all)
        if lift < 1.2:
            continue
        rows.append(("tag_combo", "+".join(pair), f"{_name(pair[0])} + {_name(pair[1])}", round(math.log2(lift) + math.log10(n + 1), 3),
                     {"hot_games": n, "all_games": ap[pair], "lift": round(lift, 2)}))
    # niche gaps: high median installs, few launches
    per_tag = defaultdict(list)
    for g in db.q("""SELECT tags, installs_min FROM apps WHERE platform='android' AND is_game AND installs_min IS NOT NULL
                     AND released_at >= current_date - 365"""):
        for t in mechanic_tags(g["tags"] or []):
            per_tag[t].append(g["installs_min"])
    for tag, vals in per_tag.items():
        if len(vals) < 3:
            continue
        med = median(vals)
        launches = recent[tag] + base[tag]
        score = math.log10(med + 10) - math.log10(launches + 2)
        rows.append(("niche_gap", tag, f"{_name(tag)}: median {int(med):,} installs, {launches} launches in 10 weeks", round(score, 3),
                     {"median_installs": med, "games_last_year": len(vals), "launches_10w": launches}))
    # publisher focus
    focus = defaultdict(Counter)
    for g in db.q("""SELECT p.name, a.tags FROM apps a JOIN developers d ON d.id=a.developer_id JOIN publishers p ON p.id=d.publisher_id
                     WHERE a.is_game AND a.released_at >= current_date - 30"""):
        focus[g["name"]].update(mechanic_tags(g["tags"] or []))
    for pub, counts in focus.items():
        total = sum(counts.values())
        rows.append(("publisher_focus", pub, f"{pub}: {', '.join(_name(t) for t, _ in counts.most_common(3))}", float(total),
                     {"tags": counts.most_common(10)}))
    with db.tx() as c:
        c.execute("DELETE FROM opportunities WHERE computed_at < now() - interval '30 days'")
        for kind, key, title, score, ev in rows:
            c.execute("INSERT INTO opportunities(kind, key, title, score, evidence) VALUES (%s,%s,%s,%s,%s)",
                      (kind, key, title, score, db.j(ev)))
    return {"rows": len(rows), "risers": len(risers), "snapshot_days": history_days,
            "note": None if history_days >= 7 else f"only {history_days} day(s) of install history; rising_app needs 7"}


def latest(kind: str | None = None, limit: int = 50) -> list[dict]:
    last = db.val("SELECT max(computed_at) FROM opportunities")
    if not last:
        return []
    return db.q("""SELECT * FROM opportunities WHERE computed_at > %s - interval '5 minutes' AND (%s::text IS NULL OR kind=%s)
                   ORDER BY kind, score DESC LIMIT %s""", (last, kind, kind, limit if kind else 1000))
