"""The online version's data (scout/static_export.py, Docs/CLOUD.md): the files the web app reads, and nothing private."""
from __future__ import annotations

import json

import pytest

from conftest import ADMIN_PASSWORD, android_record, ios_record
from scout import db, ingest, static_export


@pytest.fixture
def exported(clean, tmp_path):
    ios_id, _ = ingest.upsert_app(ios_record())
    and_id, _ = ingest.upsert_app(android_record())
    ingest.upsert_app(ios_record(version="1.1.0", release_notes="Bug fixes."))  # a version_update event
    ingest.record_chart("ios", "us", "top_free", "6014", [ios_id], "itunes_rss")
    ingest.record_chart("ios", "us", "top_free", "6014", [ios_id], "itunes_rss")
    dev_id = db.val("SELECT developer_id FROM apps WHERE id=%s", (ios_id,))
    db.x("""UPDATE developers SET phone='+32 470 00 00 01', address='Main Street 1',
            extra = coalesce(extra, '{}'::jsonb) || '{"publisher_manual": true, "publisher_manual_by": "owner-name"}'::jsonb
            WHERE id=%s""", (dev_id,))
    xr = db.val("""INSERT INTO xray_reports(app_id, package, status, input_source, input_ref, out_dir, log, engine, sdk_count)
                   VALUES (%s, 'com.example.boltsort', 'done', 'path', '/Users/someone/Desktop/game.xapk',
                           '/Users/someone/data/xray/1', 'unpacking /Users/someone/tmp', 'Unity', 1) RETURNING id""", (and_id,))
    db.x("INSERT INTO xray_sdks(report_id, sdk, category, evidence) VALUES (%s, 'AppLovin MAX', 'mediation', '{}')", (xr,))
    db.x("""INSERT INTO job_runs(job, trigger, status, finished_at, error)
            VALUES ('apple_pages', 'test', 'failed', now(), 'No such file: /Users/someone/Library/x.json')""")
    user = db.q1("SELECT id, password_hash FROM users WHERE username='admin'")
    db.x("INSERT INTO lists(user_id, name) VALUES (%s, 'PRIVATE-LIST-NAME')", (user["id"],))
    db.x("INSERT INTO saved_searches(user_id, name, params) VALUES (%s, 'PRIVATE-SEARCH', '{}')", (user["id"],))
    db.x("INSERT INTO ai_runs(user_id, kind, input, output, status) VALUES (%s, 'ask', %s, 'answer', 'done')",
         (user["id"], db.j({"question": "PRIVATE-PROMPT"})))
    db.x("DELETE FROM api_keys WHERE key_hash = 'PRIVATE-KEY-HASH'")  # users and keys outlive the `clean` fixture
    db.x("INSERT INTO api_keys(user_id, name, prefix, key_hash) VALUES (%s, 'k', 'hsk_PRIVATEPREFIX', 'PRIVATE-KEY-HASH')", (user["id"],))
    out = tmp_path / "site-data"
    res = static_export.export(out)
    texts = {p.relative_to(out).as_posix(): p.read_text() for p in out.rglob("*.json")}
    return {"out": out, "res": res, "texts": texts, "ios": ios_id, "android": and_id, "dev": dev_id, "xray": xr,
            "hash": user["password_hash"]}


def load(e, rel):
    return json.loads(e["texts"][rel])


def test_the_files_the_web_app_reads(exported):
    e = exported
    for rel in ("meta.json", "apps.json", "devs.json", "events.json", "overview.json", "catalog.json", "publishers.json",
                "charts/options.json", "charts/ios.us.top_free.6014.json", "installs/7.json", "radar/latest.json",
                "pulse/30.json", "opportunities/tag_combo.json", "steam.json", "showcase.json", "ads.json", "xray.json",
                "ideas.json", "health.json", f"xray/{e['xray']}.json"):
        assert rel in e["texts"], rel
    meta = load(e, "meta.json")
    assert meta["apps"] == 2 and meta["app_shard"] == static_export.APP_SHARD
    apps = load(e, "apps.json")
    assert apps["fields"] == static_export.INDEX_FIELDS and len(apps["rows"]) == 2
    rows = [dict(zip(apps["fields"], r)) for r in apps["rows"]]
    android = next(r for r in rows if r["id"] == e["android"])
    assert android["sdks"] == ["AppLovin MAX"] and android["engine"] == "Unity"
    bundle = load(e, f"app/{e['ios'] // static_export.APP_SHARD}.json")[str(e["ios"])]
    d = bundle["detail"]
    assert d["title"] == "Bolt Sort Factory" and d["description"] and "search" not in d and d["lists"] == []
    assert d["latest_ranks"][0]["rank"] == 1 and d["developer_info"]["id"] == e["dev"]
    assert bundle["timeline"]["versions"] and "version_update" in {ev["kind"] for ev in bundle["timeline"]["events"]}
    assert bundle["ranks"][0]["t"] and bundle["ranks"][0]["rank"] == 1 and bundle["more_ranks"] == 0  # daily points
    chart = load(e, "charts/ios.us.top_free.6014.json")
    assert chart["runs"][str(chart["run"]["id"])] == [e["ios"]]
    events = load(e, "events.json")
    assert "version_update" in {r[events["fields"].index("kind")] for r in events["rows"]}
    studio = load(e, f"dev/{e['dev'] // static_export.DEV_SHARD}.json")[str(e["dev"])]
    assert studio["address"] == "Main Street 1" and studio["extra"] == {"publisher_manual": True} and studio["apps"] == []


def test_nothing_private_reaches_the_website(exported):
    e = exported
    everything = "\n".join(e["texts"].values())
    for secret in ("/Users/", e["hash"], ADMIN_PASSWORD, "PRIVATE-LIST-NAME", "PRIVATE-SEARCH", "PRIVATE-PROMPT",
                   "hsk_PRIVATEPREFIX", "PRIVATE-KEY-HASH", "+32 470 00 00 01", "owner-name", "publisher_manual_by"):
        assert secret not in everything, secret
    report = load(e, f"xray/{e['xray']}.json")
    assert not {"out_dir", "log", "input_ref"} & set(report)
    health = load(e, "health.json")
    assert "disk_free_gb" not in health and health["backups"] == [] and health["ai"]["provider"] == "none"
    assert "(local path)" in e["texts"]["health.json"]  # the job error keeps its words, not the folder


def test_local_paths_are_replaced_but_urls_are_not():
    text = static_export.to_json({"a": "open /Users/x/y.txt failed", "b": "https://studio.example/home/index.html",
                                  "c": "/home/runner/work/repo", "d": "see /tmp/x"})
    assert "/Users/" not in text and "/home/runner" not in text and "/tmp/x" not in text
    assert "https://studio.example/home/index.html" in text


def test_export_replaces_only_its_own_folder(exported, tmp_path):
    again = static_export.export(exported["out"])  # an earlier export is replaced
    assert again["apps"] == 2
    other = tmp_path / "not-an-export"
    other.mkdir()
    (other / "keep.txt").write_text("mine")
    with pytest.raises(ValueError):
        static_export.export(other)
    assert (other / "keep.txt").read_text() == "mine"
