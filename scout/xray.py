"""X-Ray: SDK / engine / ad-account analysis of an Android build, using the Aqua extractor (~/Desktop/Aqua/extractor).

Inputs: an uploaded or local APK/XAPK/APKS file, a folder of split APKs, or a package id pulled from a connected phone
(`adb`) or downloaded by `apkeep` from APKPure. iOS builds are FairPlay-encrypted, so there is no iOS X-Ray.

Modes:
  xray  `extract.sh detect`: engine, Unity version, scripting backend, ABIs, manifest, SDK list, public keys.
  dna   `extract.sh all --no-audio --no-textures --skip sheets`: adds code layout, configs (economy/levels) and an
        asset inventory. For internal analysis only: never ship or redistribute extracted material.

The unpacked build and the input file are deleted afterwards unless SCOUT_XRAY_KEEP_APK=true.
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from . import config, db

log = logging.getLogger("scout.xray")
PKG_RE = re.compile(r"^[A-Za-z][\w]*(\.[\w]+)+$")
BUILD_SUFFIXES = {".apk", ".xapk", ".apks", ".apkm"}

# Extra publisher / network SDK prefixes the extractor does not name (matched against detect/dex_packages.txt).
EXTRA_DEX = {
    "by.saygames": "SayKit", "com.saygames": "SayKit", "com.rollic": "Rollic", "com.kwalee": "Kwalee",
    "com.tapnation": "TapNation", "io.tapnation": "TapNation", "com.azurgames": "Azur", "wisdom.library": "Supersonic",
    "com.supersonicads": "Supersonic", "games.voodoo": "Voodoo TinySauce", "io.voodoo": "Voodoo TinySauce",
    "com.crazylabs": "Crazy Labs CLIK", "com.homagames": "Homa Belly", "io.homa": "Homa Belly",
    "com.lionstudios": "Lion Studios SDK", "com.moonee": "Moonee", "com.mondaygames": "Mondaygames",
}

CATEGORIES = [
    ("publisher", ["TinySauce", "Homa", "SayKit", "CLIK", "Supersonic", "Lion Studios", "Rollic", "Kwalee", "TapNation",
                   "Azur", "Moonee", "Mondaygames"]),
    ("mediation", ["AppLovin MAX", "ironSource", "LevelPlay", "AdMob mediation", "AdMost", "Appodeal", "Unity LevelPlay"]),
    ("ads", ["AdMob", "Unity Ads", "Vungle", "Liftoff", "Mintegral", "Pangle", "InMobi", "Chartboost", "DT Exchange", "Fyber",
             "Yandex Ads", "Tapjoy", "Amazon Publisher", "Moloco", "BIGO", "Smaato", "Ogury", "HyprMX", "Verve",
             "Digital Turbine", "Start.io", "AdColony", "myTarget", "Criteo", "Audience Network", "AppLovin"]),
    ("attribution", ["Adjust", "AppsFlyer", "Singular", "Kochava", "Branch", "Tenjin"]),
    ("analytics", ["Analytics", "GameAnalytics", "Amplitude", "Mixpanel", "AppMetrica", "devtodev", "Flurry", "Measurement"]),
    ("crash", ["Crashlytics", "Bugsnag", "Sentry", "Bugly"]),
    ("consent", ["UMP", "consent", "TCF"]),
    ("payments", ["Billing", "Unity IAP", "RevenueCat"]),
    ("backend", ["Firebase", "PlayFab", "Photon", "Nakama", "Mirror", "Netcode", "Remote Config", "Firebase Messaging", "OneSignal",
                 "Gaming Services", "Huawei"]),
    ("social", ["Facebook SDK", "Play Games"]),
    ("protection", ["protected", "anti-cheat", "protect", "packer"]),
    ("engine_lib", ["DOTween", "Spine", "TextMeshPro", "Addressables", "UniTask", "Zenject", "VContainer", "Json.NET", "Odin",
                    "Burst", "DOTS", "Timeline", "Cinemachine", "Input System", "2D Animation", "Localization", "Feel",
                    "MoreMountains", "Lofelt", "Nice Vibrations", "Obi", "Dreamteck", "Lean", "UIParticle", "Path Creator",
                    "FMOD", "Wwise", "PhysX", "BASS", "CRIWARE", "SQLite", "Swappy", "Play Core", "Play Asset Delivery",
                    "Notifications", "NativeGallery", "Opsive"]),
]


def category(sdk: str) -> str:
    for cat, needles in CATEGORIES:
        if any(n.lower() in sdk.lower() for n in needles):
            return cat
    return "other"


def extractor_ready() -> bool:
    return (config.EXTRACTOR_DIR / "extract.sh").exists() and (config.EXTRACTOR_DIR / ".venv/bin/python").exists()


def queue(target: str, source: str = "path", dna: bool = False, user_id: int | None = None) -> int:
    """Create a queued report. source: path (file/folder), adb (package from connected phone), apkpure (apkeep)."""
    target = target.strip()
    if source == "path":
        p = Path(target).expanduser()
        if not p.exists():
            raise ValueError(f"no such file or folder: {target}")
        if p.is_file() and p.suffix.lower() not in BUILD_SUFFIXES:
            raise ValueError("give an .apk, .xapk, .apks or .apkm file, or a folder of split APKs")
        if p.is_dir() and not any(p.glob("*.apk")):
            raise ValueError("the folder holds no .apk files")
        target = str(p.resolve())
    elif source in ("adb", "apkpure"):
        if not PKG_RE.match(target):
            raise ValueError("adb / apkpure need a package id like com.studio.game")
    else:
        raise ValueError("source must be path, adb or apkpure")
    package = target if source != "path" else None
    app_id = db.val("SELECT id FROM apps WHERE platform='android' AND store_id=%s", (package,)) if package else None
    return db.val("""INSERT INTO xray_reports(app_id, package, input_source, input_ref, status, mode)
                     VALUES (%s,%s,%s,%s,'queued',%s) RETURNING id""", (app_id, package, source, target, "dna" if dna else "xray"))


def next_queued() -> int | None:
    return db.val("SELECT id FROM xray_reports WHERE status='queued' ORDER BY id LIMIT 1")


def _keys(meta: dict) -> dict:
    keys = {}
    admob = meta.get("com.google.android.gms.ads.APPLICATION_ID") or ""
    m = re.match(r"ca-app-pub-(\d+)~(\d+)", admob)
    if m:
        keys["admob_app_id"] = admob
        keys["admob_publisher"] = f"pub-{m.group(1)}"
    for k in ("applovin.sdk.key", "AppLovinSdkKey"):
        if meta.get(k) and not str(meta[k]).startswith("@"):
            keys["applovin_sdk_key"] = meta[k]
    fb = meta.get("com.facebook.sdk.ApplicationId") or ""
    if fb and not fb.startswith("@"):
        keys["facebook_app_id"] = fb.removeprefix("fb")
    return keys


def _link_app(package: str) -> int | None:
    aid = db.val("SELECT id FROM apps WHERE platform='android' AND store_id=%s", (package,))
    if aid:
        return aid
    try:  # one polite request to the Play page so the report links to a tracked app
        from . import ingest
        from .sources import play
        rec = play.details(package)
        return ingest.upsert_app(rec, "manual")[0]
    except Exception:  # noqa: BLE001 - unpublished or removed apps are fine to X-Ray without a store record
        log.info("xray: %s not found on Google Play", package)
        return None


def _parse(report_id: int, out: Path, mode: str) -> dict:
    det = json.loads((out / "detect" / "detect.json").read_text())
    man = det.get("manifest") or {}
    meta = man.get("meta_data") or {}
    unity = det.get("unity") or {}
    sdks: dict[str, list[str]] = {k: list(v) for k, v in (det.get("sdks") or {}).items()}
    dex_file = out / "detect" / "dex_packages.txt"
    if dex_file.exists():
        prefixes = [line.split("\t", 1)[-1].strip() for line in dex_file.read_text().splitlines() if line.strip()]
        for pre, name in EXTRA_DEX.items():
            if any(p == pre or p.startswith(pre + ".") for p in prefixes):
                sdks.setdefault(name, []).append(f"dex:{pre}")
    package = det.get("package") or man.get("package")
    summary = {
        "label": (det.get("xapk") or {}).get("name"),
        "min_sdk": man.get("minSdk"), "target_sdk": man.get("targetSdk"),
        "raw_size": det.get("raw_size"), "raw_kinds": det.get("raw_kinds"),
        "engine_evidence": (det.get("engine_evidence") or [])[:20],
        "il2cpp_metadata": unity.get("metadata"), "addressables": unity.get("addressables"),
        "bundles": unity.get("bundles"), "launcher": man.get("launcher_activity"),
        "dex_top_packages": (det.get("dex_top_packages") or [])[:40],
        "activities": len(man.get("activities") or []), "services": len(man.get("services") or []),
        "billing_library": meta.get("com.google.android.play.billingclient.version"),
    }
    dna = None
    if mode == "dna":
        state = out / "state.json"
        dna = {"state": json.loads(state.read_text()) if state.exists() else None,
               "summary_md": (out / "SUMMARY.md").read_text()[:200_000] if (out / "SUMMARY.md").exists() else None,
               "config_index": (out / "configs" / "index.csv").read_text()[:200_000] if (out / "configs" / "index.csv").exists() else None}
    app_id = _link_app(package) if package else None
    with db.tx() as c:
        c.execute("DELETE FROM xray_sdks WHERE report_id=%s", (report_id,))
        for name, ev in sorted(sdks.items()):
            c.execute("INSERT INTO xray_sdks(report_id, sdk, category, evidence) VALUES (%s,%s,%s,%s)",
                      (report_id, name, category(name), sorted(set(ev))[:20]))
        c.execute("""UPDATE xray_reports SET app_id=coalesce(%s, app_id), package=%s, version_name=%s, version_code=%s,
                     engine=%s, engine_version=%s, scripting_backend=%s, abis=%s, sdk_count=%s, keys=%s, permissions=%s,
                     summary=%s, dna=%s WHERE id=%s""",
                  (app_id, package, man.get("versionName"), man.get("versionCode"), det.get("engine"), unity.get("version"),
                   unity.get("backend"), det.get("abis") or [], len(sdks), db.j(_keys(meta)), man.get("permissions") or [],
                   db.j(summary), db.j(dna) if dna else None, report_id))
    return {"package": package, "app_id": app_id, "engine": det.get("engine"), "sdks": len(sdks)}


def import_exodus(package: str, app_id: int | None, trackers: dict[str, str]) -> int | None:
    """Store the newest εxodus report of a Play package as a finished X-Ray report (mode 'exodus': tracker SDKs and
    permissions only; no engine, keys or DNA). Returns the report id, or None when εxodus has no report."""
    from .sources import ads as ad_sources

    reports = ad_sources.exodus_report(package)
    if not reports:
        return None
    rep = reports[0]
    names = sorted({trackers.get(str(t), f"Tracker {t}") for t in rep.get("trackers") or []})
    with db.tx() as c:
        rid = c.execute(
            """INSERT INTO xray_reports(app_id, package, version_name, version_code, input_source, input_ref, status, mode,
                                        started_at, finished_at, sdk_count, keys, permissions, summary, abis)
               VALUES (%s,%s,%s,%s,'exodus',%s,'done','exodus',now(),now(),%s,'{}',%s,%s,'{}') RETURNING id""",
            (app_id, package, rep.get("version_name"), str(rep.get("version_code") or "") or None,
             f"https://reports.exodus-privacy.eu.org/en/reports/{rep.get('report') or ''}", len(names),
             [p for p in rep.get("permissions") or [] if isinstance(p, str)],
             db.j({"source": "εxodus Privacy", "exodus_report": rep.get("report"), "exodus_updated": rep.get("updated"),
                   "downloads": rep.get("downloads"), "note": "tracker SDKs found by εxodus static analysis"})),
        ).fetchone()["id"]
        for name in names:
            c.execute("INSERT INTO xray_sdks(report_id, sdk, category, evidence) VALUES (%s,%s,%s,%s)",
                      (rid, name, category(name), ["exodus"]))
    return rid


def _cleanup(out: Path) -> None:
    if config.XRAY_KEEP_APK:
        return
    for sub in ("raw", "input"):
        shutil.rmtree(out / sub, ignore_errors=True)


def run(report_id: int) -> dict:
    r = db.q1("SELECT * FROM xray_reports WHERE id=%s", (report_id,))
    if not r:
        raise ValueError("report not found")
    if not extractor_ready():
        db.x("UPDATE xray_reports SET status='failed', error=%s, finished_at=now() WHERE id=%s",
             (f"extractor not installed at {config.EXTRACTOR_DIR} (run its setup.sh)", report_id))
        return {"id": report_id, "status": "failed", "error": "extractor missing"}
    free = shutil.disk_usage(config.XRAY_DIR).free / 1e9
    need = config.DISK_MIN_FREE_GB + (6 if r["mode"] == "dna" else 2)
    if free < need:
        db.x("UPDATE xray_reports SET status='failed', error=%s, finished_at=now() WHERE id=%s",
             (f"disk guard: {free:.1f} GB free, need {need:.0f} GB", report_id))
        return {"id": report_id, "status": "failed", "error": "disk guard"}
    name = re.sub(r"[^\w.-]+", "_", Path(r["input_ref"]).stem if r["input_source"] == "path" else r["input_ref"])[:60]
    out = config.XRAY_DIR / f"{report_id}-{name}"
    cmd = [str(config.EXTRACTOR_DIR / "extract.sh"), "all" if r["mode"] == "dna" else "detect", r["input_ref"],
           "--out", str(out), "--min-free-gb", str(config.DISK_MIN_FREE_GB)]
    if r["input_source"] in ("adb", "apkpure"):
        cmd += ["--source", r["input_source"]]
    if r["mode"] == "dna":
        cmd += ["--no-audio", "--no-textures", "--skip", "sheets"]
    db.x("UPDATE xray_reports SET status='running', started_at=now(), out_dir=%s WHERE id=%s", (str(out), report_id))
    env = None
    if r["input_source"] == "adb":
        import os
        env = {**os.environ, "PATH": f"{Path(config.ADB_PATH).parent}:{os.environ.get('PATH', '')}"}
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=7200 if r["mode"] == "dna" else 1800,
                              cwd=config.EXTRACTOR_DIR, env=env)
        logtext = (proc.stdout + "\n" + proc.stderr)[-20000:]
        if not (out / "detect" / "detect.json").exists():
            raise RuntimeError(f"extractor exit {proc.returncode}: {logtext[-800:]}")
        info = _parse(report_id, out, r["mode"])
        db.x("UPDATE xray_reports SET status='done', finished_at=now(), log=%s, error=NULL WHERE id=%s", (logtext, report_id))
        try:
            from .analysis import publishers
            publishers.detect_sdk_evidence()
            publishers.resolve()
        except Exception:  # noqa: BLE001
            log.exception("publisher update after xray failed")
        return {"id": report_id, "status": "done", **info}
    except Exception as e:  # noqa: BLE001 - stored on the report
        log.exception("xray %s failed", report_id)
        db.x("UPDATE xray_reports SET status='failed', finished_at=now(), error=%s WHERE id=%s", (str(e)[:4000], report_id))
        return {"id": report_id, "status": "failed", "error": str(e)[:500]}
    finally:
        _cleanup(out)


def diff(report_id: int) -> dict:
    """SDKs added / removed versus the previous finished report of the same app."""
    r = db.q1("SELECT id, app_id, package FROM xray_reports WHERE id=%s", (report_id,))
    if not r:
        return {}
    prev = db.q1("""SELECT id FROM xray_reports WHERE status='done' AND id < %s AND (app_id=%s OR package=%s)
                    ORDER BY id DESC LIMIT 1""", (report_id, r["app_id"], r["package"]))
    now = {x["sdk"] for x in db.q("SELECT sdk FROM xray_sdks WHERE report_id=%s", (report_id,))}
    if not prev:
        return {"previous": None, "added": sorted(now), "removed": []}
    then = {x["sdk"] for x in db.q("SELECT sdk FROM xray_sdks WHERE report_id=%s", (prev["id"],))}
    return {"previous": prev["id"], "added": sorted(now - then), "removed": sorted(then - now),
            "at": datetime.now(timezone.utc).isoformat()}
