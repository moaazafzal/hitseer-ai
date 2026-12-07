# Feature parity: AppBird.ai feature set vs HitSeer AI

Scope: every feature in the planning inventory ("Can we build our own AppBird.ai for €0?", 2026-12-05), which lists
AppBird's publicly documented features (pricing comparison, product pages, API and MCP docs). AppBird's logged-in
premium screens were not inspected, so parity is with the public description.

Status checked on 2026-12-05 against the running system with real data (first collection day).

The statuses are for the full app. The online version at <https://hitseer-ai.web.app> (since 2026-12-06, no Mac)
offers every read feature; AI, new X-Ray scans, workspace features (watchlists, saved searches, alerts, edits),
exports, the REST API and MCP need the full app on a Mac ([CLOUD.md](CLOUD.md#what-works-online)).

| Status | Meaning |
| --- | --- |
| **DONE** | Works now on real collected data; covered by tests or checked in the running app |
| **PARTIAL** | Works, but coverage is limited by what free, permitted sources offer (reason given) |
| **TOKEN** | Built and tested against saved responses; switches on with a free token; not yet verified live |
| **BLOCKED** | No free and permitted data source exists; the UI says so instead of showing anything invented |
| **NOT BUILT** | Deliberately out of scope for now (reason given) |

Where: UI path, `API` = REST route, `MCP` = tool name. Tests name the pytest file (see [TEST_MATRIX.md](TEST_MATRIX.md)).

## 1. Feature inventory

| # | Feature | Status | How HitSeer AI does it | Where | Tests |
| --- | --- | --- | --- | --- | --- |
| 1 | New game discovery | DONE (iOS, Steam) · PARTIAL (Android) | App Store "new free / new paid" feeds on all 175 storefronts twice a day (about 100 newest per feed), Steam new releases daily. Google Play has no permitted new-releases feed: Android games are found through category pages, the games home, related links, iOS bundle ids and studio pages. Announced games with a future date (App Store pre-orders, Steam coming soon) are listed under Upcoming and never counted as releases | `/new`, `/radar`; API `/api/feeds/new`; MCP `new_releases` | test_db, test_jobs |
| 2 | New app discovery (non-games) | PARTIAL | Collectors keep games only, on purpose (25K+ non-game rows per run are skipped). Any app can still be tracked by URL and searched with type "apps" | Track box, `/search?type=apps` | test_db (type filter) |
| 3 | Global search | DONE | Search box in the top bar: games, studios, publishers (full-text + trigram) | top bar; API `/api/search` | test_integration |
| 4 | Advanced search filters | DONE | 30+ filters: stores, genre, tags (all / any / none), offer tags, studio country, publisher, release window, updated within, inactive for, installs, ratings, rating, price, best rank, has video, status, SDK, engine, both stores, charting, list | `/search`; API `/api/apps`; MCP `search_apps` | test_db::test_search_filters |
| 5 | App Store integration | DONE | Lookup API, legacy RSS charts and new-app feeds, reviews RSS, product pages (IAP list, rating histogram, similar apps) | everywhere | test_parsers, test_live |
| 6 | Google Play integration | PARTIAL | Details pages (exact installs counter, ratings, histogram, IAP range, ads flag, developer contact), category / games home / studio pages. Not used because robots.txt disallows them: search, reviews API, charts | app pages, `/movers` | test_parsers, test_live |
| 7 | Steam integration | DONE | Weekly top 100 sellers (Steam Charts API, games only: hardware and DLC dropped), featured lists (new, top sellers, coming soon, specials), most played, appdetails, SteamSpy owner ranges and CCU. Full catalog with a free key (TOKEN) | `/steam`; MCP `steam_charts` | test_parsers, test_live |
| 8 | Top free games | DONE (iOS, Steam) · BLOCKED (Android) | App Store top free per country and genre. Android: Google publishes no permitted chart source, so Android momentum is ranked by exact daily install gains instead | `/charts`; MCP `top_charts` | test_db::test_chart_runs_set_best_rank |
| 9 | Top paid games | DONE (iOS) · BLOCKED (Android) | App Store top paid | `/charts` | same |
| 10 | Top-grossing games | DONE (iOS, Steam top sellers) · BLOCKED (Android) | App Store top grossing | `/charts` | same |
| 11 | Rankings by country | DONE (iOS) | US hourly; 10 markets with all 17 game genres daily; 30 more markets with the overall Games charts daily (600 charts a day) | `/charts` country picker | test_jobs |
| 12 | Trending games | DONE (iOS ranks) · PARTIAL (Android) | Rank movers per chart vs 6 hours, 1, 3 or 7 days (with less history: vs the oldest capture, labelled); Android: exact install gains over 7 days (needs two daily snapshots, so it fills in from day 2); Opportunity Engine "rising" list | `/movers`, `/opportunities`; MCP `top_movers`, `install_movers` | test_jobs |
| 13 | Rank history | DONE from 2026-12-05 | Every chart capture is stored (`chart_runs`); app pages chart up to three rank series | app page History tab; MCP `app_metrics_history` | test_db |
| 14 | App detail pages | DONE | Metrics, monetisation, store data, studio, publisher link, tags, IAP list, release notes, history, timeline, reviews, similar, ads, X-Ray, AI art brief | `/apps/:id` | test_integration, screenshots |
| 15 | Screenshots and video galleries | DONE | Store screenshots on app pages and in the Showcase. App Store preview videos (HLS) from the product pages of watched and top-50 charting games, played inline (muted at start; hls.js loads only on play); Google Play (YouTube) and Steam (mp4) promo video links | app page, `/showcase` | test_parsers, test_db, test_jobs; playback checked in Chrome |
| 16 | Developer profiles | DONE | Studio pages: portfolio, launches, country, contacts, publisher link with evidence, watch / star | `/studios/:id`; MCP `get_developer` | test_integration |
| 17 | Publisher profiles | DONE | 30 seeded hybrid / hyper-casual publishers (domains, SDK markers, account names), add more in the UI; linked studios and their games | `/publishers/:slug`; MCP `get_publisher` | test_db |
| 18 | Hidden publisher detection | DONE · PARTIAL coverage | Evidence: account name, privacy / e-mail / website domain, app-ads.txt manager domain and shared rare ad accounts, publisher SDK in an X-Ray, shared AdMob / AppLovin keys, ownership transfers, manual. Linked only when the combined score reaches 0.7; every link shows its evidence. 21 studios linked on day one | studio and publisher pages | test_db (publishers), test_integration (SDK) |
| 19 | Developer contact information | DONE | Google Play: e-mail, website, address, privacy policy. App Store: seller website. Public business contacts only | studio page, CSV export | test_parsers |
| 20 | Download history | PARTIAL | Android: Google's exact public install counter, one snapshot per day from 2026-12-05. iOS: Apple publishes none, so none is shown. Steam: SteamSpy owner ranges | app page History; MCP `app_metrics_history` | test_db |
| 21 | Download estimates | NOT BUILT (by rule) | No modelled estimates: they would be invented numbers. Exact Play counters and labelled SteamSpy ranges instead | — | — |
| 22 | Ratings and reviews | DONE (iOS) · PARTIAL (Android, Steam) | iOS: rating, count, 1-5 star histogram, 50 newest reviews per country (US, GB) for watched and top games (12K on day one). Android: rating, count, histogram; review texts BLOCKED (robots.txt disallows the review endpoints and the details page no longer embeds them). Steam: recommendation count | app page Reviews; MCP `app_reviews` | test_parsers, test_db |
| 23 | Version history | DONE from 2026-12-05 | Every version seen with notes, size, minimum OS; earlier versions are not reconstructable | app page Timeline | test_db::test_change_detection |
| 24 | Game update timeline | DONE | Update feed with release notes (store-reported for versions released in the 30 days before a game was first seen, detected after that); per-app timeline of every event (update, rename, price, monetisation, icon, screenshots, install milestone, transfer, removal) | `/updates`, app Timeline; MCP `app_timeline` | test_db |
| 25 | Ownership transfers | DONE | A tracked app changing developer account becomes a `developer_change` event | `/transfers`; MCP `transfers` | test_db::test_change_detection |
| 26 | Daily Radar | DONE | New games per day scored (linked publisher, starred studio, uncommon tag pairs, hybrid-casual signals, charting rank, Play installs, both stores, promo video, studio size) with reasons and picks; optional one-call AI digest | `/radar`, Overview; MCP `daily_radar` | test_jobs |
| 27 | Market Pulse | DONE | Release volume per store and day, mechanic trends by week, top tags, genres | `/pulse`; MCP `market_pulse` | test_integration |
| 28 | Advertising intelligence | DONE (Snapchat and Google, EU and Turkey) · PARTIAL (other networks) | Google (Play, YouTube, Search, other apps): every ad about games of the last 12 months, per company: running and new ads, formats, countries, how often and where shown, first day, a link to the ad; no pictures and no game names, because Google's files have none. Live from Snapchat's public Ads Gallery: every video and picture of a tracked game with views per country, views added since the last check, first day, number of ads that use it, the advertiser's own ad names; sorted by views, growth or date. A game without ads says what was searched and when. One-click searches in the Meta, TikTok and Apple libraries, and in Google's for a studio without a match. Meta Ad Library API for watched games with a TOKEN; AdScope captures of August 2026 (410 linked to games, previews expired). AppLovin, Mintegral, Unity, ironSource, Moloco: BLOCKED (no public library) | `/ads`, `/ads/google`, app Ads tab, studio page; MCP `search_ads`, `get_ad`, `google_advertisers`, `google_advertiser`; alert `new_ad` | test_snapchat, test_google_ads |
| 29 | Video ad discovery | DONE (Snapchat) · TOKEN (Meta) | Videos play in the card (muted) and in the detail window; story ads part by part, lens ads as their preview video | `/ads?format=video` | test_snapchat |
| 30 | Playable ad discovery | PARTIAL | Playables that run with Snapchat ads can be opened and played; no other network publishes them | `/ads?playable=true`; MCP `search_ads(playable_only)` | test_snapchat |
| 31 | X-Ray technical reports | DONE (Android) · TOKEN (εxodus) · BLOCKED (iOS) | Android build from upload, local path, phone (`adb`) or APKPure (`apkeep`): engine, Unity version, scripting backend, ABIs, SDK list by category, AdMob / AppLovin / Facebook ids, permissions, manifest. Automatic: the 10 biggest Android games without a recent report every 6 h (`xray_auto`, APKPure). iOS pages show the X-Ray of the Android build of the same game. εxodus tracker lists for 150 top Android games a day with a token. iOS builds are FairPlay-encrypted | `/xray`, app X-Ray tab; MCP `search_reports`, `get_report`, `list_xray_integrations` | test_integration (fixture), end-to-end run on a real XAPK |
| 32 | Game engine detection | DONE (Android builds) | From native libraries and data files | X-Ray | test_integration |
| 33 | SDK and ad network detection | DONE (Android builds) | Extractor signatures plus publisher SDK prefixes; categories: publisher, mediation, ads, attribution, analytics, crash, consent, payments, backend, social, engine libraries | X-Ray, search filter `sdk` | test_units, test_integration |
| 34 | SDK version detection | PARTIAL | Unity version, Play Billing library version and versions present in the extractor evidence; most SDKs do not expose a version in the build | X-Ray detail | test_integration |
| 35 | Game DNA analysis | DONE (Android builds) | Extractor `all` mode: code layout, decoded configs (economy, levels), asset inventory, summary. Internal analysis only | X-Ray "Game DNA" option | end-to-end run |
| 36 | Game mechanic tags | DONE | ~40 rule-based mechanic / theme / business tags with sources shown; AI tagging for games the rules miss (40 a day); manual add / remove that survives refreshes | app page, `/tags`; MCP `list_tags` | test_units, test_db, test_integration |
| 37 | Offer tags | DONE | free, paid, iap, ads, no_ads, subscription | search filter, app page | test_db |
| 38 | Developer country filters | PARTIAL | From the Google Play developer address (and manual edits). App Store sellers publish no address, so iOS-only studios are "unknown" unless set by hand | search filter `dev_country` | test_parsers (countries), test_db |
| 39 | Inactivity filters | DONE | Not updated for N days / updated within N days | `/search` | test_db |
| 40 | Metric range filters | DONE | Installs, ratings count, rating, price, best rank | `/search` | test_db |
| 41 | Saved searches | DONE (unlimited) | Save any filter set, alert on new matches | `/saved` | test_db::test_saved_search_alert_filters_new_games |
| 42 | Bookmarks | DONE (unlimited) | Lists of kind bookmarks | `/lists` | test_integration |
| 43 | Watchlists | DONE (unlimited) | Watched apps refresh first (priority 1); watched studios get portfolio checks | `/lists` | test_integration |
| 44 | Notifications and alerts | DONE | 8 rule kinds: watchlist change, app update, transfer, studio new app, saved-search match, install milestone, rank entry (top N), new ad. In-app bell and macOS notifications | `/alerts` | test_db (alerts), test_integration |
| 45 | Webhook alerts | DONE | Any http(s) URL, JSON body | `/alerts` | test_integration (validation) |
| 46 | AI game idea generation | DONE | Idea Lab: original concepts from collected evidence (opportunities, publisher launches, charting games, risers), stored with references; GDD generator per idea | `/ideas`; API `/api/ai/ideas` | checked live with Claude Code |
| 47 | AI Playground | DONE | Questions answered by Claude with the MCP database tools; runs and answers stored | `/ai` | checked live |
| 48 | Showcase gallery | DONE | Screenshot wall of games by any filter, plus ideas marked for the showcase | `/showcase` | screenshots |
| 49 | Publisher Hub | DONE | Publisher list with linked studios and games; add publishers | `/publishers` | test_integration |
| 50 | CSV and Excel exports | DONE (unlimited) | CSV / XLSX on search, studios, new releases, updates, charts, install movers (5,000 rows per export) | export links on tables | test_integration::test_exports |
| 51 | REST API | DONE | 79 endpoints, OpenAPI at `/api/docs`, API keys | `/api/*` | test_integration |
| 52 | All 15 equivalent MCP tools | DONE | Same 15 names, plus 14 extra tools | `python -m scout mcp` | test_integration (MCP) |
| 53 | Multi-user accounts and permissions | DONE | admin / member / viewer, API keys per user, login throttling | Settings | test_integration::test_roles |
| 54 | SSO / SAML | NOT BUILT | Local accounts only (single-owner install). If needed later, put an SSO proxy such as oauth2-proxy or Authelia in front | — | — |
| 55 | 99.9% uptime guarantee | NOT APPLICABLE | Runs on the owner's Mac. LaunchAgents restart crashed processes; overdue jobs catch up at start; nightly backups | `scripts/install-launchd.sh` | — |
| 56 | Millions of continuously updated apps | PARTIAL | 14.8K games tracked after the first day, growing daily. Growth is limited by polite pacing (App Store lookups 15 a minute in batches of 150; one Play page every 2 s) | `/health` | — |

## 2. The 24 planned sections

| # | Section | Status | Where |
| --- | --- | --- | --- |
| 1 | Dashboard | DONE | `/` Overview |
| 2 | New Releases | DONE | `/new` |
| 3 | Top Charts | DONE (iOS) | `/charts` |
| 4 | Trending Games | DONE | `/movers` |
| 5 | Daily Radar | DONE | `/radar` |
| 6 | Market Pulse | DONE | `/pulse` |
| 7 | Steam Explorer | DONE | `/steam` |
| 8 | Publisher Explorer | DONE | `/publishers`, `/publishers/:slug` |
| 9 | Developer Explorer | DONE | `/studios`, `/studios/:id` |
| 10 | Competitor Tracker | DONE | watchlists (`/lists`) + alerts (`/alerts`) + `/compare` |
| 11 | Ad Intelligence | PARTIAL | `/ads` |
| 12 | X-Ray Lab | DONE (Android) | `/xray`, `/xray/:id` |
| 13 | Game DNA | DONE (Android) | `/xray` with "Game DNA" |
| 14 | Game Comparison | DONE | `/compare` |
| 15 | Ownership Transfers | DONE | `/transfers` |
| 16 | Update Timeline | DONE | `/updates`, app Timeline tab |
| 17 | AI Playground | DONE | `/ai` |
| 18 | AI Game Ideas | DONE | `/ideas`, `/ideas/:id` |
| 19 | Showcase Gallery | DONE | `/showcase` |
| 20 | Bookmarks and Watchlists | DONE | `/lists`, `/lists/:id` |
| 21 | Saved Searches | DONE | `/saved` |
| 22 | Alerts | DONE | `/alerts` |
| 23 | Reports and Exports | DONE | CSV / XLSX links on every table (no separate page) |
| 24 | Administration and Data Health | DONE | `/health`, `/settings` |

Extra pages: Opportunities (`/opportunities`), Tags and Genres (`/tags`), App Search (`/search`), app pages by store
key (`/apps/ios/<id>`, `/apps/android/<package>`).

## 3. Beyond AppBird (planned additions)

| Feature | Status | How |
| --- | --- | --- |
| Game Opportunity Engine | DONE (history-dependent parts PARTIAL until 7 days of snapshots) | Five scored lists with evidence: rising apps (install / rating growth), tag momentum (mechanics gaining launches), tag combos (mechanic pairs that chart), niche gaps (mechanics whose games have high median Play installs but few launches in the last 10 weeks), publisher focus (what publishers ship now); `/opportunities`, MCP `opportunities` |
| Game mechanic classification | DONE | Rules + AI tagging + manual, with sources |
| AI art-style analysis | DONE | Claude reads the icon and screenshots: style, palette, perspective, proportions, UI patterns; app page "AI art brief" |
| Progression and monetisation research | PARTIAL | Monetisation from store data (IAP lists, ads flags, offer tags); progression from Game DNA configs and the GDD generator. No automated gameplay capture |
| Original concepts and GDDs | DONE | Idea Lab and GDD generator (14 sections, implementation prompts), grounded in collected evidence |

## 4. AppBird MCP tool names

| AppBird tool | HitSeer AI | Notes |
| --- | --- | --- |
| search_apps | DONE | same filters as App Search |
| get_app | DONE | |
| app_metrics_history | DONE | daily snapshots + ranks |
| get_developer | DONE | |
| top_charts | DONE (iOS, Steam) | Android: use `install_movers` |
| top_movers | DONE | |
| app_timeline | DONE | |
| new_releases | DONE | |
| list_tags | DONE | |
| list_categories | DONE | |
| search_ads | DONE (Snapchat) · PARTIAL | Snapchat live; AdScope captures; Meta (token) |
| get_ad | DONE | |
| list_xray_integrations | DONE | |
| search_reports | DONE | |
| get_report | DONE | |

Extra tools: `search_developers`, `list_publishers`, `get_publisher`, `transfers`, `app_reviews`, `similar_apps`,
`compare_apps`, `install_movers`, `opportunities`, `market_pulse`, `daily_radar`, `steam_charts`, `data_coverage`,
`run_sql`.
