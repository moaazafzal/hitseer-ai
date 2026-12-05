"""AI tasks: playground Q&A, idea generator, GDD writer, art-style brief, AI tagging, radar digest.

Each task builds its evidence from the database first, so answers can be checked against the rows they used.
"""
from __future__ import annotations

import json
import shutil
import uuid
from datetime import date
from typing import Any

from .. import config, db, queries
from ..analysis import opportunity
from ..analysis.tags import TAGS, TAGS_EXPR
from . import provider

IDEA_SCHEMA = {
    "type": "object",
    "properties": {
        "ideas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "pitch": {"type": "string"},
                    "core_loop": {"type": "string"},
                    "mechanics": {"type": "array", "items": {"type": "string"}},
                    "theme": {"type": "string"},
                    "twist": {"type": "string"},
                    "why_now": {"type": "string"},
                    "monetization": {"type": "string"},
                    "scope": {"type": "string"},
                    "risks": {"type": "array", "items": {"type": "string"}},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "references": {
                        "type": "array",
                        "items": {"type": "object",
                                  "properties": {"app_id": {"type": "integer"}, "title": {"type": "string"}, "why": {"type": "string"}},
                                  "required": ["title"]},
                    },
                },
                "required": ["title", "pitch", "core_loop", "why_now", "tags", "references"],
            },
        }
    },
    "required": ["ideas"],
}

TAG_SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "properties": {"app_id": {"type": "integer"}, "tags": {"type": "array", "items": {"type": "string"}},
                       "confidence": {"type": "number"}},
        "required": ["app_id", "tags"]}}},
    "required": ["items"],
}


def _slim(row: dict, keys=("id", "platform", "title", "developer", "publisher", "genre", "tags", "released_at",
                           "rating_count", "installs_exact", "best_rank")) -> dict:
    return {k: (str(row[k]) if isinstance(row.get(k), date) else row.get(k)) for k in keys if row.get(k) not in (None, [], "")}


def _dump(x: Any) -> str:
    return json.dumps(x, default=str, ensure_ascii=False)


# ------------------------------------------------------------------------------------------ playground
def ask(question: str, user_id: int | None = None) -> dict:
    system = (f"Answer the user's question about the game market with the {config.BRAND} tools (mcp__scout__*). "
              "Look the data up; do not answer from memory when the database can answer. Keep it short: a direct "
              "answer, then a compact markdown table or list when it helps, then one line on data limits if any. "
              "Refer to games as 'Title (id 123)'.")
    return provider.run("ask", question, system=system, user_id=user_id, inp={"question": question})


# ------------------------------------------------------------------------------------------ ideas
def idea_evidence(focus: str = "", platform: str = "") -> dict:
    opp = opportunity.latest(None, 1000)
    pick = lambda kind, n: [{k: o[k] for k in ("title", "score", "evidence")} for o in opp if o["kind"] == kind][:n]  # noqa: E731
    p = {"platform": platform} if platform else {}
    if focus:
        p["q"] = focus
    launches = queries.search_apps({**p, "released_within_days": 21, "starred_studios": True, "sort": "released"}, 40)["items"]
    charting = queries.search_apps({**p, "charting": True, "sort": "rank"}, 60)["items"]
    risers = queries.install_movers(7, 25)
    return {
        "tag_combos": pick("tag_combo", 15),
        "niche_gaps": pick("niche_gap", 12),
        "tag_momentum": pick("tag_momentum", 12),
        "rising_apps": pick("rising_app", 15),
        "publisher_focus": pick("publisher_focus", 10),
        "publisher_launches_21d": [_slim(a) for a in launches],
        "charting_now": [_slim(a) for a in charting],
        "android_install_risers": [_slim(a) for a in risers],
    }


def generate_ideas(focus: str = "", platform: str = "", count: int = 5, constraints: str = "",
                   user_id: int | None = None) -> dict:
    count = max(1, min(int(count), 10))
    evidence = idea_evidence(focus, platform)
    prompt = (
        f"Generate {count} ORIGINAL mobile game ideas from this market evidence.\n"
        f"Focus: {focus or 'any casual / hybrid-casual / puzzle genre'}. Platform: {platform or 'iOS + Android'}.\n"
        f"Constraints: {constraints or 'small team (1-3 people), 4-8 weeks to a testable build, Unity'}.\n\n"
        "Rules: every idea must be its own game: do not reuse another game's name, characters, art, levels or exact "
        "rule set. Use the evidence to justify timing (why now) and cite the apps that support it in references "
        "(app_id + title from the evidence). Prefer a known proven loop plus one clear twist. tags: use short "
        "lowercase mechanic words.\n\nEVIDENCE (JSON):\n" + _dump(evidence)
    )
    system = "You are a senior mobile game designer and market analyst. Return only the JSON asked for."
    res = provider.run("ideas", prompt, system=system, user_id=user_id, use_db_tools=False, json_schema=IDEA_SCHEMA,
                       inp={"focus": focus, "platform": platform, "count": count, "constraints": constraints},
                       evidence=evidence)
    ideas = (res.get("json") or {}).get("ideas") if res["status"] == "done" else None
    if res["status"] == "done" and ideas is None:
        try:
            ideas = json.loads(res["text"]).get("ideas")
        except Exception:  # noqa: BLE001
            ideas = None
    saved = []
    for it in ideas or []:
        iid = db.val("""INSERT INTO ideas(run_id, title, pitch, body, tags, references_) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
                     (res["run_id"], it.get("title"), it.get("pitch"), db.j(it), [str(t)[:40] for t in it.get("tags") or []][:12],
                      db.j(it.get("references") or [])))
        saved.append(iid)
    return {**res, "idea_ids": saved}


# ------------------------------------------------------------------------------------------ GDD
def gdd(idea_id: int, user_id: int | None = None) -> dict:
    idea = db.q1("SELECT * FROM ideas WHERE id=%s", (idea_id,))
    if not idea:
        raise ValueError("idea not found")
    prompt = (
        f"Write a game design document (markdown) for this idea. Use the {config.BRAND} tools to look at the referenced "
        "apps (get_app, app_timeline, app_reviews, similar_apps) and ground the market section, monetisation and KPI "
        "targets in what you find. The design must stay original (no copied names, characters, levels or art).\n"
        "Sections: 1 Overview (one-liner, pillars), 2 Market evidence (cite app ids), 3 Core loop, 4 Mechanics and rules, "
        "5 Level / content plan (first 30 levels outline, difficulty curve), 6 Meta and progression, 7 Monetisation "
        "(ads placements, IAP list with price points), 8 Art direction, 9 Audio, 10 UX and onboarding (FTUE steps), "
        "11 Tech (Unity, data-driven levels, analytics events), 12 KPI targets (D1/D7, session length, ARPDAU range, "
        "labelled as targets), 13 Milestones for a 6-week build, 14 Risks and tests (CPI test plan).\n\n"
        f"IDEA (JSON):\n{_dump(idea['body'])}"
    )
    system = "You are a senior game designer writing a practical GDD for a small studio."
    res = provider.run("gdd", prompt, system=system, user_id=user_id, inp={"idea_id": idea_id}, timeout=900)
    if res["status"] == "done":
        db.x("UPDATE ideas SET gdd_run_id=%s WHERE id=%s", (res["run_id"], idea_id))
    return res


# ------------------------------------------------------------------------------------------ art style
def art_style(app_id: int, user_id: int | None = None, max_images: int = 5) -> dict:
    from .. import http
    app = db.q1("SELECT id, title, platform, screenshots, icon_url FROM apps WHERE id=%s", (app_id,))
    if not app:
        raise ValueError("app not found")
    urls = [u for u in (app["screenshots"] or []) if isinstance(u, str)][:max_images]
    if app.get("icon_url"):
        urls.append(app["icon_url"])
    if shutil.disk_usage(config.AI_WORKSPACE).free / 1e9 < config.DISK_MIN_FREE_GB:
        return {"status": "failed", "error": "disk guard: not enough free space", "text": "", "json": None}
    work = config.AI_WORKSPACE / "art" / uuid.uuid4().hex[:12]
    work.mkdir(parents=True, exist_ok=True)
    files = []
    try:
        for i, u in enumerate(urls):
            try:
                r = http.fetch(u, "generic")
            except http.HttpError:
                continue
            ctype = r.headers.get("content-type", "")
            ext = ".png" if "png" in ctype else ".webp" if "webp" in ctype else ".jpg"
            if not ctype.startswith("image/") or len(r.content) > 8_000_000:
                continue
            f = work / f"{'icon' if u == app.get('icon_url') else f'shot{i + 1}'}{ext}"
            f.write_bytes(r.content)
            files.append(f.name)
        if not files:
            return {"status": "failed", "error": "no screenshots could be downloaded", "text": "", "json": None}
        prompt = (
            f"Read these image files in {work} with the Read tool: {', '.join(files)}. They are store screenshots and the "
            f"icon of the game '{app['title']}'.\nWrite: 1) Art style breakdown: rendering style (2D/3D, flat, toon, "
            "realistic), camera and perspective, palette (list 6-8 hex colours you observe), lighting, character and prop "
            "proportions, UI style (buttons, fonts, HUD layout), VFX, screenshot/store-art composition. 2) What makes it "
            "read well on a phone. 3) An art brief for an ORIGINAL game aimed at the same audience: a different setting, "
            "characters and palette, with 5 image-generation prompts (icon, hero character, gameplay screen, UI kit, "
            "store screenshot). Do not ask to copy this game's characters, logo or assets."
        )
        system = "You are an art director for mobile games."
        return provider.run("art_style", prompt, system=system, user_id=user_id, use_db_tools=False, read_dirs=[work],
                            inp={"app_id": app_id, "images": files})
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ------------------------------------------------------------------------------------------ AI tagging
def ai_tag(limit: int = 40, user_id: int | None = None) -> dict:
    """Tag games the rules could not place (no mechanic tag). Tags must come from the known tag list."""
    known = {t.slug: t.name for t in TAGS if t.kind in ("mechanic", "theme")}
    rows = db.q("""SELECT a.id, a.title, a.genre, a.store_tags, left(coalesce(a.description, ''), 700) AS description
                   FROM apps a WHERE a.is_game AND a.detail_fetched_at IS NOT NULL
                     AND NOT EXISTS (SELECT 1 FROM app_tag_sources s WHERE s.app_id=a.id AND s.source IN ('ai','manual'))
                     AND cardinality(array_remove(a.tags, 'puzzle')) = 0
                   ORDER BY a.best_rank ASC NULLS LAST, a.rating_count DESC NULLS LAST LIMIT %s""", (limit,))
    if not rows:
        return {"status": "done", "tagged": 0, "note": "nothing to tag"}
    prompt = ("Tag each game with 1-4 tags from this list only (slug: name):\n" + _dump(known) +
              "\nUse only slugs from the list. Skip a game (empty tags) when unsure. confidence 0-1.\n\nGAMES (JSON):\n" +
              _dump(rows))
    res = provider.run("ai_tag", prompt, system="You classify mobile games by gameplay mechanic and theme.",
                       user_id=user_id, use_db_tools=False, json_schema=TAG_SCHEMA, inp={"app_ids": [r["id"] for r in rows]})
    items = (res.get("json") or {}).get("items") or []
    ids = {r["id"] for r in rows}
    n = 0
    with db.conn() as c:
        for it in items:
            aid = it.get("app_id")
            tags = [t for t in it.get("tags") or [] if t in known]
            if aid not in ids or not tags:
                continue
            conf = float(it.get("confidence") or 0.6)
            with c.transaction():
                for t in tags[:4]:
                    c.execute("""INSERT INTO app_tag_sources(app_id, tag, source, confidence) VALUES (%s,%s,'ai',%s)
                                 ON CONFLICT DO NOTHING""", (aid, t, conf))
                c.execute(f"UPDATE apps SET tags = {TAGS_EXPR} WHERE id=%s", (aid, aid))
            n += 1
    return {"status": res["status"], "run_id": res["run_id"], "tagged": n, "asked": len(rows), "error": res.get("error")}


# ------------------------------------------------------------------------------------------ radar digest
def radar_digest(day: date | str | None = None) -> dict:
    row = db.q1("SELECT * FROM radar_days WHERE day=%s", (day,)) if day else db.q1("SELECT * FROM radar_days ORDER BY day DESC LIMIT 1")
    if not row:
        return {"status": "skipped", "note": "no radar"}
    stats = {k: v for k, v in (row["stats"] or {}).items() if k != "all"}
    pack = {"day": str(row["day"]), "stats": stats, "picks": row["picks"],
            "top_new": [{k: x.get(k) for k in ("app_id", "title", "developer", "publisher", "tags", "reasons", "score")}
                        for x in (row["stats"] or {}).get("all", [])[:30]]}
    prompt = ("Write the Daily Radar digest for a small mobile game studio: 4-6 short bullets (what launched, which "
              "publishers moved, notable mechanics or themes, anything worth testing), then one line 'Worth a look:' "
              "with up to 3 titles and ids. Facts only from this JSON:\n" + _dump(pack))
    res = provider.run("radar_digest", prompt, system="You write crisp market digests.", use_db_tools=False,
                       inp={"day": str(row["day"])}, timeout=300)
    if res["status"] == "done" and res["text"]:
        db.x("UPDATE radar_days SET summary=%s WHERE day=%s", (res["text"], row["day"]))
    return {"status": res["status"], "run_id": res["run_id"], "day": str(row["day"])}
