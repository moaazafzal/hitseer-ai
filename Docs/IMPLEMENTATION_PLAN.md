# Implementation plan

The plan started from the owner's brief ("Can we build our own AppBird.ai for €0?") and the verified review of it on
2026-12-05. Phases 0-6 are done; section "Next" lists what is left, in priority order.

## Done

| Phase | Scope | Result |
| --- | --- | --- |
| 0. Research | AppBird's public feature list, free sources (live-checked: iTunes RSS / Lookup, Play pages and robots.txt, Steam APIs, SteamSpy, app-ads.txt, Meta Ad Library API terms, εxodus), what is blocked and why | [FEATURE_PARITY.md](FEATURE_PARITY.md), [DATA_SOURCES.md](DATA_SOURCES.md), [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) |
| 1. Core collection | Schema and migrations, polite HTTP client, App Store / Google Play / Steam adapters, ingest with change detection, scheduler with 27 jobs, backups | collecting since 2026-12-05 |
| 2. Analysis | Rule tags + manual + AI tags, offer tags, hidden-publisher evidence and noisy-OR links, Daily Radar, Market Pulse, Opportunity Engine, alerts (8 kinds, 3 channels) | running daily |
| 3. Web app | 32 routes: discover, search, app / studio / publisher pages, market, ads, X-Ray, AI, workspace, admin; light and dark themes; CSV / XLSX exports | all pages checked in Chrome |
| 4. API, MCP, AI | REST API with roles, CSRF and API keys; MCP server with the 15 AppBird tool names + 14 more; headless Claude Code (subscription, no API billing) for ask, ideas, GDD, art style, tagging, digest | live-checked |
| 5. X-Ray | Aqua extractor integration (upload, path, adb, APKPure), SDK categories, ad-account keys, Game DNA, εxodus import | real XAPK analysed |
| 6. Quality and handoff | 118 offline + 5 live tests, page screenshot checker, docs, LaunchAgent installer, private repo | this repo |
| 7. Finish (same day) | App Store preview videos from product pages with inline playback; pages load on demand (code splitting); worker keeps interval rhythm across restarts; studio counts after every collection job; stricter tag rules | done 2026-12-05 |

## Next

1. **Owner:** install the LaunchAgents (`scripts/install-launchd.sh install`) so collection survives restarts and
   logins. The agent did not install them (persistent system change).
2. **Owner:** add the free tokens (`SCOUT_META_ACCESS_TOKEN`, `SCOUT_EXODUS_TOKEN`, `SCOUT_STEAM_API_KEY`), restart,
   and check the Data health page; first live runs of those paths.
3. **After 7-14 days of history:** review Movers, install gains and Opportunity Engine output; tune Radar weights
   and the rising-app thresholds on real distributions.
4. **Publisher coverage:** run X-Ray (APKPure) on the top 100 Android games of watched studios to add SDK and
   ad-account evidence; review weak links on the publisher pages.
5. **Optional:** a switch to collect non-game apps; Ollama as a tested fallback; SSO proxy if the app is ever shared
   beyond the owner.
