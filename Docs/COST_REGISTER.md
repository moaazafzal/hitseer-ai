# Cost register

Target: €0 a month in new spending. Status 2026-12-05: **€0**. No card is used anywhere, no paid plan, no paid API.

| Item | Cost | Notes |
| --- | --- | --- |
| Hosting | €0 | Runs on the owner's Mac (127.0.0.1) |
| Remote access | €0 | Firebase Hosting Spark plan (static launcher page only, no billing account linked) and a Cloudflare quick tunnel (no account) |
| Database | €0 | PostgreSQL 17 (Homebrew, open source) |
| Backend | €0 | Python, FastAPI, psycopg, APScheduler, httpx, openpyxl, mcp SDK, google-play-scraper (page parser only) |
| Frontend | €0 | React, Vite, Tailwind, ECharts, TanStack Query, marked, DOMPurify, hls.js (Apache-2.0, preview videos) |
| App Store data | €0 | iTunes Search / Lookup API, legacy RSS, public product pages |
| Google Play data | €0 | Public listing and list pages allowed by robots.txt |
| Steam data | €0 | Store API, Web API (free key optional), SteamSpy |
| Ads data | €0 | AdScope (own tool), Meta Ad Library API (free token) |
| SDK data | €0 | Aqua extractor (own tool), apkeep / adb (open source), εxodus API (free token) |
| AI | €0 extra | Local Claude Code CLI on the owner's existing subscription; API-key variables are stripped so it cannot bill an API account. Ollama possible as a fully local alternative. Usage: on demand, plus one Radar digest per run and 40 AI tags a day |
| Tests | €0 | pytest, Playwright with the installed Chrome |
| Replaced subscription | saves $399 a month ($4,788 a year) | AppBird.ai Elite, per the planning document |

Costs that would appear only if the setup changes: a server instead of the Mac, a paid data provider, or an
Anthropic API key instead of the subscription. None of these is needed.
