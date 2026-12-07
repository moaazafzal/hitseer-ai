# Architecture

```
                 App Store (RSS, Lookup, pages)   Google Play (details, lists)   Steam / SteamSpy
       app-ads.txt   Snapchat Ads Gallery   Meta Ad Library*   εxodus*   AdScope DB   Aqua extractor (APK/XAPK)
       Google Ads Transparency Center (read once a week on GitHub: scout google-ads -> one file -> job google_ads)
                                         |   (* with a token)
                                         v
  +---------------------------- worker (python -m scout worker) ----------------------------+
  |  APScheduler, 31 jobs, advisory lock per job, job_runs history, catch-up on start         |
  |  sources/*  ->  ingest.py (records -> apps / developers / snapshots / versions / events)  |
  |  analysis/* (tags, publishers, radar, opportunities, alerts)  xray.py  ai/* (digest, tags)|
  +--------------------------------------------+---------------------------------------------+
                                               v
                            PostgreSQL 17  (database "aquascout", 34 tables)
                 role aquascout_reader: SELECT on market tables only, read-only, 20 s timeout
                                               ^
          +------------------------------------+------------------------------------+
          |                                    |                                    |
  server (python -m scout serve)       MCP server (python -m scout mcp)     AI tasks (ai/tasks.py)
  FastAPI: REST /api/*, auth,          31 read-only tools over stdio;       headless `claude -p` with the
  exports, SPA (web/dist)              run_sql as aquascout_reader          MCP server attached, or Ollama
          ^                                    ^                                    |
          |                                    |                                    |
    browser (React UI)            Claude Code / Codex / any MCP client   <----------+
```

## Online version (no Mac)

Since 2026-12-06 the live copy runs in GitHub Actions ([CLOUD.md](CLOUD.md)): about every hour a workflow starts
Postgres 17 in Docker, restores the database from the encrypted dump in the release `db`, runs the due jobs for 7
minutes in seven parallel lanes (`scout/cloud.py`; jobs stop at a deadline and continue next run; daily lists keep a
cycle that spans several runs), analyses, saves the database encrypted,
exports the read-only data as JSON (`scout/static_export.py`) and deploys it with a static build of the web app to
Firebase Hosting. In the browser, `web/src/static.ts` answers the app's GET requests from those files, so the same
pages work with no server.

```
GitHub Actions: Postgres (Docker) <- release "db" -> cloud-run (7 lanes) -> pg_dump -> release "db"
                                                  -> export-static + build:static -> Firebase Hosting -> browser
```

## Processes

| Process | Command | Notes |
| --- | --- | --- |
| Worker | `python -m scout worker` | Runs the schedule. One APScheduler thread pool (6 threads), `coalesce` and `max_instances=1`, 6 h misfire grace. A Postgres advisory lock per job prevents overlaps, also with manual runs from the CLI or the Admin page |
| Server | `python -m scout serve` | Uvicorn on 127.0.0.1:8710. Startup runs migrations and seeds (`setup.init`). Serves the built UI from `web/dist` |
| MCP | `python -m scout mcp` | Started by the MCP client (Claude Code) on demand, stdio |
| AI runs | `claude -p ...` subprocesses | Started by the server or worker per AI task; time-boxed (420 s default, 900 s for GDDs) |

LaunchAgents (`scripts/install-launchd.sh`) keep the worker and server running across logins and crashes.

## Data flow

1. **Collect.** A job calls a source adapter, which returns normalised records (`platform`, `store_id`, fields,
   `developer`, `full`, `source`, for App Store also `market`).
2. **Ingest.** `ingest.upsert_app` upserts the developer and the app in one transaction. Full records overwrite
   fields, write the day's snapshot (`app_snapshots`), store versions and compare with the previous state:
   `version_update`, `title_change`, `developer_change` (transfer), `price_change`, `monetization_change`,
   `icon_change`, `screenshots_change`, `installs_milestone`, `removed` / `relisted`. Partial records only fill
   gaps. Rule tags and offer tags are recomputed; iOS and Android versions of a game are linked by bundle id.
3. **Rank.** Chart captures are stored as ordered id arrays (`chart_runs.app_ids`), so any past chart and any rank
   history can be rebuilt; `apps.best_rank` and `last_chart_at` are kept for filtering.
4. **Analyse.** Publisher evidence and links, Radar days, opportunity scores, AI tags, alert evaluation.
5. **Read.** The UI, REST API and MCP tools all read through `queries.py` (one filter builder `_where` for every
   search surface).

## Security model

- Bound to 127.0.0.1. Local accounts with scrypt hashes; roles viewer / member / admin; login throttling (8 failures
  per 5 minutes per address); session cookie (signed, 14 days, SameSite=Lax) plus a CSRF token header for every
  write; API keys (`sk_scout_...`, stored as SHA-256) for scripts.
- The AI and the MCP `run_sql` tool use the `aquascout_reader` role: SELECT on market tables only (not `users`,
  `api_keys`, `alert_rules`, `ai_runs`, `lists`, `saved_searches`), read-only transactions, 20 s statement timeout,
  one statement per call.
- Headless Claude gets only the HitSeer AI MCP tools (and `Read` on a temporary folder for art-style analysis), runs
  outside the repo, and has API-key variables removed from its environment.
- Third-party text is marked as untrusted in every AI prompt; Markdown from AI output is sanitised (DOMPurify) before
  it is shown.
- X-Ray accepts APK-family files or folders of APKs only, checks free disk space first, and deletes unpacked builds
  afterwards unless told to keep them.
- Postgres uses local trust authentication (Homebrew default): any local user account can connect. The read-only
  role protects against an AI writing by mistake or by prompt injection, not against someone with a shell on the Mac.

## Scaling notes

- Volume today: about 15K games and 9K studios after the first day, 165 MB. Snapshots grow by one row per enriched
  app per day; `maintenance` keeps one snapshot per week (Mondays) for days older than 400 days and prunes job history after 60 days.
- The limit is source pacing, not the database: App Store Lookups at 15 calls a minute (150 ids each), one Play page
  every 2 s. More coverage means more time, not more hardware.
- Moving to a server later: the same processes run on any Linux host with Postgres; set `SCOUT_HOST`, put a TLS
  reverse proxy (and SSO if wanted) in front, and switch Postgres to password authentication.
