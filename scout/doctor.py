"""`python -m scout doctor`: one live request per data source + local tool checks."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from . import config


def _checks():
    from .sources import ads, appads, apple, google_ads, play, snap, steam

    yield "App Store charts (legacy RSS)", lambda: f"{len(apple.rss('us', 'top_grossing', '6014', 10))} rows"
    yield "App Store new apps (legacy RSS)", lambda: f"{len(apple.rss('us', 'new_free', '6014', 100))} rows"
    yield "iTunes Lookup API", lambda: apple.lookup(["1482155847"])[0]["title"]
    yield "App Store product page", lambda: f"{len(apple.page('1482155847').get('iap_items') or [])} IAP items"
    yield "App Store reviews RSS", lambda: f"{len(apple.reviews('1482155847'))} reviews"
    yield "Google Play details", lambda: f"{play.details('com.dreamgames.royalmatch')['installs_exact']:,} installs"
    yield "Google Play category page", lambda: f"{len(play.category('GAME_PUZZLE'))} packages"
    yield "Steam featured", lambda: f"{len(steam.featured()['new_releases'])} new releases"
    yield "Steam most played", lambda: f"{len(steam.most_played())} ranks"
    yield "SteamSpy", lambda: steam.steamspy("730")["owners"]
    yield "app-ads.txt", lambda: f"{len(appads.fetch_domain('voodoo.io')['lines'])} lines (voodoo.io)"
    yield "Snapchat Ads Gallery", lambda: f"{len(next(snap.pages('Supercell'))[0])} ads on the first page"

    def google_files():
        written, files = google_ads.export()
        return f"{len(files)} files of {written:%Y-%m-%d}"
    yield "Google's ad files", google_files
    yield "AdScope database", lambda: f"{len(ads.adscope_ads(5))} rows readable" if ads.adscope_ads(5) else (_ for _ in ()).throw(RuntimeError("not reachable or empty"))
    yield "Meta Ad Library API", lambda: f"{len(ads.meta_search('puzzle', limit=5))} ads" if config.META_ACCESS_TOKEN else (_ for _ in ()).throw(RuntimeError("blocked: SCOUT_META_ACCESS_TOKEN not set"))
    yield "Exodus API", lambda: ("ok" if ads.exodus_report("com.dreamgames.royalmatch") is not None else "no report") if config.EXODUS_TOKEN else (_ for _ in ()).throw(RuntimeError("optional: SCOUT_EXODUS_TOKEN not set"))
    yield "Steam catalog key", lambda: "set" if config.STEAM_API_KEY else (_ for _ in ()).throw(RuntimeError("optional: SCOUT_STEAM_API_KEY not set"))

    def claude():
        exe = shutil.which(config.CLAUDE_BIN)
        if not exe:
            raise RuntimeError("claude CLI not found (AI features off)")
        return subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
    yield "Claude Code CLI (AI)", claude

    def extractor():
        p = Path(config.EXTRACTOR_DIR) / "extract.sh"
        if not p.exists():
            raise RuntimeError(f"{p} missing (X-Ray off)")
        return str(config.EXTRACTOR_DIR)
    yield "Aqua extractor (X-Ray)", extractor
    yield "apkeep (APKPure downloads)", lambda: shutil.which("apkeep") or (_ for _ in ()).throw(RuntimeError("optional: apkeep not on PATH (brew install apkeep)"))
    yield "adb (pull APKs from phone)", lambda: config.ADB_PATH if Path(config.ADB_PATH).exists() else (_ for _ in ()).throw(RuntimeError("adb not found"))
    yield "Disk free", lambda: f"{shutil.disk_usage(config.DATA_DIR).free / 1e9:.1f} GB"


def run() -> bool:
    all_ok = True
    for name, fn in _checks():
        try:
            res = fn()
            print(f"  OK    {name:34} {res}")
        except Exception as e:  # noqa: BLE001 - doctor reports, never raises
            msg = str(e)
            optional = msg.startswith(("blocked:", "optional:"))
            all_ok = all_ok and optional
            print(f"  {'SKIP' if optional else 'FAIL'}  {name:34} {msg[:140]}")
    return all_ok
