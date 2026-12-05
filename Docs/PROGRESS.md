# Progress

## Status (2026-12-05, evening)

Version 1.0 is built, tested and collecting. Phases 0-6 of [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) are done;
every feature's status is in [FEATURE_PARITY.md](FEATURE_PARITY.md).

| | |
| --- | --- |
| Web app | <http://127.0.0.1:8710>, user `admin`, password in `data/admin-password.txt` (change it in Settings) |
| Processes | worker and server running in the background (nohup); LaunchAgents written, not installed yet (owner step) |
| Tests | 118 offline passed, 5 live passed, all pages checked in Chrome (light; dark spot-checked) |
| Repo | github.com/moaazafzal/aqua-scout (private) |

## Data after the first collection day

| | Count |
| --- | --- |
| iOS games | 14,376 (8,567 with full Lookup details at 18:15; the rest are queued, 3,000 per 20 minutes) |
| Android games | 252 with full details; 4,999 packages queued for discovery (250 an hour) |
| Steam games | 160 |
| Studios | 8,975 (21 linked to a publisher with evidence) |
| Chart captures | 918 in the first 24 h (600 a day + US hourly) |
| App Store reviews | 12,416 |
| Ad creatives | 1,318 from AdScope (410 linked to tracked games) |
| Change events | 17,057 (first seen, new releases; updates and transfers start once apps are seen twice) |
| Database | first nightly backup taken; see Data health for the current size |

## Log

### 2026-12-05

- Planned from the owner's brief, verified data sources live, built the platform: schema, collectors for App Store,
  Google Play and Steam, ingest with change detection, 27 jobs, analysis (tags, publishers, radar, pulse,
  opportunities, alerts), REST API, MCP server (29 tools), AI via the local Claude Code CLI, X-Ray via the Aqua
  extractor, web app with 32 routes, docs.
- UI check of every page in Chrome; fixes: business tags were shown as mechanics in Pulse, store labels in legends,
  wrapping buttons, a crash on the Data health page (schedule object), expired ad previews, notices for the short
  history.
- Fixed while testing: the App Store histogram mixed floats and ints (job crash); one slow host paused all app-ads.txt
  fetches (breaker is now per host); manual tag removals were undone by refreshes; rank alerts repeated on every
  chart run; bare App Store ids (`1482155847`) were rejected by Track; alert links had no page; exports were capped at
  500 rows.
- Hardening: MCP `run_sql` runs exactly one statement (a `SET ...; SELECT ...` could switch the timeout off before);
  API keys resolve without the password hash; duplicate usernames return 400; equal work for unknown usernames at
  login; X-Ray only accepts APK-family files or folders with APKs; FastAPI lifespan instead of the deprecated startup
  hook.
- **Data fix:** App Store enrichment looked apps up in whichever storefront had listed them last, so localised titles
  and local prices looked like 303 renames and 372 price changes. Deleted those events (note in table `kv`,
  key `cleanup_2026_12_05`), made the lookup storefront sticky, compare titles and prices only within one
  storefront, and switch apps once to the US storefront when they are sold there. Regression tests added.
- Fixed after the UI review: studio game counts were refreshed only by the nightly jobs, so 5,565 new studios showed
  "Games 0" (counts are now refreshed after every collection job, about 80 ms); the brain-teaser rule matched the
  word "tricky" anywhere, which tagged Subway Surfers (character "Tricky") as a brain teaser (now only as the first
  title word or before a puzzle word).
- Worker restarts reset every interval timer, so the hourly Play discovery and the 6-hourly ads import waited a
  whole interval after each restart (Play discovery last ran 17:27, next would have been 19:13). Interval jobs now
  resume one interval after their last run. Verified live: run 57 of App Store enrichment (US-first fix) moved 1,980
  apps to the US storefront, updated 3,000 and created 0 rename or price events.
- Finished the last buildable items: App Store preview videos (parsed from the product pages the worker already
  reads, no extra requests; played inline in the app page gallery, muted at start, hls.js loaded only on play;
  pages read before the parser change are fetched again once by the paced job); the web app loads pages on demand
  (core bundle 409 kB instead of 1 MB). Fixed the 4X strategy rule ("conquer jelly" tagged Candy Crush as strategy
  and midcore; 531 wrong tags removed, 17 real strategy games added).
- Added: εxodus tracker import job (needs a free token), promo video links on app pages, apkeep check in `doctor`,
  `.env.example`, LaunchAgent installer, test suite, docs.

## Open

1. Owner: `scripts/install-launchd.sh install` (auto-start at login, restart on crash).
2. Owner: free tokens for Meta Ad Library, εxodus, Steam (see README).
3. Review Movers / Opportunities once 7-14 days of history exist.
4. Test data left in the live database from API checks: list "Test watch" with Royal Match iOS, alert rule "Watch
   updates", saved search "sort games", manual tag `match3` on Royal Match iOS, API key "test", AI ideas 1-3. Delete
   them in the UI when no longer useful.
