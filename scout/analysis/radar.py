"""Daily Radar: every new game of a day, scored, with 'Worth a look' picks and plain-language reasons."""
from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from itertools import combinations

from .. import db
from .tags import TAG_BY_SLUG, mechanic_tags


def _pairs(tags: list[str]) -> list[tuple[str, str]]:
    m = sorted(set(mechanic_tags(tags)))
    return list(combinations(m, 2))


def build(day: date) -> dict:
    games = db.q(
        """SELECT a.id, a.platform, a.title, a.tags, a.genre, a.has_ads, a.has_iap, a.video_url, a.screenshots,
                  a.installs_min, a.rating_count, a.best_rank, a.icon_url, a.store_id, a.counterpart_id,
                  d.id AS dev_id, d.name AS developer, d.starred, d.country, d.game_count, d.publisher_id, p.name AS publisher
           FROM apps a LEFT JOIN developers d ON d.id = a.developer_id LEFT JOIN publishers p ON p.id = d.publisher_id
           WHERE a.is_game AND a.platform IN ('ios','android') AND a.released_at = %s""", (day,))
    history = db.q(
        """SELECT tags FROM apps WHERE is_game AND released_at BETWEEN %s AND %s""",
        (day - timedelta(days=120), day - timedelta(days=1)))
    pair_freq: Counter = Counter()
    for h in history:
        pair_freq.update(_pairs(h["tags"] or []))
    scored = []
    for g in games:
        score, reasons = 0.0, []
        if g["publisher"]:
            score += 3
            reasons.append(f"Linked publisher: {g['publisher']}")
        elif g["starred"]:
            score += 3
            reasons.append("New release from a Starred studio")
        rare = [p for p in _pairs(g["tags"] or []) if pair_freq[p] <= 2]
        if rare:
            a, b = rare[0]
            score += 2
            reasons.append(f"Pairs {TAG_BY_SLUG[a].name} + {TAG_BY_SLUG[b].name} tags")
        if "hybrid_casual" in (g["tags"] or []):
            score += 1.5
            reasons.append("Ads + IAP casual (hybrid-casual heuristic)")
        if g["best_rank"]:
            score += 2
            reasons.append(f"Already charting (best rank #{g['best_rank']})")
        if g["platform"] == "android" and (g["installs_min"] or 0) >= 1000:
            score += 2
            reasons.append(f"{g['installs_min']:,}+ Play installs already")
        if g["counterpart_id"]:
            score += 0.5
            reasons.append("Launched on both stores")
        if g["video_url"]:
            score += 0.5
        if (g["game_count"] or 0) >= 3:
            score += 1
            reasons.append(f"Studio has {g['game_count']} games")
        scored.append({
            "app_id": g["id"], "platform": g["platform"], "title": g["title"], "developer": g["developer"],
            "country": g["country"], "publisher": g["publisher"], "tags": g["tags"], "genre": g["genre"],
            "icon_url": g["icon_url"], "score": round(score, 2), "reasons": reasons,
        })
    scored.sort(key=lambda x: -x["score"])
    picks = [s for s in scored if s["reasons"]][:3]
    tag_counts = Counter(t for g in games for t in mechanic_tags(g["tags"] or []))
    stats = {
        "total": len(games),
        "ios": sum(g["platform"] == "ios" for g in games),
        "android": sum(g["platform"] == "android" for g in games),
        "genres": Counter(g["genre"] or "Unknown" for g in games).most_common(12),
        "tags": tag_counts.most_common(15),
        "publisher_launches": Counter(g["publisher"] for g in games if g["publisher"]).most_common(10),
        "updates": db.val("SELECT count(*) FROM app_events e JOIN apps a ON a.id=e.app_id WHERE a.is_game AND e.kind='version_update' AND e.occurred_at::date = %s", (day,)),
        "transfers": db.val("SELECT count(*) FROM app_events WHERE kind='developer_change' AND detected_at::date = %s", (day,)),
        "all": scored[:300],
    }
    db.x("""INSERT INTO radar_days(day, stats, picks) VALUES (%s,%s,%s)
            ON CONFLICT (day) DO UPDATE SET generated_at=now(), stats=EXCLUDED.stats, picks=EXCLUDED.picks""",
         (day, db.j(stats), db.j(picks)))
    return {"games": len(games), "picks": len(picks)}
