# Cost register

Target: €0 a month in new spending. Status 2026-12-06: **€0**. No card is used anywhere, no paid plan, no paid API.

| Item | Cost | Notes |
| --- | --- | --- |
| Online version: compute | €0 | GitHub Actions in a public repository: standard runners are free without a minute limit; hourly runs use about 240 minutes a day. (Until 2026-12-06 the repository was private: 2,000 free minutes a month, four runs a day.) No payment method on the account, so GitHub could never bill |
| Online version: hosting | €0 | Firebase Hosting Spark plan (10 GB stored, 360 MB a day served), static files only, no billing account linked |
| Online version: database storage | €0 | Encrypted `pg_dump` files as release assets of the repository (no quota, 2 GiB per file) |
| Full app | €0 | Runs on a Mac (127.0.0.1) when wanted; the earlier remote access used the same Firebase project and a Cloudflare quick tunnel (no account) |
| Database | €0 | PostgreSQL 17 (Docker image in Actions, Homebrew on a Mac; open source) |
| Backend | €0 | Python, FastAPI, psycopg, APScheduler, httpx, openpyxl, mcp SDK, google-play-scraper (page parser only) |
| Frontend | €0 | React, Vite, Tailwind, ECharts, TanStack Query, marked, DOMPurify, hls.js (Apache-2.0, preview videos) |
| App Store data | €0 | iTunes Search / Lookup API, legacy RSS, public product pages |
| Google Play data | €0 | Public listing and list pages allowed by robots.txt |
| Steam data | €0 | Store API, Web API (free key optional), SteamSpy |
| Ads data | €0 | Snapchat Ads Gallery API (public, no key), Google Ads Transparency Center files (public download, no login, no BigQuery; a weekly run of about 20 minutes on a free runner), AdScope (own tool), Meta Ad Library API (free token) |
| SDK data | €0 | Aqua extractor (own tool), apkeep / adb (open source), εxodus API (free token) |
| AI | €0 extra | Local Claude Code CLI on the owner's existing subscription; API-key variables are stripped so it cannot bill an API account. Ollama possible as a fully local alternative. Usage: on demand, plus one Radar digest per run and 40 AI tags a day |
| Tests | €0 | pytest, Playwright with the installed Chrome |
| Replaced subscription | saves $399 a month ($4,788 a year) | AppBird.ai Elite, per the planning document |

Costs that would appear only if the setup changes: making the repository private again with hourly runs (more than
the free 2,000 minutes a month; go back to four runs a day instead), larger runners (never free), Firebase Blaze (needed
only for a sign-in or server code), a paid data provider, or an Anthropic API key instead of the subscription. None
of these is needed.
