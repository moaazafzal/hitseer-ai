# Test matrix

```bash
.venv/bin/python -m pytest              # offline suite (150 tests); drops + recreates aquascout_test
.venv/bin/python -m pytest -m live      # 5 live checks against the real stores
.venv/bin/python scripts/screenshots.py OUT [--dark] [--pages /a,/b]   # UI check in Chrome via Playwright
```

Last run 2026-12-06 (after open access): **150 passed** offline, **5 passed** live (2026-12-05), all 31
page views (every route plus Upcoming, Movers 6 h, an X-Ray report, an idea, Compare) load without page errors,
console errors or failed API calls; the new name shows in the UI and the API title; the Firebase launcher answers at
https://hitseer-ai.web.app.

## Automated

| File | Tests | Covers |
| --- | --- | --- |
| `test_parsers.py` | 34 | App Store RSS (partial rows, single-entry feeds, paid / non-game rows), Lookup normalisation and 150-id batching, storefront `market`, reviews RSS, product page (1-5 star histogram as ints, IAP list, info, similar, more by developer, preview videos with posters, non-https video URLs dropped, unknown without a media shelf), IAP price ranges; Google Play details mapping (store tags, "Varies with device", numeric developer id, histogram, related packages), unparseable pages; app-ads.txt parsing (comments, variables, relationships), domains and registrable domains; Steam appdetails, weekly top sellers (games only: hardware and DLC dropped, ranks among games), SteamSpy owner ranges, release dates; developer country from addresses |
| `test_units.py` | 41 | Store URL / id parsing for tracking (and rejects), rule tags (title, store tags, description-only patterns, character names such as Subway Surfers' "Tricky" are not brain teasers, strategy needs war / 4X phrases in descriptions ("conquer jelly", "4x points" do not count), business heuristics), tag catalogue integrity, X-Ray SDK categories and ad-account keys, ad media expiry read from signed links (fbcdn `oe`, TikTok `x-expires`), Meta creatives never keep the access token, AdScope library page kept apart from the landing page, polite HTTP client: robots.txt blocks before any request, 404 / 4xx handling, retries then give-up, per-host circuit breaker isolation, generic User-Agent |
| `test_db.py` | 33 | Ingest: new full app (events, tags, offer tags, developer, version, snapshot), old releases, partial rows never overwrite, change detection (update, rename, transfer, price), updates without version numbers, Android icon / screenshots / install milestone / monetisation changes, cross-store counterparts, removed and relisted, chart ranks, review de-duplication, App Store page extras, preview videos (stored, kept when unknown, survive Lookups, cleared when removed); **storefront regression** (KR then US lookup is not a rename or price change; sticky storefront); manual tag removal survives refresh; publisher noisy-OR threshold, store evidence and generic hosts, a website on the publisher domain alone links (0.7 rounding), repeated evidence of one kind counts once, app-ads.txt overlap evidence is stable between runs, manual links never overwritten, app-ads.txt manager domain; store-reported updates (first full record, not for first releases or old updates); upcoming pre-orders are not releases (feeds, overview, pulse, default sort last); Movers fall back to the oldest capture and say so, 6-hour windows; iOS pages show the Android X-Ray of the same game; worker and server can migrate at the same time; search filters (stores, type, tags all / any / none, studio country, release window, ratings, installs, both stores, offer tags, studio name) and limits; alerts: event cursor, rank-entry de-duplication per chart, saved-search matches |
| `test_integration.py` | 16 | X-Ray queue validation (missing file, non-build file, empty folder, bad package, bad source), X-Ray report parsing from a synthetic extractor output (engine, Unity, ABIs, keys, billing version, SDK categories, publisher SDK prefixes, re-parse idempotent) and the publisher link it produces, X-Ray without extractor fails cleanly; εxodus import (skipped without token, newest report, tracker names, 30-day re-check); MCP app references, tool output, `run_sql` (counts, LIKE with %, no access to users / API keys, no writes, one statement only, truncation); REST API: login required, wrong passwords, unknown API routes, CSRF on session writes, roles (viewer, member, admin; duplicate users; weak passwords; other users' lists), API keys (no CSRF, revocation), 43 read endpoints with data (including Upcoming and Movers by hours), 404s, AI off returns "unavailable", CSV and XLSX exports, tag editing, watchlist items and alert rules end to end, SPA fallback and path traversal |
| `test_jobs.py` | 8 | Every job schedule is a valid APScheduler trigger; offline jobs (tag_refresh, publishers, radar, opportunities, alerts, xray_queue, ai_tagging) run and are recorded; advisory lock skips overlapping runs; App Store enrichment tries the US storefront once and creates no false change events; collection jobs refresh studio game counts; after a restart, interval jobs resume one interval after their last run; product pages read by an older parser are fetched again once; `xray_auto` queues the biggest Android games once and skips recent reports |
| `test_open_access.py` | 6 | Open access: off by default (sign-in stays); on the Mac it opens as the account's role, writes still need the CSRF token; through the tunnel role member, admin routes and API keys refused, paths hidden; DNS-rebinding Host gets no session; switching off ends open sessions; AI runs and X-Ray requests capped through the tunnel, not on the Mac |
| `test_remote.py` | 12 | Remote access: security headers on every response (also errors), Secure cookie + HSTS only over https through the tunnel, API docs 404 for remote visitors, sign-in limits per visitor and for all remote visitors together (the Mac itself never blocked), X-Ray of Mac paths / adb refused remotely and still checked normally on the Mac, `/api/healthz` CORS for the launcher origin only; `remote_publish` off by default, deploys only when the tunnel address changes (force redeploys), waits for a working tunnel, keeps the last good address when a deploy fails, accepts only plain hostnames from cloudflared; `deploy_page` keeps the last published address (none on first setup); `publish_now` (used by `remote.sh start`) retries only while a new tunnel does not answer yet, up to its deadline |
| `test_live.py` (`-m live`) | 5 | iTunes Lookup and RSS, Google Play details (installs over 1M for a known game), Play robots.txt still allows details and disallows search, Steam appdetails |

## Checked by hand or end to end (not in pytest)

| What | How | Result 2026-12-05 |
| --- | --- | --- |
| Every UI page, light mode | `scripts/screenshots.py` over all routes, screenshots reviewed | all OK |
| Dark mode | same script with `--dark` on 5 pages | all OK |
| App Store preview playback | Playwright in Chrome 158 (muted, `--mute-audio`): press play on Candy Crush and Clash Royale | plays through hls.js (Chrome's native HLS claims support but fails these streams) |
| Chart palette | dataviz validator, light and dark | pass (light contrast warning handled by tooltips and table views) |
| X-Ray on a real build | Rumble Heroes XAPK through the extractor | engine, Unity 2021.3, IL2CPP, SDKs, keys parsed |
| AI Playground and Idea Lab | live headless Claude Code with the MCP tools | answers grounded in the database; ideas stored |
| Worker | all 28 jobs scheduled; 25 ran on day one (2 wait for tokens or their time); `xray_auto` ran at 22:03 and produced 10 reports | ok / skipped with reason |
| Firebase launcher | `scripts/remote.sh page`, then curl + headless Chrome on https://hitseer-ai.web.app and a deep link | 200, title "HitSeer AI", no-cache, nosniff, DENY, noindex; "Not set up yet" without a tunnel; no page errors. With open access (2026-12-06): lands on Overview with no sign-in page at 1280 and 390 px, "open access · member", no Log out, no Team tab, 0 console errors; search hint fits at 320/390/1280 px. With the tunnel (2026-12-06, headless Chrome + curl): deep link forwarded with its path, sign-in through the tunnel, `Secure` + `HttpOnly` cookie, Overview with data, HSTS, CORS only for the launcher origin, API docs 404, API 401 without a session |
| Live collection | 14.4K iOS, 250+ Android, 160 Steam games, 9K studios, 918 chart captures, 12.4K reviews in the first hours | see PROGRESS.md |

## Not covered yet

- Ollama provider (no local model installed); the Claude provider is the tested path.
- Meta Ad Library and εxodus against the live APIs (need tokens); both are tested against saved responses.
- LaunchAgents (written and syntax-checked; not installed by the agent: the owner installs them).
- Webhook delivery to a real endpoint (rule validation is tested; the HTTP post is a plain `httpx.post`).
