"""Settings. Everything can be overridden in .env (see .env.example)."""
from __future__ import annotations

import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _list(name: str, default: list[str]) -> list[str]:
    raw = os.getenv(name)
    if not raw:
        return list(default)
    return [x.strip().lower() for x in raw.split(",") if x.strip()]


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


# --------------------------------------------------------------------------- core
DATABASE_URL = _env("SCOUT_DATABASE_URL", "postgresql:///aquascout")
# Connections the app may open. Cloud runs (Docs/CLOUD.md) run six collection lanes at once and raise it.
DB_POOL_MAX = _int("SCOUT_DB_POOL_MAX", 12)
# Hours between two cloud runs (the workflow's job "due"): a daily or weekly job is due at the run nearest its period.
CLOUD_EVERY_H = _float("SCOUT_CLOUD_EVERY_H", 1.0)
TEST_DATABASE_URL = _env("SCOUT_TEST_DATABASE_URL", "postgresql:///aquascout_test")
DATA_DIR = Path(_env("SCOUT_DATA_DIR", str(ROOT / "data"))).expanduser()
BACKUP_DIR = DATA_DIR / "backups"
XRAY_DIR = DATA_DIR / "xray"
LOG_DIR = DATA_DIR / "logs"
HOST = _env("SCOUT_HOST", "127.0.0.1")
PORT = _int("SCOUT_PORT", 8710)
BRAND = "HitSeer AI"  # product name shown in the UI, API, prompts and notifications (web side: web/src/brand.ts)
USER_AGENT = _env("SCOUT_USER_AGENT", f"{BRAND.replace(' ', '')}/1.0 (private game research tool)")
DISK_MIN_FREE_GB = _float("SCOUT_DISK_MIN_FREE_GB", 5.0)


def secret_key() -> str:
    """Session signing key. Generated once into data/secret.key when not set."""
    key = _env("SCOUT_SECRET_KEY")
    if key:
        return key
    path = DATA_DIR / "secret.key"
    if path.exists():
        return path.read_text().strip()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    key = secrets.token_urlsafe(48)
    path.write_text(key)
    path.chmod(0o600)
    return key


ADMIN_USER = _env("SCOUT_ADMIN_USER", "admin")
ADMIN_PASSWORD = _env("SCOUT_ADMIN_PASSWORD", "")  # empty: generated on first run, printed once

# --------------------------------------------------------------------------- Apple
# Every App Store storefront (ISO 3166-1 alpha-2). New-app feeds are swept across all of them.
APPLE_STOREFRONTS = (
    "ae ag ai al am ao ar at au az bb be bf bg bh bj bm bn bo br bs bt bw by bz ca cg ch cl cn co cr cv cy cz "
    "de dk dm do dz ec ee eg es fi fj fm fr gb gd gh gm gr gt gw gy hk hn hr hu id ie il in is it jm jo jp ke "
    "kg kh kn kr kw ky kz la lb lc lk lr lt lu lv md mg mk ml mn mo mr ms mt mu mw mx my mz na ne ng ni nl no "
    "np nz om pa pe pg ph pk pl pt pw py qa ro sa sb sc se sg si sk sl sn sr st sv sz tc td th tj tm tn tr tt "
    "tw tz ua ug us uy uz vc ve vg vn ye za zw"
).split()
# Charts for every game sub-genre in these markets...
APPLE_CHART_COUNTRIES_FULL = _list("SCOUT_APPLE_CHART_COUNTRIES_FULL", "us gb de fr jp kr cn br ca au".split())
# ...and the overall Games chart only in these.
APPLE_CHART_COUNTRIES_BASIC = _list(
    "SCOUT_APPLE_CHART_COUNTRIES_BASIC",
    "it es nl se no dk fi ch at be pl tr ru mx ar cl co in id th vn ph my sg tw hk sa ae il za".split(),
)
APPLE_NEW_APP_COUNTRIES = _list("SCOUT_APPLE_NEW_APP_COUNTRIES", APPLE_STOREFRONTS)
APPLE_HOURLY_COUNTRIES = _list("SCOUT_APPLE_HOURLY_COUNTRIES", ["us"])
APPLE_GAME_GENRES = {
    "6014": "Games",
    "7001": "Action",
    "7002": "Adventure",
    "7003": "Casual",
    "7004": "Board",
    "7005": "Card",
    "7006": "Casino",
    "7009": "Family",
    "7011": "Music",
    "7012": "Puzzle",
    "7013": "Racing",
    "7014": "Role Playing",
    "7015": "Simulation",
    "7016": "Sports",
    "7017": "Strategy",
    "7018": "Trivia",
    "7019": "Word",
}
APPLE_REVIEW_COUNTRIES = _list("SCOUT_APPLE_REVIEW_COUNTRIES", ["us", "gb"])
APPLE_ENRICH_PER_RUN = _int("SCOUT_APPLE_ENRICH_PER_RUN", 3000)  # iTunes lookups per apple_enrich run (150 per call)

# --------------------------------------------------------------------------- Google Play
PLAY_COUNTRY = _env("SCOUT_PLAY_COUNTRY", "us")
PLAY_LANG = _env("SCOUT_PLAY_LANG", "en")
PLAY_DISCOVERY_COUNTRIES = _list("SCOUT_PLAY_DISCOVERY_COUNTRIES", "us gb de jp kr br in id tr fr".split())
PLAY_GAME_CATEGORIES = [
    "GAME_ACTION", "GAME_ADVENTURE", "GAME_ARCADE", "GAME_BOARD", "GAME_CARD", "GAME_CASINO", "GAME_CASUAL",
    "GAME_EDUCATIONAL", "GAME_MUSIC", "GAME_PUZZLE", "GAME_RACING", "GAME_ROLE_PLAYING", "GAME_SIMULATION",
    "GAME_SPORTS", "GAME_STRATEGY", "GAME_TRIVIA", "GAME_WORD",
]
PLAY_DAILY_DETAIL_BUDGET = _int("SCOUT_PLAY_DAILY_DETAIL_BUDGET", 12000)
PLAY_DISCOVERY_BUDGET = _int("SCOUT_PLAY_DISCOVERY_BUDGET", 6000)

# --------------------------------------------------------------------------- Steam
STEAM_API_KEY = _env("SCOUT_STEAM_API_KEY")
STEAM_COUNTRY = _env("SCOUT_STEAM_COUNTRY", "us")

# --------------------------------------------------------------------------- ads + SDK sources
META_ACCESS_TOKEN = _env("SCOUT_META_ACCESS_TOKEN")
META_API_VERSION = _env("SCOUT_META_API_VERSION", "v23.0")
META_AD_COUNTRIES = _list("SCOUT_META_AD_COUNTRIES", ["de", "fr", "gb"])
EXODUS_TOKEN = _env("SCOUT_EXODUS_TOKEN")
# What the weekly read of Google's ad files left (workflow google-ads); cloud runs download it. Empty: no such file here.
GOOGLE_ADS_FILE = _env("SCOUT_GOOGLE_ADS_FILE")
ADSCOPE_DATABASE_URL = _env("SCOUT_ADSCOPE_DATABASE_URL", "postgresql:///adscope")

# --------------------------------------------------------------------------- X-Ray (Aqua extractor)
EXTRACTOR_DIR = Path(_env("SCOUT_EXTRACTOR_DIR", str(Path.home() / "Desktop/Aqua/extractor"))).expanduser()
XRAY_KEEP_APK = _env("SCOUT_XRAY_KEEP_APK", "false").lower() == "true"
# Automatic X-Rays of the biggest Android games (APKPure download, detect mode), per run every 6 hours; 0 switches off.
XRAY_AUTO_PER_RUN = _int("SCOUT_XRAY_AUTO_PER_RUN", 10)
ADB_PATH = _env("SCOUT_ADB", str(Path.home() / "Library/Android/sdk/platform-tools/adb"))

# --------------------------------------------------------------------------- AI
AI_PROVIDER = _env("SCOUT_AI_PROVIDER", "claude")  # claude | ollama | none
CLAUDE_BIN = _env("SCOUT_CLAUDE_BIN", "claude")
CLAUDE_MODEL = _env("SCOUT_CLAUDE_MODEL", "")  # empty: Claude Code default
AI_TIMEOUT_S = _int("SCOUT_AI_TIMEOUT_S", 420)
OLLAMA_URL = _env("SCOUT_OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = _env("SCOUT_OLLAMA_MODEL", "qwen3:14b")
# Headless Claude runs here, outside the repo, so no project CLAUDE.md or settings leak into AI answers.
AI_WORKSPACE = Path(_env("SCOUT_AI_WORKSPACE", str(Path.home() / "Library/Application Support/AquaScout/ai_workspace"))).expanduser()
AI_DAILY_DIGEST = _env("SCOUT_AI_DAILY_DIGEST", "true").lower() == "true"  # one short Claude call per radar run

# --------------------------------------------------------------------------- alerts
MACOS_NOTIFICATIONS = _env("SCOUT_MACOS_NOTIFICATIONS", "true").lower() == "true"

# --- remote access: Firebase Hosting launcher + Cloudflare quick tunnel (Docs/REMOTE_ACCESS.md) ---
REMOTE_ENABLED = _env("SCOUT_REMOTE_ENABLED", "false").lower() == "true"
FIREBASE_PROJECT = _env("SCOUT_FIREBASE_PROJECT", "")        # project id; the launcher is https://<id>.web.app
FIREBASE_ACCOUNT = _env("SCOUT_FIREBASE_ACCOUNT", "")        # Google account the firebase CLI deploys with
TUNNEL_METRICS = _env("SCOUT_TUNNEL_METRICS", "127.0.0.1:8711")  # cloudflared --metrics address
FIREBASE_BIN = _env("SCOUT_FIREBASE_BIN", "/opt/homebrew/bin/firebase")
REMOTE_ORIGINS = [o.strip() for o in _env("SCOUT_REMOTE_ORIGINS", "").split(",") if o.strip()] or (
    [f"https://{FIREBASE_PROJECT}.web.app", f"https://{FIREBASE_PROJECT}.firebaseapp.com"] if FIREBASE_PROJECT else [])

# --- open access: no sign-in page; every visitor uses OPEN_ACCESS_USER's account (Docs/REMOTE_ACCESS.md) ---
# Through the tunnel the account never has more than member rights (no jobs, no team, no API keys), and AI runs and
# X-Ray requests are capped per hour for all tunnel visitors together. On the Mac itself the account keeps its role.
OPEN_ACCESS = _env("SCOUT_OPEN_ACCESS", "false").lower() == "true"
OPEN_ACCESS_USER = _env("SCOUT_OPEN_ACCESS_USER", "admin")
OPEN_AI_PER_HOUR = _int("SCOUT_OPEN_AI_PER_HOUR", 30)
OPEN_XRAY_PER_HOUR = _int("SCOUT_OPEN_XRAY_PER_HOUR", 6)

for _d in (DATA_DIR, BACKUP_DIR, XRAY_DIR, LOG_DIR, AI_WORKSPACE):
    _d.mkdir(parents=True, exist_ok=True)
