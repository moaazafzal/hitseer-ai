# Cloud version (GitHub Actions + Firebase Hosting)

Since 2026-12-06 HitSeer AI runs without the Mac. About every hour a GitHub Actions workflow in this repository
restores the database, collects for a fixed time, saves the database again and publishes a read-only copy of the web
app to <https://hitseer-ai.web.app>. The full app (AI, X-Ray, watchlists, alerts, edits, REST API, MCP) is the same
code and can still run on a Mac ([below](#running-the-full-app-on-a-mac-again)).

The repository is **public** since 2026-12-06 (evening), so the Actions minutes are free without a limit; until then
it was private, with four runs a day. Everything in it can be read by anyone: code, docs, history, workflow logs and
the release `db`, whose database dumps are therefore encrypted ([Privacy](#privacy)). It has no licence file, so
the code is not open source: all rights stay with the owner.

```
GitHub Actions, workflow .github/workflows/cloud.yml, once an hour (next.yml is the timer) + manual runs
  1. Postgres 17 in Docker  <-  decrypt  <-  release "db": aquascout.dump.enc (pg_dump of the whole database)
  2. python -m scout cloud-run --budget 7 --analyze 2    collect in 7 parallel lanes, then analyse
  3. pg_dump  ->  encrypt (secret DB_KEY)  ->  release "db" (newest dump + the one before)
  4. npm run build:static + python -m scout export-static    -> deploy/cloud/site (web app + /data/*.json)
  5. FirebaseExtended/action-hosting-deploy  ->  Firebase Hosting, project hitseer-ai (Spark plan, static files)

once a week, workflow google-ads.yml (started by cloud.yml when the stored read is 7 days old)
  Google's ads files (426 GB)  ->  python -m scout google-ads  ->  encrypt  ->  release "db": google-ads.jsonl.gz.enc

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
- **Ads:** the Ad Library lists ads of tracked games only, per game the 12 most seen, the 12 fastest growing and every
  one of the last 60 days; a game's Ads tab has its 60 most seen ones. The totals count all of them.
- **Ties** (equal rank, rating or title) may sort in another order.
- **Freshness:** data is as old as the last run, normally under an hour plus GitHub's start delay.

## Schedule, budget and what runs

- **When:** once an hour. At its end every update starts the workflow `next` (`.github/workflows/next.yml`), whose job
  waits in the environment `hourly` and then starts the next update. The environment has a
  [wait timer](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments) of 50
  minutes; a waiting job gets no machine and costs no minutes. A newer timer replaces an older one, so an update started
  by hand moves the rhythm instead of doubling it.
- **Safety net:** three scheduled starts an hour (cron `11,31,51 * * * *`) get the updates going again when a timer was
  lost. They are not the clock because GitHub starts scheduled runs late under load and drops some: on 2026-12-06 one of
  six came by 21:50 UTC, 3.5 hours late.
- **Google's ads, once a week:** the job `next` of an update starts `google-ads.yml` when the stored read is at least 167
  hours old (after a failed read again 23 hours later). It reads Google's 2,500 files in about 20 minutes next to the
  hourly updates and replaces `google-ads.jsonl.gz.enc`. Every update downloads that file, and the job `google_ads` matches it
  with the studios every 6 hours, so new studios get their ads the same day. Without the file the job is skipped and the
  website keeps what it has. By hand: `gh workflow run google-ads.yml`.
- **Never twice:** the job `due` lets a timer or a scheduled start go on only when the last saved database and the last
  failed run are at least 45 minutes old; otherwise the run ends after a few seconds. Updates started by hand always go.
  `SCOUT_CLOUD_EVERY_H` in the workflow is the hours between updates.
- **How long:** collection 7 minutes in seven lanes at once, then up to 2 minutes of analysis; with restore, save,
  build and deploy the first full run took 9 minutes (2026-12-06; restore 20 s, save 10 s, build and export 25 s,
  deploy 40 s). Clearly more means that a job ignores its deadline: the run waits up to 5 minutes for it, and the jobs
  behind it in its lane are missing from the summary in the log. `timeout-minutes: 35`. Runs never overlap (`concurrency: cloud`).
- **Lanes** (`scout/cloud.py`), one thread each, so the polite pacing of different sources overlaps instead of adding
  up: `apple_rss` (charts, new apps, reviews), `apple_api` (Lookup enrichment, discovery, studio watch, cross-store
  links), `apple_web` (product pages), `play`, `steam`, `web` (app-ads.txt, εxodus), `snapchat` (ad gallery, about 280
  requests a run; long lists of ads are read in turns of 40 pages). Inside a lane the due jobs share the lane's
  remaining time. When they finish early, the lane's queue jobs (`REPEAT`: `apple_enrich`,
  `apple_discovery`, `apple_pages`, `play_refresh`, `play_discovery`, `snap_ads`) run again, at most once a minute, until the
  lane's time is up: in the first run `apple_new_apps` found 3,622 new games while `apple_enrich` had already found
  its queue empty, so they would have waited for the next run for their details. A queue job that fails is not
  repeated in the same run.
- **Which jobs are due** (`cloud.is_due`):
  - `EVERY_RUN`: the hourly US chart and the queue jobs (App Store enrichment, discovery and pages; Play refresh and
    discovery; Snapchat ads) get time in every run.
  - `ROTATING`: jobs that walk a list (App Store charts per country and genre, new-app feeds of every storefront,
    reviews, 500 App Store and 300 Play studios a day, 500 app-ads.txt files a day) run in every run while their cycle
    is open, until each item was done once. The next cycle starts
    when the job's period has passed since the last cycle began (kv `cycle:<job>`), so the daily charts are
    captured once a day and the new-app feeds twice a day, however many runs a cycle takes.
  - Every other job runs when its schedule on the Mac has nearly come round again: after
    `max(period - RUN_EVERY_H / 2, 0.75 × period)`, `RUN_EVERY_H` being `SCOUT_CLOUD_EVERY_H` (1). With hourly runs
    a daily job runs at the first run 23.5 hours after its last one, a weekly job after 167.5 hours.
- **Cut-off jobs:** a run starts by marking jobs still `running` in `job_runs` as failed (a run that hit its
  timeout, or the Mac's worker stopped before the dump), as the worker does at its start.
- **Deadlines:** each job gets a deadline (`jobs.set_deadline`); its loops stop between two requests when time is up
  and record `stopped_at_deadline`. Jobs that walk a list keep a cursor (`cursor:<job>`) and their cycle
  (`cycle:<job>`: items left, start, end) in table `kv`, so the next run continues where this one stopped and no run
  takes an item twice (`jobs._rotating`). Lists that hold only what is still due need no cursor (`queue=True`).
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
  paced at 15 calls a minute), `SCOUT_DB_POOL_MAX=30` (seven lanes hold a lock connection and a query connection
  each), `SCOUT_CLOUD_EVERY_H=1`, AI off, remote access and open access off. `SCOUT_DB_KEY` (from the secret
  `DB_KEY`) is given only to the restore and save steps, not to the installs, builds or the collector.

## Limits and cost (€0)

- **GitHub Actions minutes:** free and without a limit for public repositories on GitHub's standard runners, so
  hourly runs (about 24 × 10 = 240 minutes a day) cost nothing. A private repository would get 2,000 minutes a
  month for all private repositories together: if this one is ever made private again, go back to four runs a day
  (cron `17 0,6,12,18 * * *` and `SCOUT_CLOUD_EVERY_H: "6"`), about 1,250 minutes a month.
- **GitHub's terms:** Actions may be used to build, test and publish the repository's own project, not as a general
  compute service. This workflow runs the project's own code and publishes its website; keep it that way (one run
  of about 10 minutes an hour plus a few checks of seconds, nothing that runs nonstop, nothing unrelated to HitSeer AI).
- **60 days without activity:** GitHub pauses the schedule of a public repository when nothing happened in it for
  60 days. The workflow's last step makes an empty commit when nothing was pushed for 45 days. If the schedule was
  paused anyway: Actions → cloud → Enable workflow, or `gh workflow enable cloud.yml`.
- **Release storage:** release assets have no storage or bandwidth quota (each file must stay under 2 GiB). Each run
  uploads one dump (62 MB with 28,985 apps on 2026-12-06, 104 MB with 55,051 a day later) and deletes the oldest; it
  grows with the data; long before 2 GiB, prune snapshots or split the dump.
- **Google's ads files** are read by a runner from Google's public storage: free for both sides, 426 GB a week that are
  never stored. The result (80 MB) is downloaded by every update from the release.
- **Firebase Hosting Spark:** 10 GB stored, 360 MB a day served. The site is about 175 MB of JSON (1,440 files,
  about 45 MB compressed); a deploy uploads only changed files. A visitor downloads only what a page needs: the app
  index (`apps.json`, 6.4 MB compressed with 55,051 games, about 117 bytes a game) once per visit for search pages, a game bundle (about 0.5 MB compressed)
  per game page. Files are served with `no-cache`, so a repeat visit revalidates and gets a 304 when nothing
  changed. When a day's transfer is used up, Firebase stops serving until the next day. Keep few old releases:
  Firebase console → Hosting → release storage settings (set to 5). Hourly deploys are fine: each uploads only the
  files that changed.
- **Shared runner addresses:** GitHub's runners share IP addresses with many other users. Apple and Google may
  throttle them sooner than a home connection; the pacing is unchanged and errors show on Data health. A source
  that is blocked collects less, nothing is invented.
- **Visibility:** the website has no sign-in (Firebase Hosting serves static files; a login needs a server or the
  paid Blaze plan). Anyone with the link can read it; it is marked `noindex` and linked from nowhere. Only market
  data is exported ([below](#privacy)).

## Privacy

**Export.** `scout/static_export.py` never reads users, password hashes, API keys, lists, saved searches, alert
rules or AI runs (prompts and answers). It drops X-Ray folders, logs and input paths, studio phone numbers, who
linked a publisher by hand, disk and backup details, and replaces local paths in any text (job errors, notes) with
"(local path)". `tests/test_static_export.py` seeds all of these and fails if any reaches the files.

**Database dumps.** The release `db` holds the **whole** database, including password hashes and AI prompts, and the
repository is public, so `deploy/cloud/db.sh` only ever uploads it encrypted: AES-256-CBC with a key derived by
PBKDF2 (200,000 iterations, random salt), `openssl enc ... -pass env:SCOUT_DB_KEY`, so the key never appears on a
command line or in a log. The key is the repository secret `DB_KEY`, which GitHub never shows again; the only
copy is in the owner's private companion repository (below; the Mac's copy went with the local folder on 2026-12-07).
Without the key no dump can be read: losing the secret and the copy means starting the database again. `db.sh` refuses to run
without the key, and a dump that does not decrypt to a `pg_dump` archive is never loaded. The unencrypted dumps of the
private days were deleted from the release before the repository went public.

**Secrets backup.** A private companion repository of the owner (since 2026-12-06, deliberately not named here) holds
the database key, the admin password and session key of the full app and the Mac's `.env`, under the same paths as in
this project, with a README on restoring and replacing them. Checked from a fresh clone: its key decrypts the dump
the workflow saved. The workflow does not use that repository. Put every new secret there as well as into the
repository secrets.

**Logs.** Workflow logs are public. GitHub masks the secrets it knows; never print rows of the database, keys or
tokens in a step.

## Setup (done 2026-12-06; how to redo it)

1. **Firebase key:** a service account in project `hitseer-ai` with the role *Firebase Hosting Admin* (Google Cloud
   console → IAM & Admin → Service accounts), a JSON key, stored as repository secret `FIREBASE_SERVICE_ACCOUNT`:
   `gh secret set FIREBASE_SERVICE_ACCOUNT < key.json`, then delete `key.json`. To rotate: add a new key, set the
   secret again, delete the old key in the console.
2. **Database key:** `openssl rand -base64 48 | tr -d '\n' > data/cloud-db-key.txt`, then
   `gh secret set DB_KEY < data/cloud-db-key.txt`, and copy the file to the private companion repository. To change
   the key: pause the workflow, `fetch` the newest dump with the old key, set the new secret, `seed` it with the new
   key, delete the `aquascout-prev.dump.enc` that still has the old one, update the companion repository, resume.
3. **Database:** dump a database with a Postgres 17 client and upload it encrypted:
   `pg_dump -Fc -Z 6 -f /tmp/aquascout.dump aquascout`, then
   `SCOUT_DB_KEY=$(cat data/cloud-db-key.txt) deploy/cloud/db.sh seed /tmp/aquascout.dump` and delete
   `/tmp/aquascout.dump`. `save` refuses to replace the dump with a database of fewer than 1,000 apps (`MIN_APPS`).
4. **Timer:** `gh api -X PUT repos/OWNER/REPO/environments/hourly -F wait_timer=50` (wait timers are free in public
   repositories only). Without it the timer ends at once, `due` refuses the early update and the scheduled starts are all
   that is left.
5. **First run:** `gh workflow run cloud.yml`, then `gh run watch`. It starts the first timer.

## Operating it

```bash
gh run list --workflow cloud.yml                # recent runs
gh run list --workflow next.yml --limit 1       # the timer: "waiting" until the next update starts
gh run view <id> --log                          # one run's log (the cloud-run summary lists every job)
gh workflow run cloud.yml                       # run now (budget input: -f budget=5)
gh workflow run cloud.yml -f publish_only=true  # republish the saved data without collecting
gh workflow run google-ads.yml                  # read Google's ads now (-f files=40: speed test, saves nothing)
gh workflow disable cloud.yml                   # pause (gh workflow enable cloud.yml to resume)
```

Use the file name `cloud.yml`: `gh workflow disable cloud` once answered "Could not find any workflows named cloud".

- **Data health** on the website lists every job with its last cloud run, errors and `stopped_at_deadline`.
- **Database rollback:** the release keeps `aquascout-prev.dump.enc`. Delete `aquascout.dump.enc` in the release
  and the next run restores the previous one. `restore` also falls back by itself when a dump does not decrypt or
  does not load.
- **Website rollback:** Firebase console → Hosting → release history → Rollback.
- **Change schedule or budget:** change the wait timer (setup step 4), the cron line, the 45 minutes in the job `due` and
  `SCOUT_CLOUD_EVERY_H` together, or `--budget`. A run must end well within the hour (now about 10 minutes).
- **Failed updates:** GitHub mails only about runs that a person or the schedule started, not about those the timer
  started. "Updated ... ago" at the top of the website and Data health show when updates stopped.

## Running the full app on a Mac again

No Mac has a copy since 2026-12-07. First install the project ([README](../README.md#install), without `init`) and put
the owner's private files in place (`data/` and `.env` from the private companion repository; the database key is in
`data/cloud-db-key.txt`). X-Ray also needs the Aqua extractor. Then:

1. `gh workflow disable cloud.yml`, so two collectors do not write two diverging databases (a waiting timer sees that and
   does nothing).
2. `SCOUT_DB_KEY=$(cat data/cloud-db-key.txt) deploy/cloud/db.sh fetch /tmp/aquascout.dump` (downloads and
   decrypts the newest dump), then
   `dropdb --if-exists aquascout; createdb aquascout; pg_restore --no-owner --no-acl -d aquascout /tmp/aquascout.dump`,
   `rm /tmp/aquascout.dump` and `.venv/bin/python -m scout init`.
3. Start the worker and the server as in the README.
4. Back to the cloud: stop the worker, dump and `seed` as in Setup step 3, `gh workflow enable cloud.yml`,
   `gh workflow run cloud.yml`.

While the cloud website is live, never run a worker with `SCOUT_REMOTE_ENABLED=true`: its `remote_publish` job
deploys the old tunnel launcher to the same Firebase project, over the website.

## Code

| Path | What |
| --- | --- |
| `.github/workflows/cloud.yml` | Job `due` (is an update due?), then the run: Postgres, restore, collect, save, build, export, deploy, keep-alive commit; job `next` starts the timer |
| `.github/workflows/next.yml` | The timer: waits in the environment `hourly`, then starts `cloud.yml` |
| `.github/workflows/google-ads.yml` | The weekly read of Google's ads files |
| `.github/workflows/page-check.yml` | `scripts/online_check.py` against the live site, by hand after a change to the web app; keeps the screenshots for a day |
| `deploy/cloud/db.sh` | `restore`, `save`, `seed`, `fetch`, `save-google`, `fetch-google` against the release `db`, encrypting and decrypting with `SCOUT_DB_KEY` (uploads first, renames after, so a failed upload loses nothing) |
| `deploy/cloud/firebase.json` | Hosting: SPA rewrite, `no-cache`, security headers, `noindex` |
| `scout/cloud.py` | Lanes, due rules (`EVERY_RUN`, `ROTATING`, `RUN_EVERY_H`), the time-boxed run (`python -m scout cloud-run [--plan]`) |
| `scout/jobs.py` | `set_deadline`, `_out_of_time`, `_rotating`, `rotation_cycle` (deadlines, cursors and cycles used by the jobs) |
| `scout/static_export.py` | `python -m scout export-static <dir>`: the JSON files below |
| `web/src/static.ts` | The API in the browser for static builds (`vite build --mode static`, flag `STATIC` in `brand.ts`) |
| `scripts/online_check.py` | Every page at 320, 390, 820 and 1280 px in headless Chrome, plus the icons, app manifest and share picture, against a built site and an export or against the live site: no script errors, error boxes, spinners, page wider than the screen or text out of its card |

### Data files

| File | Content |
| --- | --- |
| `meta.json` | Export time, last collection, counts, shard sizes |
| `apps.json`, `devs.json` | Columnar indexes of every game (`INDEX_FIELDS`: search fields, metrics, 7-day install gain, SDKs, engine) and studio |
| `app/<id // 64>.json` | Per game: detail, 365-day history, daily rank history (top 3 charts, 30 days), timeline, reviews, its 60 most seen ads with their details |
| `dev/<id // 512>.json` | Per studio: detail, publisher evidence, transfers, app-ads.txt domain |
| `charts/<platform>.<country>.<chart>.<genre>.json` | Latest capture, the one about a day earlier, and the captures for the mover windows, as app id lists |
| `events.json`, `installs/<days>.json`, `showcase.json`, `ads.json`, `xray.json`, `xray/<id>.json` | Feeds, install gains, gallery, ad library, X-Ray reports |
| `google-ads.json`, `google/<third and fourth digit of the id>.json` | Companies with ads on Google: the list (columnar), and everything about each one |
| `overview.json`, `catalog.json`, `publishers.json`, `publisher/<slug>.json`, `radar/*.json`, `pulse/<days>.json`, `opportunities/<kind>.json`, `steam.json`, `ideas.json`, `health.json`, `charts/options.json` | Answers of the matching API routes, saved as they are |

### Keeping both versions in step

- `web/src/static.ts` re-implements parts of `scout/queries.py` in TypeScript: `matcher` is `_where`, `sorter` is
  `SORTS`, plus top charts, movers, the events feed, studio search, companies with ads on Google, similar games and compare. When a filter, sort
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
gh workflow run page-check.yml                                           # the same on GitHub
```
