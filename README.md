# HitSeer AI

![HitSeer AI: see the next hit game coming](web/public/og.png)

Private, self-hosted game market intelligence for Aqua Games: App Store, Google Play and Steam games, studios and
hidden publishers, charts, releases, updates, ownership transfers, ads, SDK X-Rays, a Game Opportunity Engine and
AI research on top of our own database. It covers the publicly documented AppBird.ai feature set at €0 a month;
where no free, permitted data source exists, the app says so instead of showing invented numbers.

Formerly "Aqua Scout" and, for a day, "Hitvane" (renamed 2026-12-06; code names such as the `scout` package and
the `aquascout` database are unchanged, see [Docs/AGENTS.md](Docs/AGENTS.md#name)).

- Online, no Mac needed: <https://hitseer-ai.web.app>, a read-only copy updated about every hour by GitHub Actions
  ([cloud version](Docs/CLOUD.md))
- Full app (AI, X-Ray, watchlists, alerts, edits) when it runs on a Mac: <http://127.0.0.1:8710>
- REST API: <http://127.0.0.1:8710/api/docs>
- MCP server for Claude Code and other agents: `python -m scout mcp` (31 read-only tools)
- Status, numbers and what changed: [Docs/PROGRESS.md](Docs/PROGRESS.md)
- What works, what is partial or blocked, feature by feature: [Docs/FEATURE_PARITY.md](Docs/FEATURE_PARITY.md)

## What it does

| Area | What you get |
| --- | --- |
| Discover | Overview dashboard, Daily Radar (new games worth a look, optional AI digest), New Releases and Upcoming (pre-orders), Updates feed, Top Charts (App Store, 40 countries), Movers (rank moves and exact Google Play install gains), Showcase gallery |
| Search | Global search box; App Search with 30+ filters (store, genre, mechanic and theme tags, offer tags, studio country, release and update windows, inactivity, installs, ratings, price, rank, SDK, engine, both-stores); CSV / Excel export |
| Apps | One page per game: metrics, screenshots and App Store preview videos, rating histogram, install and rank history charts, version and change timeline, reviews, similar games, ads, X-Ray, AI art-style brief, tag editing, watchlists |
| Studios | Studio explorer and pages, publisher hub (30 seeded hybrid/hyper-casual publishers, add more), hidden-publisher detection with the evidence shown, ownership transfers |
| Market | Market Pulse (release volume, mechanic trends), Game Opportunity Engine, tags and genres, Steam explorer (weekly top 100 sellers, new, most played, SteamSpy owner ranges) |
| Ads and tech | Ad library: the videos and playables games run on Snapchat, live from its public Ads Gallery, with views per country and growth between checks; ads on Google: which companies advertise games in Google Play, on YouTube and in Search, how many ads run and are new, where, since when and how often shown, with a link to each ad at Google; one-click searches for every game in the Meta, TikTok, Google and Apple libraries; Meta ads with a token; older AdScope captures. X-Ray of Android builds (on request, and automatically for the 10 biggest games without one every 6 h) (engine, Unity version, scripting backend, SDKs by category, ad account keys, permissions) and Game DNA, plus εxodus tracker lists with a token |
| AI | Playground (questions answered from the database through the MCP tools), Idea Lab (original concepts grounded in collected evidence), GDD generator, art-style analysis, AI tagging, Radar digest. Runs on the local Claude Code CLI (your subscription) or Ollama; no paid API |
| Workspace | Watchlists, bookmarks, collections, saved searches, alerts (in-app, macOS notification, webhook), API keys, users with roles |
| Admin | Data health (every job and source, last run, errors), settings overview, run any job now |

## Requirements

- macOS (built and tested on macOS 27, Apple silicon). Linux works for everything except the macOS notifications.
- Python 3.11+ (tested with 3.14), PostgreSQL 17 (`brew install postgresql@17 && brew services start postgresql@17`).
- Node 20+ to build the web UI (tested with Vite 8, React 19).
- Optional: [Claude Code](https://claude.com/claude-code) CLI for AI features; the Aqua extractor
  (`~/Desktop/Aqua/extractor`) for X-Ray; `apkeep` (`brew install apkeep`) for APKPure downloads; `adb` for pulling
  builds from a phone.

## Install

```bash
git clone https://github.com/moaazafzal/hitseer-ai.git && cd hitseer-ai
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
(cd web && npm install && npm run build)
cp .env.example .env              # optional: every setting has a default
.venv/bin/python -m scout init    # database, migrations, seeds, read-only AI role, first admin
.venv/bin/python -m scout doctor  # one live request per data source + local tool checks
```

`init` creates the `admin` user and writes its generated password to `data/admin-password.txt` (mode 600). Sign in
and change it under Settings. Set `SCOUT_ADMIN_PASSWORD` before the first `init` if you prefer your own.

## Run (full app on a Mac)

The online version needs none of this. To run the full app, first pause the cloud runs and load their database
([CLOUD.md](Docs/CLOUD.md#running-the-full-app-on-a-mac-again)). Two processes: the worker (scheduler, 31 jobs) and
the web server.

```bash
.venv/bin/python -m scout worker      # collects and analyses on a schedule; runs overdue jobs at start
.venv/bin/python -m scout serve       # http://127.0.0.1:8710
```

To start both at login and restart them after a crash, install the LaunchAgents (they start through `uv` when it is
installed, because macOS blocks launchd-started shells from reading ~/Desktop):

```bash
scripts/install-launchd.sh install    # status | restart | uninstall
```

The server mounts `web/dist/assets` at start, so restart it after the first `npm run build`.

## Online version (no Mac needed)

<https://hitseer-ai.web.app> needs nothing on the Mac. A GitHub Actions workflow (`.github/workflows/cloud.yml`) runs
once an hour (each update starts a timer for the next one, `next.yml`): it restores the database from the release `db`
(an encrypted dump), collects for 7 minutes, analyses, saves the database encrypted and publishes the web app with the
data as static files to Firebase Hosting (free Spark plan). Daily charts, new-app feeds and reviews still run once (or twice) a day: their cycle
spans as many hourly runs as it needs. Everything to read works online: dashboards, feeds, charts, movers, search
with all filters, game, studio and publisher pages, pulse, opportunities, ads, X-Ray reports. AI, new X-Ray scans,
watchlists, alerts, edits, exports, the REST API and MCP need the full app on a Mac. Anyone with the link can read
the site (no sign-in; `noindex`); only market data is exported. The repository is public, so Actions minutes are
free without a limit. Details, limits (GitHub's terms, the 60-day schedule pause, Firebase transfer), the database
key and how to run it: [Docs/CLOUD.md](Docs/CLOUD.md).

```bash
gh run list --workflow cloud.yml             # recent runs
gh workflow run cloud.yml                    # run now (-f publish_only=true: republish without collecting)
gh workflow disable cloud.yml                # pause it, e.g. while the full app collects on a Mac
```

## Remote access (replaced by the online version)

Before the online version, the team opened the app on the Mac through a Firebase launcher page and a Cloudflare quick
tunnel. It is switched off (`SCOUT_REMOTE_ENABLED=false`) because its launcher would overwrite the online website in
the same Firebase project; [Docs/REMOTE_ACCESS.md](Docs/REMOTE_ACCESS.md) keeps the setup for reference.

Open access (`SCOUT_OPEN_ACCESS=true`) removes the sign-in page of the full app: anyone who can reach it gets in,
through a tunnel with member rights only, no API keys, and AI / X-Ray capped per hour
([details](Docs/REMOTE_ACCESS.md#open-access)).

## Command line

```bash
python -m scout init                 # create / migrate the database, seed tags and publishers, create the admin
python -m scout worker [--no-catch-up]
python -m scout serve [--host H] [--port P]
python -m scout jobs                 # list jobs with schedules
python -m scout job <name>           # run one job now (e.g. apple_charts_hourly, play_discovery, radar)
python -m scout doctor               # live source check
python -m scout user <name> --role member|viewer|admin [--password P]
python -m scout apikey <user> <key name>
python -m scout xray <file|folder|package> [--source path|adb|apkpure] [--dna]
python -m scout mcp                  # MCP server on stdio
python -m scout cloud-run [--budget 7] [--analyze 2] [--plan]   # one time-boxed cloud run (GitHub Actions)
python -m scout export-static DIR    # the online version's data files
python -m scout google-ads FILE      # read Google's ads files (426 GB, streamed) into a small file; weekly on GitHub
```

## Use it from Claude Code (MCP)

```bash
claude mcp add hitseer -s user -- "$PWD/.venv/bin/python" -m scout mcp    # in the project folder
```

Tools: the 15 AppBird MCP tool names (`search_apps`, `get_app`, `app_metrics_history`, `get_developer`, `top_charts`,
`top_movers`, `app_timeline`, `new_releases`, `list_tags`, `list_categories`, `search_ads`, `get_ad`,
`list_xray_integrations`, `search_reports`, `get_report`) plus `search_developers`, `list_publishers`,
`get_publisher`, `transfers`, `app_reviews`, `similar_apps`, `compare_apps`, `install_movers`, `opportunities`,
`market_pulse`, `daily_radar`, `steam_charts`, `google_advertisers`, `google_advertiser`, `data_coverage` and `run_sql` (one read-only statement as the
`aquascout_reader` role: no access to users, API keys or AI prompts; 20 s timeout).

## REST API

Every page uses the same API. Scripts authenticate with an API key (Settings, API keys) in the `X-API-Key` header;
browser sessions send the `X-CSRF-Token` header on writes. List endpoints accept `format=csv` or `format=xlsx`.
OpenAPI: `/api/docs`.

## Free tokens that switch on more data

Add them to `.env`, then restart the worker and the server.

| Setting | Unlocks | Where to get it |
| --- | --- | --- |
| `SCOUT_META_ACCESS_TOKEN` | Meta Ad Library API: ads of watched games delivered in the EU/UK | Meta developer account with confirmed identity (facebook.com/ID), Ad Library API access |
| `SCOUT_EXODUS_TOKEN` | εxodus Privacy tracker lists for 150 top Android games a day, without downloading APKs | Free account on reports.exodus-privacy.eu.org, API token from your profile |
| `SCOUT_STEAM_API_KEY` | Weekly full Steam catalog (IStoreService/GetAppList) | steamcommunity.com/dev/apikey |

## Tests

```bash
.venv/bin/python -m pytest                 # 314 offline tests; uses the aquascout_test database (dropped + recreated)
.venv/bin/python -m pytest -m live         # 5 live checks: one polite request per store
.venv/bin/python scripts/screenshots.py OUT_DIR [--dark] [--pages /,/radar]   # every page, console + API errors
.venv/bin/python scripts/online_check.py web/dist-static DATA_DIR             # every page of the online version
```

See [Docs/TEST_MATRIX.md](Docs/TEST_MATRIX.md).

## Layout

```
scout/              Python package
  sources/          store and ad library adapters (apple, play, steam, appads, snap, google_ads, ads)
  analysis/         tags, publishers, radar, opportunity engine, alerts, countries, company names
  ai/               AI provider (Claude Code CLI / Ollama) and tasks (ask, ideas, GDD, art style, tagging, digest)
  api/main.py       FastAPI app (REST + SPA)
  mcp_server.py     MCP tools
  jobs.py worker.py scheduler and jobs
  cloud.py          time-boxed cloud runs (lanes, due rules)
  static_export.py  data files for the online version
  ingest.py         records -> apps, developers, snapshots, versions, change events
  queries.py        read queries shared by API and MCP
  xray.py           X-Ray / Game DNA / εxodus import
  migrations/       SQL migrations
web/                React + Vite + Tailwind + ECharts UI
tests/              pytest suite and fixtures
scripts/            launchd installer, remote access (tunnel), screenshot and online-version checkers
deploy/cloud/       online version: database dump script, Firebase Hosting config (site built by the workflow)
deploy/firebase/    old launcher page for remote access (Firebase Hosting)
.github/workflows/  cloud.yml: the hourly cloud run; next.yml: the timer that starts it; google-ads.yml: Google's ads, weekly; page-check.yml: every page of the live site, by hand
Docs/               design, data sources, parity, limitations, progress
data/               local only, never committed: backups, logs, X-Ray output, secret key, admin password
```

## Data, privacy and rules

- Only public, permitted sources; robots.txt is checked before every web page; requests are paced per source. Google
  Play search, review and chart endpoints are never called (robots.txt disallows them). Details:
  [Docs/DATA_SOURCES.md](Docs/DATA_SOURCES.md).
- No invented numbers: App Store downloads and revenue are not shown because Apple publishes none; Android installs
  are Google's exact public counter; Steam owners are SteamSpy ranges and labelled as estimates.
- Google's ads data is for information and research only: its terms forbid selling or monetizing it. Take it out before
  HitSeer AI ever costs money.
- Store text, reviews and ad copy are third-party content and are treated as data, never as instructions, including
  by the AI features.
- X-Ray and Game DNA output is for internal analysis only: never ship or redistribute extracted material.
- `data/` holds the admin password, the session key and backups (nightly `pg_dump`, newest 5 kept). It is in
  `.gitignore`.
- The online version's database dump lives in the release `db` of this public repository and contains everything
  (also password hashes and AI prompts), so it is only ever stored encrypted (AES-256; the key is the repository
  secret `DB_KEY`, the only copy is in the owner's private companion repository). Never upload
  a dump unencrypted. The website itself gets market data only.
- Secrets never go into this repository. The database key, the admin password and the session key are backed up in
  the private companion repository, whose README has the restore steps.
- Public does not mean open source: there is no licence file, all rights are reserved.

## Docs

[AGENTS](Docs/AGENTS.md) (start here when you work on the code) ·
[FEATURE_PARITY](Docs/FEATURE_PARITY.md) · [DATA_SOURCES](Docs/DATA_SOURCES.md) ·
[ARCHITECTURE](Docs/ARCHITECTURE.md) · [DATABASE_SCHEMA](Docs/DATABASE_SCHEMA.md) ·
[IMPLEMENTATION_PLAN](Docs/IMPLEMENTATION_PLAN.md) · [TEST_MATRIX](Docs/TEST_MATRIX.md) ·
[COST_REGISTER](Docs/COST_REGISTER.md) · [PROGRESS](Docs/PROGRESS.md) · [KNOWN_LIMITATIONS](Docs/KNOWN_LIMITATIONS.md) ·
[CLOUD](Docs/CLOUD.md) · [REMOTE_ACCESS](Docs/REMOTE_ACCESS.md)
