# Progress

## Status (2026-12-07)

Version 1.0 is built, tested and collecting. Phases 0-6 of [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) are done;
every feature's status is in [FEATURE_PARITY.md](FEATURE_PARITY.md).

| | |
| --- | --- |
| Online | LIVE since 2026-12-06 10:30 CET: <https://hitseer-ai.web.app>, read-only build published by the GitHub Actions workflow `cloud` once an hour (since 2026-12-06 evening; four times a day before); database as an encrypted dump in the release `db` (key: secret `DB_KEY`, copy in the owner's private companion repository); Firebase Spark, no billing. 19 updates from 2026-12-06 23:30 to 2026-12-07 18:15 UTC, 54 to 66 minutes apart, all green |
| Full app | Installed nowhere since 2026-12-07: the owner had the local folder and database deleted ([how to bring it back](CLOUD.md#running-the-full-app-on-a-mac-again)) |
| Tests | 314 offline passed (2026-12-07), 5 live passed (2026-12-05); online version: all 56 pages fine at 320, 390, 820 and 1280 px, live site included |
| Repo | github.com/moaazafzal/hitseer-ai, public since 2026-12-06 (free Actions minutes; no licence, all rights reserved) |

## Data after the first collection day (22:30)

| | Count |
| --- | --- |
| iOS games | 16,538 (enrichment runs 3,000 per 20 minutes) |
| Android games | 1,101 with full details; 7,207 apps wait in the discovery queue (250 Play packages an hour) |
| Steam games | 261 (weekly top 100 sellers added) |
| Studios | 10,345 (58 linked to a publisher with evidence, see the log) |
| Chart captures | 940 in the last 24 h (600 a day + US hourly) |
| App Store reviews | 12,416 |
| Ad creatives | 1,318 from AdScope (410 linked to tracked games); media links expired, every ad keeps its ad-library page |
| Change events | 27,470, of which 7,231 version updates (store-reported for the last 30 days, then detected) |
| X-Ray reports | 12 (Android builds via APKPure; 10 more every 6 h, biggest games first) |
| Upcoming games | 25 announced pre-orders / coming-soon pages, kept out of release counts |
| Database | first nightly backup taken; see Data health for the current size |

## Log

### 2026-12-07

- **Ads on Google** (owner, on the ads page of appsxray.com: "check deeply this website to how they get the data so we
  will use this too in out website").
  - How AppsXray does it: its numbers come from the data files of Google's Ads Transparency Center, which Google has to
    publish because of the EU Digital Services Act (every ad shown in the EEA and Turkey in the last 12 months, free, no
    login). Its pictures, videos and app names come from its own Chrome extension, which captures the ads that its users
    look at on Google's pages. No public download has these, so HitSeer links to each ad at Google instead.
  - New source `scout/sources/google_ads.py`: the workflow `google-ads` reads all 426 GB once a week on a GitHub runner
    (164.9 million ads in 16 minutes, nothing stored but one encrypted file of 80 MB), the job `google_ads` matches the
    companies with our studios every 6 hours ([how](DATA_SOURCES.md#how-the-ads-on-google-are-read-google_ads)).
    Migration 008, `/api/google-ads`, two MCP tools. Live since 21:57 UTC: 1,792 companies of 2,408 studio accounts and 721
    other companies that advertise apps, 196,254 running ads; the job takes 17 seconds.
  - New pages: Ad Library → "Google: companies" (who runs the most ads, who grows, who just started, per country) and one
    page per company. The Ads tab of a game and the studio page show the running ads of the company, how often and where
    they were shown, and a button to every kept ad at Google.
  - Found on the way: views come 90 days late and were first shown as "under 0 times" for new ads; now "views from <day>
    on". Matching by name alone made false pairs ("UBI Soft Pvt Ltd" as Ubisoft, people with common names); now legal
    form, country, size and topic have to fit too.
  - Google Play's pages also name the verified company behind a studio (Block Blast: ARETIS LIMITED). It is kept when it
    has a legal form, so never for a private person, and serves the Google match and the Snapchat search.
  - Layout: the number tiles of a game page were too narrow on tablets and for installs in the billions, and Compare
    squeezed its columns on phones (they scroll sideways now). The page check also looks at 820 px and for text that runs
    out of its card, and runs on GitHub too (`gh workflow run page-check.yml`): its fonts are wider than a Mac's.
- **486 studio websites were never asked for their app-ads.txt.** On the first day a few dead sites had paused the requests to
  all others, and these counted as read for two weeks (the SayGames page said "paused after repeated failures"). They are
  read again with the next updates.
- **The local copy is gone** (owner: "push eveything to git and remove the project locally so we will have good space").
  Everything was on GitHub already except the X-Ray raw files, logs and the Mac's database; these are now in an archive
  release of the owner's private companion repository, together with one fixed restore point of the cloud database. Tried
  before deleting: a fresh clone set up as the README says passes all tests and builds both web versions, the private key opens the
  cloud database, and lists, ideas, AI runs and X-Ray reports in it are the same as on the Mac.
- **Studio checks held up every update since 05:21 UTC.** Found because updates took 14.5 minutes instead of 9.
  `apple_dev_watch` (500 studios, 4 seconds each) never looked at its deadline: the run waited five minutes for it, cut it off,
  and it was due again an hour later, so `cross_store` behind it had not run since 2026-12-06 05:00 UTC. Now
  `apple_dev_watch`, `play_dev_watch` and `app_ads_txt` spread their daily list over as many updates as it takes, and
  `cross_store` and `exodus_trackers` stop on time; a test fails when a long collection job does not check its deadline.
  First update with it (18:15 UTC): 9.5 minutes, `cross_store` linked 183 games, `app_ads_txt` read 155 files (54 the
  time before, its whole day until now).
- **Play studio names with accents or `&`** were encoded twice, and Play answered 404 (The Pokémon Company, Circle Games
  Teknoloji A.Ş. and others). Fixed; a studio without a page no longer comes first again in every run.

### 2026-12-06

- **Live ads from Snapchat** (owner, on the Ads tab of Tidy Room!: "and also why there are no ads here?"). The tab said
  "Ads (0)" although nobody had looked: the only ads were AdScope captures of 21-24 August, and that game came out on
  18 November. Now:
  - New source: Snapchat's Ads Gallery, an official API open to everyone without a key (`scout/sources/snap.py`, hourly
    job `snap_ads`, cloud lane `snapchat`, migration 006). One row per video and game with views per country, growth
    between checks, number of ads, playable, the advertiser's own ad names
    ([how it works](DATA_SOURCES.md#how-the-snapchat-search-works-snap_ads)).
  - The Ads tab and the Ad Library are new: videos play in the cards, sorting by views, growth or date, filters for start
    date, country, playables. A game without ads says which company names were searched and when. Buttons run the
    same search in the Meta, TikTok, Google and Apple libraries, which programs may not read.
  - The first cloud run (21:51 UTC) was green but stored no ad: names are searched in order and Easybrain's, with more
    than 2,500 ads, filled the 7 minutes. A name now gets 40 pages per run, what was read is saved at once, and names
    that show only other companies or none of our games are given up early (migration 007). Studios with a new game in a
    top 20 are asked for again every 3 days even without ads.
  - Live after two runs (22:15 and 22:31 UTC): 1,181 videos and pictures of 38 games, most seen MONOPOLY GO!, Candy Crush
    Saga and Roblox; 95 names done, 14,700 wait. Tidy Room!: its studio has no Snapchat ad (checked 22:36 UTC); the Meta
    library, opened by hand with the new button, shows ads of a page "Tidy Room", one of them begun on 6 December. All 48
    live pages fine at 320, 390 and 1280 px.
  - The online Ad Library lists ads of tracked games only. 908 of the 1,318 AdScope captures matched no game (mostly
    novel and shopping apps, some with explicit texts of up to 50,000 characters; 4 MB of the old file).
  - Fixed on the way: iOS and Android listings whose ids differ only in capitals were never joined (Clash of Clans, Candy
    Crush Saga, 8 Ball Pool ...); `new_ad` alerts fired again at every refresh of an old ad; the buttons of the Reviews tab
    ran off small phones; tabs of a game page now have their own address (`?tab=ads`).
  - Looked at and not used: Apple's Ad Repository (robots.txt of its API host disallows everything), TikTok's
    Commercial Content API (needs an approved key), Google's dataset (needs a Google Cloud login).
- **Updates start each other.** Of the first eight scheduled starts (four times a day, then hourly, then three an hour) GitHub
  ran one, 3.5 hours late; the workflow was active and the status page showed no incident. Every update now starts a
  timer for the next one: the workflow `next` waits 50 minutes in the environment `hourly` (a wait timer, which needs no
  machine) and then starts `cloud`. The schedule stays as safety net, and the job `due` keeps updates at least 45 minutes
  apart ([CLOUD.md](CLOUD.md#schedule-budget-and-what-runs)). The first update started by a timer came at 23:30 UTC, 59
  minutes after the one before, was green and started the next timer; no scheduled start had come by then.
- **Icon and share picture** (owner: "make a really great icon or images if needed from chat gpt"). Twelve ChatGPT
  concepts in two rounds; chosen: an eye with four rising chart bars as lashes and a spark as pupil, because it says
  "seer" and "charts" at once and still reads at 16 px (runner-up: a crystal ball). Redrawn as vector geometry in
  `scripts/make_icons.py` (ChatGPT's picture is a bitmap with slightly uneven bars; the flatter bar tops are ours, round
  ones looked like fingers), with a bolder flat drawing for small sizes. The share picture is a bar chart of game
  tiles with one amber hit on top. Now in the browser tab, the sidebar, the phone header (new, links to Overview), the
  sign-in page, phone home screens (`site.webmanifest`, can be installed as an app), link previews and the README;
  `theme-color` follows light and dark mode. Firebase answers a missing file with `index.html` and status 200, so
  `scripts/online_check.py` now also checks every icon file. Published at 20:02 UTC (run 47694977373): all nine files
  answer with the right type and match the repository, Chrome accepts the manifest, all 37 live pages fine.
- **Private companion repository for secrets** (owner: "make a new repo and make it private and you can save there the
  keys or other things which is secret"). It holds the database key, the admin password and session key of the full
  app and the Mac's `.env`, with restore and replacement steps. Created empty and confirmed private before the first
  push; a fresh clone matches the files on the Mac and its key opens the dump the workflow saved at 19:15 UTC.
- **Public repository, hourly runs** (owner: "option 1, make it public and hourly", after asking for a free way
  without the 2,000-minute limit). Before the switch: history and files checked for keys, tokens and personal
  details (none; the commit e-mail is already public on the owner's other repositories); the release `db` was the
  only private data, so `deploy/cloud/db.sh` now encrypts every dump (AES-256-CBC, PBKDF2 200,000 iterations, key
  from `SCOUT_DB_KEY` = secret `DB_KEY`, given only to the restore and save steps) and gained `fetch`. The two
  existing dumps were encrypted, uploaded as `aquascout.dump.enc` / `aquascout-prev.dump.enc`, checked byte for byte
  after decrypting, and the unencrypted ones deleted from the release. Hourly runs would have captured the daily
  charts up to 24 times a day, so list-walking jobs now keep a cycle (`ROTATING`, kv `cycle:<job>`): a cycle spans
  as many runs as it needs, no item twice, and the next one starts when the job's period has passed; other jobs are
  due from `period - RUN_EVERY_H / 2` (`SCOUT_CLOUD_EVERY_H=1`). The workflow makes an empty commit after 45 days
  without a push, because GitHub pauses schedules of public repositories after 60 quiet days. Test run 47689494887
  (manual, still private, 9 minutes): restored the encrypted dump (62 MB) in 24 s, the three rotating jobs started
  their cycles and stopped at their deadline, 31,182 apps saved (64 MB dump, 66.8 MB encrypted), release rotated to
  the two `.enc` files; live site fine at 320, 390 and 1280 px. Repository made public at about 19:20 UTC; an
  anonymous download of the dump gets only the encrypted file (`Salted__` header) and the old plain asset answers 404.
- **Switch-over done** (owner approved creating the deploy key and keeping 5 Hosting releases). Local worker
  stopped 09:13 UTC with no job running, database dumped (58 MB, 27,216 games; test restore clean) and uploaded to
  the release `db`; service account `github-deploy` (role Firebase Hosting Admin only), its JSON key stored as the
  secret `FIREBASE_SERVICE_ACCOUNT` and the downloaded file deleted; Hosting keeps 5 releases; `.env`
  `SCOUT_REMOTE_ENABLED=false`. **First run failed:** `db.ensure_database` connected to `dbname=postgres` (the local
  socket; the runner's Postgres is TCP), and the Publish step still ran after the failed build, so the app without
  its data files went live for about 4 minutes; rolled back in the Firebase console (once to the wrong release, because
  the list had shifted, then to the launcher). Fixed: the database URL decides the server, Publish needs a complete
  build, jobs left `running` are marked failed at the next run. **Second run** (9 minutes): 556 new games (27,772),
  `apple_new_apps` 3,622 new App Store games found, 132 charts, 90 product pages, 136 reviews, four jobs stopped at
  their deadline as planned; live site checked in headless Chrome (37 pages, two widths, no errors); then the tunnel
  and the local server were stopped. Seen in that run: the App Store lookup lane idled for 7 minutes because
  `apple_enrich` ran first with an empty queue; queue jobs now run again while their lane has time. Third run
  (with that change, 9 minutes): `apple_enrich` and `apple_discovery` ran 8 times each, `apple_pages` filled its
  lane, 1,213 more games (28,985); live site fine at 320, 390 and 1280 px.
- **Phone layout:** `scripts/online_check.py` now also checks 320 px and fails when a page is wider than the screen.
  It found 17 pages too wide at 320 px (grids whose cards grew to their table's width, tables without a scroll box,
  search boxes with a fixed width, long Android permission names on X-Ray reports); fixed in the shared components
  (cards may shrink, every table scrolls inside its card, permission badges wrap) for both the full app and the
  online version. Data Health hides the schedule and last-success columns on phones.
- **Online version without the Mac** (owner: "I don't need anything locally. the website should work without my
  local data", "you can use github it is better"; chose a private repository and about four updates a day; asked
  about Streamlit: not used, its free apps sleep after 12 idle hours and would still need a database and a collector
  somewhere). Built:
  - `.github/workflows/cloud.yml`: Postgres 17 in Docker, restore the dump from the private release `db`
    (`deploy/cloud/db.sh`, falls back to the previous dump), `python -m scout cloud-run --budget 7 --analyze 2`,
    save the dump (upload first, rename after; refuses fewer than 1,000 apps), build and publish to Firebase.
  - `scout/cloud.py`: six collection lanes in parallel threads, due rules derived from the Mac schedules, deadlines
    per job; `scout/jobs.py` loops stop between requests at the deadline and list-walking jobs keep a rotating cursor
    in `kv` (App Store charts, new apps, reviews), so runs continue where the last one stopped.
  - `scout/static_export.py` (`python -m scout export-static`): columnar app and studio indexes, game bundles (365-day
    history, daily rank history of the top 3 charts over 30 days, timeline, 100 reviews), studio bundles, chart runs
    for top charts and movers, feeds, install gains, showcase, ads, X-Ray, and saved answers of 15 API routes.
    Private tables are never read; local paths are scrubbed. First export: 1,442 files, 174 MB, 18-30 s.
  - `web/src/static.ts`: the API answered in the browser (filters, sorts, movers, compare, similar games ported from
    `queries.py`); a static build (`npm run build:static`) hides AI, X-Ray scans, workspace, edits, exports and the
    date picker, and its header says "read-only · updated … ago".
  - Checks: 16 new tests (166). 38 API answers compared with the static layer: 25 identical, the others differ in tie
    order (equal ranks, ratings, titles) or because online search does not read descriptions ("royal" 122 vs 218),
    and the events count (the API also counts store-reported updates older than 30 days). `scripts/online_check.py`
    (new): every page at 390 and 1280 px, no errors. Found and fixed on the way: Data health crashed in the static
    build (no backups list), the showcase query used `cardinality` on a `jsonb` column.

- **Open access** (owner: "disable the login panel it should open directly"): `SCOUT_OPEN_ACCESS=true` gives every
  visitor a session for the admin account without a sign-in page. Guardrails because the link is public: through the
  tunnel at most member rights (no jobs, no team), no API keys, AI runs (30/h) and X-Ray requests (6/h) capped for
  all tunnel visitors together, folder paths hidden; CSRF still on every write; no open session for a non-loopback
  Host without Cloudflare headers (DNS rebinding). Switching it off ends open sessions at once. UI: no Log out button,
  header says "open access · role"; writes fetch a new CSRF token once when the session was renewed. Also: the alert
  count no longer wraps under the bell and the search hint is shorter on phones (fits at 320/390/1280 px). 6 new
  tests. One full test run had 1 failure and 13 errors while the database was busy (73 s instead of 20 s); the next
  three runs passed, cause not found.
- **Remote access live.** Owner: "do it by yourself so it should work on hitseer-ai.web.app". With that explicit
  instruction `scripts/remote.sh start` ran (the two earlier tries were refused by Claude Code's permission check),
  started the tunnel and published its address. Checked in headless Chrome: launcher forwards a deep link with its
  path, sign-in works through the tunnel (Secure + HttpOnly cookie), Overview loads; curl: HSTS, launcher-only CORS,
  API docs 404, API 401 without a session.
- Owner: launcher shows "Not set up yet", "please fix this". Cause: no tunnel runs, so no address was ever
  published. The agent tried `scripts/remote.sh start` again and Claude Code's auto-mode permission check refused it
  a second time (opening the Mac to the internet must come from the owner); no workaround. Made it one command for
  the owner: `start` now also publishes the address (`remote.publish_now`, retries up to 2 minutes while a new
  address does not answer yet), skips starting a second cloudflared when one already answers, and `stop` waits for
  cloudflared to exit so `restart` never republishes the old address. 1 new test.
- **Renamed to HitSeer AI** (owner: "Hitvane is not good", wanted a "<Name> AI" name nobody uses). About 40
  candidates checked (web, stores, GitHub, US trademarks via Trademarkia, whois); Hitseer had no product, no exact
  mark and free .ai / .com domains. Details and rejected names in [AGENTS.md](AGENTS.md#name). Display name, API
  title, User-Agent (`HitSeerAI/1.0`), LaunchAgent labels (`com.hitseer.*`), package names and the repo
  (`moaazafzal/hitseer-ai`) changed; internal code names stay.
- **Remote access** (owner: "live this application on Firebase"): the app keeps running on the Mac; a free Firebase
  Hosting page at a fixed address (project `hitseer-ai`, Spark plan, no billing account) forwards to a Cloudflare
  quick tunnel, and the new `remote_publish` job republishes the tunnel address when it changes. Hardening for
  remote visitors: security headers, Secure cookies and HSTS over https, sign-in limits per visitor and overall,
  API docs and X-Ray of Mac files / adb local-only, gzip. 10 new tests. Setup, security and limits:
  [REMOTE_ACCESS.md](REMOTE_ACCESS.md).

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
- **Renamed to Hitvane** (owner asked for "AppsScout" or another free name). "AppScout" is a live app
  market-research product (appscout.app), so "AppsScout" would be one letter from a competitor; "Hitvane" had no
  product, US trademark hit or domain registration (hitvane.com/.ai/.io free on 2026-12-05). Desk check only, see
  [AGENTS.md](AGENTS.md#name). UI, docs, User-Agent, API title, LaunchAgent labels and the repo name changed;
  internal code names (`scout`, `SCOUT_`, database `aquascout`) stay.
- Owner: "nothing in Updates, Ad Library expired, X-Ray empty". Fixed:
  - **Updates:** a game first seen with a version released in the last 30 days now gets a store-reported update
    (version, notes, date from the store); migration 003 backfilled them: 7,231 updates instead of 0.
  - **Ad Library:** the AdScope captures end on 2026-08-24 and ad networks sign media links for a few days, so the
    previews cannot load. Cards now show the ad text, "media link expired <date>" and a link to the ad's page in the
    public Meta / TikTok / Google ad library (filled for all 1,318). A Meta token kept in `ad_snapshot_url` could
    have leaked through `landing_url` / `raw`: removed (migration 004) and never stored again.
  - **X-Ray:** new `xray_auto` job (every 6 h) downloads and X-Rays the 10 biggest Android games without a recent
    report (APKPure, detect mode, disk guard). First run: 10 games (Royal Match, Candy Crush, Free Fire, Roblox,
    Ludo King, 8 Ball Pool, Talking Tom, Hill Climb Racing, Temple Run 2, Block Blast), 11-36 SDKs each.
- Checked every page again and fixed: worker and server crashed at start when both applied a migration at once
  (advisory lock now); a studio whose website is on a publisher's domain never linked (score 0.7 computed as
  0.6999…; Dream Games, Easybrain, Tripledot, Peak, Century Games; 58 links now, all with evidence); app-ads.txt
  evidence was rewritten on every run (unsorted sample; migration 005 clears the duplicates) and repeated evidence
  of one kind stacked up the score (now strongest row per kind); Movers showed nothing before a day of history (now
  compares with the oldest capture and says so, plus a 6-hour view); pre-orders with 2027 dates counted as new
  releases and topped App Search (now an "Upcoming" view, labelled, sorted last); Pulse plotted the unfinished week
  as a drop (labelled "so far"); Steam top sellers listed the Steam Deck and other hardware (games only now, plus
  Steam's weekly top 100); the radar digest note pointed to a run that had already happened (a day's digest is
  written the next evening; link to the latest); iOS pages ignored the Android X-Ray of the same game.

## Open

1. **The catalogue grows by 1,000 to 2,000 games an hour** (28,985 on 2026-12-06, 57,009 on 2026-12-07 18:24 UTC), through links
   to similar games and studio portfolios. Two of three new App Store games have fewer than 100 ratings, and most are years
   old. The index that search pages load grows with it (3.2 to 6.4 MB compressed in a day), and so do the dump and the
   export; at this pace search pages get slow within one or two weeks and few visits use up Firebase's 360 MB a day.
   The owner wants to keep every game (2026-12-07, asked whether to leave out old games that never charted and have few
   ratings: no). So when search pages get slow, change how the index is loaded (for example charted and popular games first, the
   rest only when a search needs it) instead of dropping games.
2. After a few days of hourly runs: check whether the daily cycles complete (`kv` `cycle:<job>`); tune `--budget`
   ([CLOUD.md](CLOUD.md#limits-and-cost-0)).
3. Owner: free tokens for Meta Ad Library, εxodus, Steam (see README); in the cloud they go into repository secrets
   and the workflow's `env`. The Meta job (`ads_import`) is not in the cloud yet: move its Meta part into a lane when the
   token exists. TikTok's ads need the owner too: an application for its Commercial Content API.
4. Review Movers / Opportunities once 7-14 days of history exist (Movers already works on hours of history).
5. Test data left in the live database from API checks: list "Test watch" with Royal Match iOS, alert rule "Watch
   updates", saved search "sort games", manual tag `match3` on Royal Match iOS, API key "test", AI ideas 1-3. Delete
   them in the UI when no longer useful.
6. Before any public launch under the HitSeer AI name: EUIPO / WIPO / USPTO search by a professional (the rename check
   was a desk check).
