# Data sources

Every source is public and free. All web requests go through `scout/http.py`: one pacing lane per source, robots.txt
checked before each web page (cached 24 h), retries with back-off on 429 / 5xx, and a circuit breaker that pauses a
source (or, for app-ads.txt, a single host) for 30 minutes after 5 exhausted requests in 10 minutes. The
User-Agent is `HitSeerAI/1.0 (private game research tool)`: no personal details. Health per source (last success,
last error, requests today, robots blocks) is on the Data health page.

## In use

| Source key | What | Endpoint | Pacing | Auth | Used by |
| --- | --- | --- | --- | --- | --- |
| `itunes_rss` | App Store charts (top free / paid / grossing per country and genre, 100 max) and "new free / new paid" feeds (about 100 newest per storefront), customer reviews (50 per page) | `itunes.apple.com/{cc}/rss/...` (legacy RSS) | 1 request / s | none | apple_charts_hourly, apple_charts_daily, apple_new_apps, apple_reviews |
| `itunes_api` | Full metadata in batches of 150 ids, developer portfolios, search | `itunes.apple.com/lookup`, `/search` (documented iTunes Search API, about 20 calls / min allowed) | 1 call / 4 s (15 / min) | none | apple_enrich, apple_discovery, apple_dev_watch, cross_store, Track |
| `apple_web` | Product page extras: IAP price list, 1-5 star rating counts, preview videos (HLS stream + poster), similar apps, more by developer | `apps.apple.com/{cc}/app/id{id}` (robots.txt allows `/{cc}/app/`) | 1 page / 2 s, robots | none | apple_pages (charted / watched games, 90 per run) |
| `play_web` | Listing details: exact install counter, ratings, histogram, IAP range, ads flag, developer contact and the company name that Google verified, updated date, screenshots, video; category, games home and studio pages for discovery | `play.google.com/store/apps/details`, `/store/apps/category/*`, `/store/games`, `/store/apps/dev(eloper)` | 1 page / 2 s, robots | none | play_refresh, play_discovery, play_seed_lists, play_dev_watch |
| `steam_store` | Featured lists (new, top sellers, coming soon, specials), appdetails | `store.steampowered.com/api/featuredcategories`, `/api/appdetails` | 1 request / 1.6 s (about 190 per 5 min; Steam allows about 200), robots | none | steam_daily |
| `steam_api` | Most played; weekly top 100 sellers (games only); full catalog (incremental) | `api.steampowered.com/ISteamChartsService/GetMostPlayedGames`, `IStoreTopSellersService/GetWeeklyTopSellers`, `IStoreService/GetAppList` | 1 / s | catalog needs `SCOUT_STEAM_API_KEY` | steam_daily, steam_catalog |
| `steamspy` | Owner ranges, CCU, playtime (estimates, labelled as such) | `steamspy.com/api.php` | 1 / 1.2 s, robots | none | steam_daily |
| `app_ads_txt` | Developers' app-ads.txt files (IAB standard, public by design) for publisher detection | `https://{domain}/app-ads.txt` | 1 / 0.5 s overall, robots, per-host breaker | none | app_ads_txt (500 domains a day) |
| `snap_api` | Snapchat Ads Gallery: every ad shown on Snapchat in the EU and Turkey in the last 12 months, with who paid, first day, views per country, video or picture, playable, and the App Store id and Play package it advertises | `POST adsapi.snapchat.com/v1/ads_library/ads/search` ([documented](https://developers.snap.com/marketing-api/Ads-Gallery-Api/using-the-api) as open to third parties without a token; kept because of the EU Digital Services Act) | 1 request / 1.5 s (no limit documented) | none | snap_ads |
| `google_ads` | Google Ads Transparency Center: every ad Google showed in the EEA and Turkey in the last 12 months (Google Play, YouTube, Search, Maps, Shopping, other apps and sites), with advertiser, format, topic, first and last day per country and, 90 days later, how often and where it was shown. No ad text, picture or app name | [Data files](https://storage.googleapis.com/ads-transparency-center/api-data/README.txt) at `storage.googleapis.com/ads-transparency-center/api-data/creative-stats/`, for free download without a login (EU Digital Services Act): 2,500 files, 426 GB | once a week, 4 files at a time, streamed, nothing stored | none | workflow `google-ads`, then job google_ads |
| `meta_api` | Meta Ad Library API: ads delivered in the EU/UK for watched games | `graph.facebook.com/{v}/ads_archive` | 1 / 1.5 s | `SCOUT_META_ACCESS_TOKEN` (free; identity confirmation) | ads_import |
| `exodus` | εxodus Privacy tracker reports for Play packages, tracker catalogue | `reports.exodus-privacy.eu.org/api/search/{pkg}/details`, `/api/trackers` | 1 / s | `SCOUT_EXODUS_TOKEN` (free account) | exodus_trackers (150 a day) |
| AdScope DB | The studio's own ad collector (Aqua-Games/ads-scraper), read-only import with its provenance | local Postgres `adscope` | — | local | ads_import |
| Aqua extractor | Android build analysis (X-Ray, Game DNA) | `~/Desktop/Aqua/extractor/extract.sh detect|all` | one build at a time, disk guard | local | xray_queue |
| apkeep / adb | Getting an Android build: APKPure download (`apkeep`), or pulling an installed app from the owner's phone (`adb`) | local tools | on request; `xray_auto` queues 10 APKPure downloads every 6 h | none | X-Ray, xray_auto |
| Claude Code CLI | AI features, on the owner's subscription; API-key variables are stripped so it never bills an API account | local `claude -p` | on request + 2 small daily tasks | owner's login | ai/* |
| Ollama (optional) | Local model alternative | `127.0.0.1:11434` | — | none | ai/* |

## Deliberately not used

| What | Why |
| --- | --- |
| Google Play search (`/store/search`), reviews (`/store/getreviews`), the `/_/` batchexecute RPC used by scraper libraries for search, reviews, top charts and similar lists | Disallowed by play.google.com/robots.txt; Google's terms forbid automated access against robots.txt. Consequence: no Play top charts, no Play review texts, no Play search. Android momentum is measured with exact install gains instead. A live test checks that `/store/search` is still disallowed |
| facebook.com/ads/library web pages | Disallowed by robots.txt; the official Ad Library API is used instead (token) |
| TikTok ad library and Creative Center | Disallowed for automation by robots.txt. The official way is TikTok's [Commercial Content API](https://developers.tiktok.com/products/commercial-content-api) (ads shown in the EU): free, but the owner would have to apply for a key |
| The pages of Google's Ads Transparency Center, for ad pictures, videos and the advertised app | Google publishes them for people only, the files for programs leave them out. AppsXray has a browser extension that records these pages while its users look at them; we link every ad to its page instead. The BigQuery copy of the files (`google_ads_transparency_center`) has the same fields and needs a Google Cloud login |
| AppsXray's ad library | Another service's collection: its robots.txt shuts out programs. Its numbers come from the same files of Google as ours |
| Apple Ad Repository (App Store ads in the EU) | Apple documents an API, but robots.txt on its host disallows everything |
| AppLovin, Mintegral, Unity Ads, ironSource, Moloco creative libraries | Not public |
| Paid market data (Sensor Tower, data.ai, AppMagic, AppBird itself) | Costs money; bulk-copying another service's data is not allowed |
| iOS app binaries | FairPlay-encrypted; decrypting needs a jailbroken device and breaks Apple's terms |
| Download / revenue estimate models | Would be invented numbers |

The libraries of Meta, TikTok and Apple, and Google's with the pictures, are still one click away: the Ads tab of every game and the Ad Library
have buttons that open their search pages for a person, filled in where the library allows it (`OtherLibraries` in
`web/src/components/Ads.tsx`).

## Collection schedule (worker)

| Job | When | Notes |
| --- | --- | --- |
| apple_charts_hourly | every 60 min | US top free / paid / grossing (Games) |
| apple_charts_daily | 03:10 | 10 markets x 17 game genres x 3 charts + 30 markets x 3 overall charts = 600 charts |
| apple_new_apps | 05:00, 17:00 | 175 storefronts x 2 feeds; games kept |
| apple_enrich | every 20 min | up to 3,000 Lookups per run; new apps first, watched daily, charting every 3 days, others every 10 days; tries the US storefront first for apps seen elsewhere |
| apple_pages | every 45 min | 90 product pages (charted / watched games, weekly) |
| apple_discovery | every 30 min | ids found through similar / more-by-developer links |
| apple_dev_watch | 06:30 | portfolios of starred, watched and publisher-linked studios |
| apple_reviews | 08:15 | 150 games x US, GB |
| play_refresh | every 30 min | re-reads tracked Android games (12,000 pages a day budget) |
| play_discovery | every 60 min | 250 queued packages per run (6,000 a day budget) |
| play_seed_lists | 04:20 | games home in 10 countries + 17 game category pages (US) = 27 pages |
| play_dev_watch | 07:00 | studio pages of watched / starred / publisher-linked accounts |
| cross_store | 06:00 | iOS bundle id to Play package and back |
| steam_daily | 09:00 | weekly top sellers, featured lists, most played, details, SteamSpy (games only in every list) |
| steam_catalog | Sun 10:00 | only with `SCOUT_STEAM_API_KEY` |
| app_ads_txt | 11:00 | 500 developer domains a day, each re-checked after 14 days |
| publishers | 11:45 | evidence + links |
| snap_ads | every 60 min | Snapchat Ads Gallery, up to 250 studio names per run, see below |
| google_ads | every 6 h | Matches the weekly read of Google's ads with the studios, see below |
| ads_import | every 6 h | AdScope + Meta (token) |
| exodus_trackers | 12:30 | only with `SCOUT_EXODUS_TOKEN` |
| tag_refresh | 02:30 | re-applies rule tags |
| radar | 07:30, 19:30 | yesterday and today, optional AI digest |
| opportunities | 08:00 | Opportunity Engine |
| alerts | every 10 min | rule evaluation and delivery |
| xray_queue | every 2 min | queued X-Ray / DNA runs |
| xray_auto | every 6 h | queues X-Rays (APKPure, detect mode) for the 10 biggest Android games without a report in 60 days (failed: 14 days); skips when apkeep / the extractor are missing or disk is low |
| ai_tagging | 10:40 | 40 games the rules could not tag |
| maintenance | 02:00 | studio counts (also refreshed after each collection job), old snapshot thinning, VACUUM ANALYZE |
| backup | 01:30 | `pg_dump` custom format into `data/backups`, newest 5 kept |
| remote_publish | every 2 min | remote access only (`SCOUT_REMOTE_ENABLED=true`): republishes the Firebase launcher when the Cloudflare tunnel address changed ([REMOTE_ACCESS.md](REMOTE_ACCESS.md)) |

On start the worker runs every job whose last good run is older than its `stale_after_h` (catch-up), unless started
with `--no-catch-up`. Interval jobs keep their rhythm across restarts: the first run after a start is one interval after
the last run (or shortly after start-up when that time has passed), so a restart does not delay the hourly or
six-hourly jobs by a whole interval. The worker log lists these times (`interval jobs resume: ...`).

### How the Snapchat search works (`snap_ads`)

- The gallery can only be searched by the name of the company that pays, and it matches any part of the name. Names come
  from studio accounts, their legal names and the publishers' account names without legal forms (`snap.search_terms`:
  "Dream Games, Ltd." becomes "Dream Games"); too short or too general ones are left out. About 12,600 names.
- Order: publishers and marked studios, then by turns a studio with a new game in a top 20 (best rank first) and the
  biggest studios. A name is searched again after 3 days when it had ads of tracked games or the studio has such a new
  game, after 14 days otherwise, after a day when it advertised apps we did not know (`SNAP_AGAIN`); unknown apps go
  into the discovery queue.
- Ads are linked to games by App Store id and Play package, never by name. The same video often runs in many ads, so
  `ad_creatives` has one row per video and game: views are summed, `ads` counts them.
- A name is read to its last page (10 ads each, at most 800 pages, 20 for names of up to 5 letters), but in turns of 40
  pages per run (`SNAP_TURN`), because single companies have thousands of ads (Easybrain more than 2,500). The videos read
  so far are saved at once; the rest waits in `kv` (`snap_read:<name>`, for at most 12 hours) and the next run goes on
  there, with three such names (`SNAP_UNFINISHED`) before the new ones.
- A name is given up after 5 pages that show only other companies, and after 20 pages without an ad for a tracked app
  (brands, streaming services). The game page then says how many ads were read and that there are more.
- The gallery does not say whether an ad is being shown: `ACTIVE` only means not paused. So every complete read keeps the
  day's views (`raw.seen`), and more views than at the check before are the proof (`impressions_gain`, `gain_since`).
- `ad_searches` keeps when each name was searched and what came back, so a game without ads can say what was checked.
- An ad that names both store listings, or one company advertising both under the same title, also joins a game's iOS
  and Android pages when their ids do not match.

### How the ads on Google are read (`google_ads`)

- **Once a week** the workflow `google-ads` (`python -m scout google-ads FILE`, `google_ads.scan`) streams all of Google's
  files through a GitHub runner and counts per advertiser. On 2026-12-07: 164.9 million ads of 3.4 million advertisers,
  426 GB in 16 minutes, 4.7 GB of memory. It keeps one file of 80 MB with the 454,000 advertisers that have ads about
  games, encrypted in the release `db`. An advertiser's ads are spread over all files, so reading fewer does not help.
- **Only the topic "Hobbies, Games & Leisure" counts.** 98% of the ads of known game studios are filed there (sample of
  2026-12-07). It also holds toys, pets, photo books, lotteries and betting.
- **Views come 90 days late.** Google counts until 90 days before the day of the files, and an ad has no number and no
  places in its first 90 days. Numbers are ranges ("1,000 to 2,000"), the last one is "10 million or more": we show the
  sums of the lower and upper ends, and "views from <day> on" where there is no number yet. An ad that was shown in the
  last 7 days of the files counts as running.
- **Ads belong to a company, not to a game,** because the files do not name the advertised app. Every 6 hours the job
  `google_ads` compares the advertisers' names with those of our studios (store name, App Store seller, the name Google
  Play verified, the same studio's account on the other store):
  - The same name with the same legal form is the same company ("SayGames LTD", "SAYGAMES Limited").
  - A name alone proves less: "Ubisoft" is not "UBI Soft Pvt Ltd", and many people are called Muhammad Ali. Then most of
    the company's ads must be about games, and size, country and Google Play have to fit (`google_ads._is_studio`).
  - A company's accounts at Google count together when they share name, legal form and country.
- **Companies that are none of our studios** are listed when they advertise apps: at least 10 ads in the last 30 days, at
  least half of all their ads about games, half of these videos, and 10% of the views in Google Play. On 2026-12-07: 1,726
  companies of 2,335 studio accounts and 731 others.
- **Terms** ([adstransparency.google.com/terms](https://adstransparency.google.com/terms)): the data is for information
  and research. It may not be sold or monetized, so it has to come out before HitSeer AI ever costs money.

## Provenance

- Each change event stores its `source` (for example `itunes_lookup`, `play_details`) and time.
- App Store records carry the storefront they came from (`apps.extra.market`); titles and prices are compared only
  within one storefront.
- Companies with ads on Google keep the `day` of Google's files and their advertiser ids there.
- Ad creatives keep `source` (`snap_api`, `adscope`, `meta_api`) and the original id; X-Ray reports keep the input and the extractor
  log; εxodus reports link to the public report.
- Tags keep their source (`rule`, `store`, `ai`, `manual`), publisher links keep every evidence row with its weight.
