# Cloud version (GitHub Actions + Firebase Hosting)

Since 2026-12-06 HitSeer AI runs without the Mac. About four times a day a GitHub Actions workflow in this private
repository restores the database, collects for a fixed time, saves the database again and publishes a read-only copy
of the web app to <https://hitseer-ai.web.app>. The full app (AI, X-Ray, watchlists, alerts, edits, REST API, MCP)
is the same code and can still run on a Mac ([below](#running-the-full-app-on-a-mac-again)).

```
GitHub Actions, workflow .github/workflows/cloud.yml, 00:17 06:17 12:17 18:17 UTC (+ manual runs)
  1. Postgres 17 in Docker  <-  release "db": aquascout.dump (pg_dump of the whole database)
  2. python -m scout cloud-run --budget 7 --analyze 2    collect in 6 parallel lanes, then analyse
  3. pg_dump  ->  release "db" (newest dump + the one before)
  4. npm run build:static + python -m scout export-static    -> deploy/cloud/site (web app + /data/*.json)
  5. FirebaseExtended/action-hosting-deploy  ->  Firebase Hosting, project hitseer-ai (Spark plan, static files)

browser  ->  https://hitseer-ai.web.app  ->  React app built in "static" mode reads /data/*.json
             (no server, no database, nothing runs between two workflow runs)
```

## What works online

| Online | Only in the full app (why) |
| --- | --- |
| Overview, Daily Radar, New Releases and Upcoming, Updates, Top Charts (App Store, 40 countries; Steam), Movers (ranks and Google Play installs, 6 h / 1 / 3 / 7 days), Showcase | AI Playground, Idea generation, GDD, art-style briefs, AI tags (need Claude Code or Ollama on a Mac) |
| App Search with every filter and sort, global search box, Compare | New X-Ray scans (need the Aqua extractor and APK downloads) |
| Game pages: metrics, screenshots and preview videos, rating histogram, install and rating history, rank history, timeline and versions, reviews, similar games, ads, X-Ray results | Watchlists, saved searches, alerts, tag edits, Track by URL, refresh buttons (writes need a server) |
| Studios, publishers with their evidence, ownership transfers, Market Pulse, Opportunities, Tags, Steam explorer | CSV / Excel export, chart time travel (the date picker on Top Charts) |
| Ad library, X-Ray reports collected so far, saved Idea Lab ideas (read-only), Data health | Users, settings, API keys, REST API, MCP server |

Pages and buttons of the right-hand column are hidden online; their routes say "available in the full app". The header
shows "read-only · updated <time> ago" (time of the last collection).

### Differences from the full app

The browser does the work the server does in the full app, from exported JSON, so some answers differ slightly:

- **Text search** matches title, studio, publisher, genre, bundle id, store id and tags. The full app also searches
  descriptions (Postgres full text), so some words find fewer games online ("royal": 122 instead of 218 on
  2026-12-06) and a few find more ("puzzle": 3,555 instead of 2,755, because tags count).
- **Feeds** (New, Updates, transfers) cover the last 30 days; a game page shows its last 150 events and every version.
- **Rank history** on a game page: the best rank per day of its three main charts over 30 days (the full app plots
  every capture of every chart). Install and rating history: 365 days. Reviews: the newest 100 plus the histogram.
- **Showcase:** the 1,500 best-ranked games with screenshots.
- **Ties** (equal rank, rating or title) may sort in another order.
- **Freshness:** data is as old as the last run, normally under 6 hours plus GitHub's start delay.

## Schedule, budget and what runs

- **When:** cron `17 0,6,12,18 * * *` (UTC; 01:17, 07:17, 13:17, 19:17 in Belgium in winter). GitHub starts
  scheduled runs late under load (minutes, sometimes more) and can skip one; the next run catches up.
- **How long:** collection 7 minutes in six lanes at once, then up to 2 minutes of analysis; with restore, save,
  build and deploy the first full run took 9 minutes (2026-12-06; restore 20 s, save 10 s, build and export 25 s,
  deploy 40 s). `timeout-minutes: 35`. Runs never overlap (`concurrency: cloud`).
- **Lanes** (`scout/cloud.py`), one thread each, so the polite pacing of different sources overlaps instead of adding
  up: `apple_rss` (charts, new apps, reviews), `apple_api` (Lookup enrichment, discovery, studio watch, cross-store
  links), `apple_web` (product pages), `play`, `steam`, `web` (app-ads.txt, εxodus). Inside a lane the due jobs share
  the lane's remaining time. When they finish early, the lane's queue jobs (`REPEAT`: `apple_enrich`,
  `apple_discovery`, `apple_pages`, `play_refresh`, `play_discovery`) run again, at most once a minute, until the
  lane's time is up: in the first run `apple_new_apps` found 3,622 new games while `apple_enrich` had already found
  its queue empty, so they would have waited six hours for their details. A queue job that fails is not repeated in
  the same run.
- **Which jobs are due:** queue and rotating jobs (`EVERY_RUN`: App Store charts, new apps, reviews, enrichment,
  discovery, pages; Play refresh and discovery) get time in every run. Every other job runs when its schedule on
  the Mac has nearly come round again: after `max(period - 3 h, 0.75 × period)`, so a daily job runs at the first
  run 21 hours after its last one and a weekly job after 165 hours.
- **Cut-off jobs:** a run starts by marking jobs still `running` in `job_runs` as failed (a run that hit its
  timeout, or the Mac's worker stopped before the dump), as the worker does at its start.
- **Deadlines:** each job gets a deadline (`jobs.set_deadline`); its loops stop between two requests when time is up
  and record `stopped_at_deadline`. Jobs that walk a list (App Store charts by country and genre, new-app feeds,
  reviews) keep a cursor in table `kv` (`cursor:<job>`), so the next run continues where this one stopped. One run
  does less than the Mac did in six hours; the cycle is covered over several runs.
- **Not run in the cloud:**

| Job | Why |
| --- | --- |
| `xray_queue`, `xray_auto` | Need the Aqua extractor and large APK downloads; existing reports stay online |
| `ads_import` | Reads the AdScope database on the Mac; imported ads stay online |
| `alerts` | Alerts belong to watchlists, which are not online |
| `ai_tagging` | Needs Claude Code; rule tags and store tags still run |
| `remote_publish` | Was the tunnel launcher; this workflow replaces it |
| `backup` | The workflow saves the database itself and keeps the dump before |

- **Settings in the workflow:** `SCOUT_APPLE_ENRICH_PER_RUN=6000` (Lookups per enrichment run, 150 apps each, still
  paced at 15 calls a minute), `SCOUT_DB_POOL_MAX=30` (six lanes hold a lock connection and a query connection
  each), AI off, remote access and open access off.

## Limits and cost (€0)

- **GitHub Actions minutes:** a free account gets 2,000 minutes a month for private repositories, shared by all of
  them. GitHub rounds each run up to whole minutes: four runs of about 10 minutes are about 1,250 minutes a month. Check Settings → Billing and licensing →
  Usage; if other private repositories use Actions, lower `--budget` or drop to three runs a day (cron
  `17 0,8,16 * * *`). With no payment method GitHub stops the runs when the minutes are used up (it cannot bill);
  the website then keeps the last data until the next month.
- **Release storage:** release assets have no storage quota (each file must stay under 2 GiB). The first dump (2026-12-06,
  27,216 apps) was 58 MB; it grows with the data; long before 2 GiB, prune snapshots or split the dump.
- **Firebase Hosting Spark:** 10 GB stored, 360 MB a day served. The site is about 175 MB of JSON (1,440 files,
  about 45 MB compressed); a deploy uploads only changed files. A visitor downloads only what a page needs: the app
  index (`apps.json`, 3.2 MB compressed) once per visit for search pages, a game bundle (about 0.5 MB compressed)
  per game page. Files are served with `no-cache`, so a repeat visit revalidates and gets a 304 when nothing
  changed. When a day's transfer is used up, Firebase stops serving until the next day. Keep few old releases:
  Firebase console → Hosting → release storage settings (set to 5).
- **Shared runner addresses:** GitHub's runners share IP addresses with many other users. Apple and Google may
  throttle them sooner than a home connection; the pacing is unchanged and errors show on Data health. A source
  that is blocked collects less, nothing is invented.
- **Visibility:** the website has no sign-in (Firebase Hosting serves static files; a login needs a server or the
  paid Blaze plan). Anyone with the link can read it; it is marked `noindex` and linked from nowhere. Only market
  data is exported ([below](#privacy-of-the-export)).

## Privacy of the export

`scout/static_export.py` never reads users, password hashes, API keys, lists, saved searches, alert rules or AI runs
(prompts and answers). It drops X-Ray folders, logs and input paths, studio phone numbers, who linked a publisher by
hand, disk and backup details, and replaces local paths in any text (job errors, notes) with "(local path)".
`tests/test_static_export.py` seeds all of these and fails if any reaches the files.

The release `db` holds the **whole** database, including password hashes and AI prompts. Keep the repository
private; never attach the dump anywhere else.

## Setup (done 2026-12-06; how to redo it)

1. **Firebase key:** a service account in project `hitseer-ai` with the role *Firebase Hosting Admin* (Google Cloud
   console → IAM & Admin → Service accounts), a JSON key, stored as repository secret `FIREBASE_SERVICE_ACCOUNT`:
   `gh secret set FIREBASE_SERVICE_ACCOUNT < key.json`, then delete `key.json`. To rotate: add a new key, set the
   secret again, delete the old key in the console.
2. **Database:** dump a database with a Postgres 17 client and upload it:
   `pg_dump -Fc -Z 6 -f /tmp/aquascout.dump aquascout && deploy/cloud/db.sh seed /tmp/aquascout.dump`.
   `save` refuses to replace the dump with a database of fewer than 1,000 apps (`MIN_APPS`).
3. **First run:** `gh workflow run cloud`, then `gh run watch`.

## Operating it

```bash
gh run list --workflow cloud                    # recent runs
gh run view <id> --log                          # one run's log (the cloud-run summary lists every job)
gh workflow run cloud                           # run now (budget input: -f budget=5)
gh workflow run cloud -f publish_only=true      # republish the saved data without collecting
gh workflow disable cloud                       # pause (enable to resume)
```

- **Data health** on the website lists every job with its last cloud run, errors and `stopped_at_deadline`.
- **Database rollback:** the release keeps `aquascout-prev.dump`. Delete `aquascout.dump` in the release and the
  next run restores the previous one. `restore` also falls back by itself when a dump does not load.
- **Website rollback:** Firebase console → Hosting → release history → Rollback.
- **Change schedule or budget:** edit the cron line or `--budget` in `.github/workflows/cloud.yml`; keep
  (minutes per run × runs per month) under the free minutes.

## Running the full app on a Mac again

1. `gh workflow disable cloud`, so two collectors do not write two diverging databases.
2. `gh release download db --pattern aquascout.dump --dir /tmp`, then
   `dropdb aquascout; createdb aquascout; pg_restore --no-owner --no-acl -d aquascout /tmp/aquascout.dump` and
   `.venv/bin/python -m scout init`.
3. Start the worker and the server as in the README.
4. Back to the cloud: stop the worker, dump and `deploy/cloud/db.sh seed` as in Setup step 2, `gh workflow enable cloud`.

While the cloud website is live, never run a worker with `SCOUT_REMOTE_ENABLED=true`: its `remote_publish` job
deploys the old tunnel launcher to the same Firebase project, over the website.

## Code

| Path | What |
| --- | --- |
| `.github/workflows/cloud.yml` | The run: Postgres, restore, collect, save, build, export, deploy |
| `deploy/cloud/db.sh` | `restore`, `save`, `seed` against the release `db` (uploads first, renames after, so a failed upload loses nothing) |
| `deploy/cloud/firebase.json` | Hosting: SPA rewrite, `no-cache`, security headers, `noindex` |
| `scout/cloud.py` | Lanes, due rules, the time-boxed run (`python -m scout cloud-run [--plan]`) |
| `scout/jobs.py` | `set_deadline`, `_out_of_time`, `_rotating` (deadlines and cursors used by the jobs) |
| `scout/static_export.py` | `python -m scout export-static <dir>`: the JSON files below |
| `web/src/static.ts` | The API in the browser for static builds (`vite build --mode static`, flag `STATIC` in `brand.ts`) |
| `scripts/online_check.py` | Every page at 320, 390 and 1280 px in headless Chrome, against a built site and an export or against the live site: no script errors, error boxes, spinners or page wider than the screen |

### Data files

| File | Content |
| --- | --- |
| `meta.json` | Export time, last collection, counts, shard sizes |
| `apps.json`, `devs.json` | Columnar indexes of every game (`INDEX_FIELDS`: search fields, metrics, 7-day install gain, SDKs, engine) and studio |
| `app/<id // 64>.json` | Per game: detail, 365-day history, daily rank history (top 3 charts, 30 days), timeline, reviews |
| `dev/<id // 512>.json` | Per studio: detail, publisher evidence, transfers, app-ads.txt domain |
| `charts/<platform>.<country>.<chart>.<genre>.json` | Latest capture, the one about a day earlier, and the captures for the mover windows, as app id lists |
| `events.json`, `installs/<days>.json`, `showcase.json`, `ads.json`, `xray.json`, `xray/<id>.json` | Feeds, install gains, gallery, ad library, X-Ray reports |
| `overview.json`, `catalog.json`, `publishers.json`, `publisher/<slug>.json`, `radar/*.json`, `pulse/<days>.json`, `opportunities/<kind>.json`, `steam.json`, `ideas.json`, `health.json`, `charts/options.json` | Answers of the matching API routes, saved as they are |

### Keeping both versions in step

- `web/src/static.ts` re-implements parts of `scout/queries.py` in TypeScript: `matcher` is `_where`, `sorter` is
  `SORTS`, plus top charts, movers, the events feed, studio search, similar games and compare. When a filter, sort
  or field changes in `queries.py`, change `static.ts` too (and `static_export.INDEX_FIELDS` if the index needs the
  field).
- A page that calls a new GET route needs a matching entry in `ROUTES` in `static.ts`, or it shows "not found"
  online. A new write action must be hidden when `STATIC` is true.
- A new private table or column must stay out of the export; add it to the secrets in `tests/test_static_export.py`.
- Check before pushing:

```bash
(cd web && npm run build:static)
.venv/bin/python -m scout export-static /tmp/site-data
.venv/bin/python scripts/online_check.py web/dist-static /tmp/site-data
```

Numbers from the first local export (2026-12-06, 18,837 games): 1,442 files, 174 MB, 18-30 s. On the runner
(27,772 games): 15 s.

```bash
.venv/bin/python scripts/online_check.py https://hitseer-ai.web.app    # the live site, after a run
```
