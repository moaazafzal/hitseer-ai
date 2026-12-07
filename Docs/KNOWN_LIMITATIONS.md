# Known limitations

What HitSeer AI cannot do, or does only partly, and why. The UI states these limits where they apply instead of
showing invented data.

## Data that does not exist for free

| Limitation | Why | What we show instead |
| --- | --- | --- |
| No App Store downloads or revenue | Apple publishes neither | Ranks, rating counts and their growth, IAP price lists |
| No modelled download or revenue estimates | They would be invented numbers | Exact Google Play install counters, SteamSpy ranges (labelled estimates) |
| No Google Play top charts | Play's chart data is only available through endpoints robots.txt disallows | Android movers ranked by exact daily install gains (from the second day of collection) |
| No Google Play review texts | The review endpoints are robots-disallowed and the details page no longer embeds reviews (0 found across the first 252 Android games) | Rating, rating count and the 1-5 star histogram |
| No Google Play search | robots.txt disallows `/store/search` | Discovery through category pages, the games home, related links, studio pages and iOS bundle ids; App Store live search in Track |
| Playable ads | Only Snapchat publishes them, with the ad they belong to | Playables of Snapchat ads (Ad Library → with a playable) |
| Ads inside other games (AppLovin, Mintegral, Unity, ironSource, Moloco) | These networks publish no library | — |
| Pictures, videos and texts of ads on Google, and which game an ad is for | Google's files for programs leave them out; its website shows them to people | Numbers per company, and a link to each ad's page at Google |
| Ads on Meta, TikTok and the App Store | Programs need a token or an approved key, or are not allowed ([DATA_SOURCES.md](DATA_SOURCES.md#deliberately-not-used)) | Buttons on every game's Ads tab that open the search in these libraries; Meta ads with a token |
| iOS X-Ray | App Store binaries are FairPlay-encrypted | Android X-Ray of the same game when it exists |
| App Store preview videos for every game | The Lookup API does not return them; they come from product pages, which are fetched only for watched and top-50 charting games (90 pages per 45 minutes) | Preview videos for those games; Google Play (YouTube) and Steam promo videos |
| Studio country for App Store-only studios | Apple publishes no seller address | Country from the Play address when the studio is on both stores, or set by hand |

## Coverage and history

- **History starts on 2026-12-05.** Rank, install and rating history, versions, transfers and update feeds only
  exist from the first collection day. Movers, install gains and the history-based Opportunity Engine lists need
  7-14 days to be meaningful; the Overview and Pulse show a notice until then.
- **Launch counts before collection are undercounted.** Release dates of games we discovered later are real, but
  only games we have found so far are counted, so days before 2026-12-05 look quieter than they were. Charts say so.
- **New game feeds are capped.** Apple's new-app feeds list about 100 newest apps per storefront and feed; on a
  busy day some launches in a storefront fall outside that window and are found later through charts, similar-app
  links or studio portfolios.
- **Google Play discovery is crawl-based.** There is no new-releases feed; games are found through the lists above,
  so brand-new Android games without links can be found late.
- **Growth is paced.** App Store Lookups: 15 calls a minute (150 apps each); Play: one page every 2 seconds. The
  database grows by thousands of games a day, not millions.
- **Non-game apps are not collected** (on purpose: the goal is game research). Any app can still be tracked by URL.
- **Ownership transfers** are detected only for apps we already track, from the moment we track them.

## Data quality notes

- **Day-one cleanup (2026-12-05).** The first enrichment looked apps up in whichever storefront last listed them, so
  localised titles and local-currency prices looked like 303 renames and 372 price changes. These events were
  deleted, lookups now remember their storefront, and changes are only compared within one storefront (regression
  tests in `tests/test_db.py`). Apps that were first seen outside the US switch once to the US storefront when they
  are sold there.
- **Hidden-publisher links are evidence-based.** A studio is linked only when the combined evidence reaches 0.7
  (noisy-OR over evidence kinds, the strongest row of each kind), so many real publisher relationships stay unlinked
  until more evidence (X-Ray SDKs, app-ads.txt, transfers) arrives. Weak evidence is kept and shown as a score. A
  website on the publisher's own domain alone is enough (0.7); until 2026-12-05 rounding kept those at 0.6999.
- **Rule tags are keyword-based.** They read titles, subtitles, store tags and specific description phrases; AI
  tagging fills in 40 games a day; manual edits win. Keywords can still misfire on story text (Subway Surfers'
  short description mentions "his dog", so it carries the Animals theme); remove such tags by hand on the app page.
  Broad words are kept out of description rules: "conquer jelly" made Candy Crush a 4X strategy game until the rule
  was limited to war / 4X phrases (531 wrong strategy tags removed on 2026-12-05).
- **Live ads are Snapchat's, and only those shown in the EU or Turkey in the last 12 months.** Views cover these
  countries only. A game without ads there may advertise elsewhere: its Ads tab says what was checked and when, and
  links to the other libraries.
- **Snapchat is searched by company name.** Ads paid by a company whose name is neither the studio's nor its
  publisher's are missed, and so are studios whose names are too short or too general. With about 12,600 names the first
  pass takes a few days of hourly runs; studios with new chart hits come first. Companies with thousands of ads need
  several runs; until then their games show the ads read so far.
- **Ads on Google belong to a company, not to a game,** and only those shown in the EEA or Turkey in the last 12 months
  are known. The files are read once a week. Companies are matched with studios by name
  ([rules](DATA_SOURCES.md#how-the-ads-on-google-are-read-google_ads)): a studio that advertises under another company name is
  missed until Google Play tells its legal name (read with each refresh of its games, since 2026-12-07), and two
  companies with one name can be mixed up. The page names the company, so a person can check.
- **Views of ads on Google are 90 days old.** Google publishes them that late, as ranges. Running and new ads are current.
- **Google's topic "Hobbies, Games & Leisure" is wider than games.** The numbers of a company that also sells toys or
  books include those ads; ads about other topics are left out.
- **Growth of an ad needs two checks,** normally three days apart. Until then a card shows the views so far.
- **Older ad media links have expired.** Meta, TikTok and Google sign their creative URLs for a few days. The AdScope
  captures end on 2026-08-24, so none of their previews load any more: cards show the ad text and a link to the ad on the
  network's public ad library. The online version lists only those of tracked games (410 of 1,318; most others are
  novel and shopping apps). Snapchat's links carried no expiry on 2026-12-06. HitSeer AI does not store media files.
- **Upcoming games.** App Store pre-orders and Steam "coming soon" pages carry an announced date. They are listed
  under New Releases → Upcoming and never counted as releases; the date can still move.
- **Movers with little history.** Until a chart has a capture old enough for the chosen window, Movers compares
  with the oldest capture and says so. US game charts are captured hourly, other markets and genres once a day.
- **SteamSpy owner counts are estimates** and are labelled as such.

## Online version

Details in [CLOUD.md](CLOUD.md).

- **Read-only.** AI, new X-Ray scans, watchlists, saved searches, alerts, tag edits, Track, exports, the REST API and
  MCP need the full app on a Mac. Their pages are hidden online.
- **No sign-in.** Firebase Hosting serves static files, so anyone with the link can read the site (`noindex`, linked
  from nowhere). Only market data is exported; private tables never are.
- **About one update an hour**, each a 7-minute collection window (about 2.8 hours of collection a day, less than
  the Mac's worker ran); daily charts, new-app feeds, reviews and studio pages spread their cycle over several runs. Each update
  starts a timer for the next one. If GitHub loses a timer, the next scheduled start gets the updates going again;
  GitHub drops most of these, so a gap of a few hours is possible then.
- **GitHub's rules for a public repository.** Actions minutes are free, but only for work on this project (build,
  test, publish), so the workflow must stay a short hourly run, never a nonstop service. GitHub pauses the schedule
  after 60 days without activity; the workflow commits an empty change after 45 quiet days. Everything in the
  repository is readable by anyone, which is why the database dumps are encrypted.
- **Free quotas.** Firebase Spark serves 360 MB a day; a busy day can use it up: the app index for search pages
  is 6.4 MB compressed per visit (55,051 games on 2026-12-07) and grows with every game found, about 1,000 an hour.
- **Shared runner addresses** may be throttled by Apple or Google sooner than a home connection; errors show on
  Data health.
- **Answers differ slightly from the full app:** text search does not read descriptions; feeds cover 30 days; rank
  history is the daily best rank of a game's top 3 charts over 30 days; reviews are the newest 100; Showcase covers
  the 1,500 best-ranked games; ties may sort differently.
- **No X-Ray scans and no AdScope imports in the cloud.** Reports and ads collected on the Mac stay; new ones need
  the full app. Snapchat ads are collected in the cloud.
- **The Ad Library lists a selection online:** per game the 12 most seen and the 12 fastest growing ads and every one
  of the last 60 days; the game's Ads tab has its 60 most seen ones.

## Operations

- **The full app runs on one Mac.** No uptime guarantee; when the Mac sleeps, collection pauses and overdue jobs
  catch up at the next start. LaunchAgents (`scripts/install-launchd.sh install`) restart crashed processes and start
  them at login. Since 2026-12-06 the online version collects instead; since 2026-12-07 no Mac has a copy.
- **Local trust authentication in Postgres.** Anyone with a shell on the Mac can open the database. The read-only
  role keeps the AI from writing; it is not a defence against local users.
- **Bound to 127.0.0.1.** Remote access goes only through the Cloudflare tunnel and the Firebase launcher
  ([REMOTE_ACCESS.md](REMOTE_ACCESS.md)); do not bind the server to another address. SSO / SAML is not built.
- **Remote access (switched off since the online version) depended on the Mac and a quick tunnel.** With open access on the
  app is open to anyone with the address (member rights, AI and X-Ray capped per hour); with it off, the sign-in
  page is public to anyone with the address (sign-ins are rate-limited). Quick tunnels have no uptime guarantee and Cloudflare means them for testing; their
  address changes on every restart and the launcher catches up within about 2 minutes. Uploads through the tunnel
  are capped at 100 MB. API docs and X-Ray of Mac files or adb are local-only.
- **AI depends on the Claude Code login.** If the CLI is logged out or rate-limited, AI runs are stored as failed or
  unavailable with the reason; nothing else is affected. Ollama is supported but has not been tested here.
- **Tokens not tested live yet:** Meta Ad Library, εxodus and the Steam catalog key are implemented and tested
  against saved responses; they get their first live run once a token is added.
- **Web bundle size.** Pages load on first visit: a 409 kB core (129 kB gzipped), ECharts (537 kB) only with charts,
  hls.js (578 kB) only when a preview video is played. Responses over 1 kB are gzip-compressed.
