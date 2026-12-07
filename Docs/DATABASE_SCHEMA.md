# Database schema

PostgreSQL 17, database `aquascout` (tests: `aquascout_test`). Source of truth: `scout/migrations/*.sql`, applied
in order by `python -m scout init` (and at worker / server start); applied versions are in `schema_migrations`.
Extensions: `pg_trgm` (fuzzy title / studio search). `apps.search` is a generated `tsvector` for full-text search.

## Market data

| Table | Key | Holds |
| --- | --- | --- |
| `apps` | `id`; unique (`platform`, `store_id`) | One row per store listing (`platform` ios / android / steam). Store fields (title, genre, genres, store_tags, price, currency, is_free, has_iap, iap_range, iap_items jsonb, has_ads, content_rating, released_at, store_updated_at, version, min_os, size_bytes, summary, description, release_notes, icon / header / screenshots / video, languages, rating, rating_count, review_count, histogram int[1..5], installs_min / installs_exact / installs_label); derived fields (`tags`, `offer_tags`, `best_rank`, `last_chart_at`, `counterpart_id` = same game on the other store); collection state (`status` active / removed, `tracked_reasons`, `priority` 1 = watched ... 5 = discovery, `first_seen_at`, `detail_fetched_at`, `page_fetched_at`); `extra` jsonb (`storefront`, `market`, `us_checked`, `lookup_miss`, `page_info`, `similar`, `more_by_developer`, Steam publishers / metacritic, `exodus_checked_at`) |
| `developers` | `id`; unique (`platform`, `store_dev_id`) | Store accounts: name, website, email, address, phone, `country` + `country_source` (address / manual), privacy_url, `publisher_id` + `publisher_score`, starred, watched, is_game_dev, app / game counts, `extra` (Apple `seller_name`, Play `numeric_id` and `legal_name` of companies, `publisher_manual`) |
| `publishers` | `id`; unique `slug` | Publisher seeds and additions: domains, `sdk_markers`, `account_names`, hq_country, kind, notes |
| `publisher_evidence` | `id`; unique (publisher, developer, app, kind, md5(detail)) | Why a studio is linked: `kind` (account_name, sdk, app_ads_manager, app_ads_overlap, privacy_domain, email_domain, website_domain, transfer, ad_account, manual), `detail` jsonb, `weight` |
| `app_snapshots` | (`app_id`, `day`) | Daily metrics: rating, rating_count, review_count, installs_min, installs_exact, price, version, `metrics` jsonb (histogram, SteamSpy owners / CCU) |
| `app_versions` | (`app_id`, `version`) | Every version seen: released_at, notes, min_os, size_bytes, source |
| `app_events` | `id` | Change log: `kind` (first_seen, new_release, version_update, title_change, developer_change, price_change, monetization_change, icon_change, screenshots_change, installs_milestone, removed, relisted), `occurred_at`, `detected_at`, `old` / `new` jsonb, `source` |
| `chart_runs` | `id` | One chart capture: platform, country, chart (top_free, top_paid, top_grossing, new_free, new_paid, steam lists), category (genre id), captured_at, source, `app_ids` bigint[] in rank order (GIN-indexed) |
| `reviews` | `id`; unique (`app_id`, `source_review_id`) | Store reviews: country, author, rating, title, body, version, created_at |
| `tags` | `slug` | Tag catalogue: name, kind (mechanic / theme / business), patterns, description |
| `app_tag_sources` | (`app_id`, `tag`, `source`) | Every tag with its source (`rule`, `store`, `ai`, `manual`, `manual_remove`) and confidence. `apps.tags` = union minus manual removals (`analysis.tags.TAGS_EXPR`) |
| `app_ads_txt` | `domain` | Fetched app-ads.txt: http_status, parsed `lines` (system, account, DIRECT / RESELLER), `variables` (OWNERDOMAIN, MANAGERDOMAIN ...), sha256, error |
| `xray_reports` | `id` | One analysis: app_id, package, version_name / code, `input_source` (path, upload, adb, apkpure, exodus), input_ref, status (queued / running / done / failed), `mode` (xray / dna / exodus), engine, engine_version, scripting_backend, abis, sdk_count, `keys` jsonb (admob_app_id, admob_publisher, applovin_sdk_key, facebook_app_id), permissions, `summary` jsonb, `dna` jsonb, out_dir, log, error |
| `xray_sdks` | (`report_id`, `sdk`) | SDKs per report: category, evidence[] |
| `ad_creatives` | `id`; unique (`source`, `source_ad_id`) | Ads: app_id (linked by store id, bundle or package), network, advertiser, format (video / image / lens), countries, platforms, first / last seen, media / thumb / landing URLs, title, body, `raw`. Snapchat (`snap_api`): one row per video and game, with `impressions` (views in the EU and Turkey), `impressions_gain` since `gain_since` (the check before), `ads` that use the video, `status` (active = not paused / stopped), `playable_url`; `raw.seen` = views per check. `found_at` = first import, `fetched_at` = last refresh |
| `ad_searches` | (`source`, `term`) | Advertiser names searched in an ad library: checked_at, next_check, ads `found` and `matched` to tracked games, `complete` (every ad was read), error |
| `google_advertisers` | `id` (Google's advertiser id, the smallest of the company's accounts) | Companies with ads about games on Google, from the weekly read: name, legal_name, country, `day` of the files, ads (and `all_ads` with other topics), running (last 7 days), month, new and new_before (30 days each), views_min / views_max (until 90 days before `day`; max null = no upper end, 0 = no number yet), play_views, first / last day; jsonb: formats, shown_on (places), countries, months (ads started), `top` (the most shown and the newest ads), accounts, history (running ads per weekly read) |
| `google_advertiser_studios` | (`advertiser_id`, `developer_id`) | Which studio accounts a company is, by name; written new by every run of the job |
| `discovery_queue` | (`platform`, `store_id`) | Packages and ids waiting to be read: source, priority, attempts, last_try_at, outcome |
| `radar_days` | `day` | Daily Radar: stats, picks (with reasons), AI `summary` |
| `opportunities` | `id` | Opportunity Engine rows: computed_at, kind (rising_app, tag_momentum, tag_combo, niche_gap, publisher_focus), key, title, score, evidence |
| `ideas` | `id` | AI game ideas: run_id, title, pitch, body, tags, `references_` (apps it builds on), starred, in_showcase, gdd_run_id |

## Accounts and workspace

| Table | Holds |
| --- | --- |
| `users` | username, scrypt `password_hash`, role (admin / member / viewer), last_login_at |
| `api_keys` | user_id, name, prefix, SHA-256 `key_hash`, last_used_at, revoked_at |
| `lists`, `list_items` | Watchlists / bookmarks / collections; an item is exactly one of app, developer, publisher |
| `saved_searches` | Named filter sets (`params` jsonb, same keys as the search API) |
| `alert_rules`, `alert_events` | Rules (kind, params, channels inapp / webhook / macos, webhook_url, `cursor_event_id`, last_checked_at) and delivered alerts (title, body, link, payload, delivery result, read_at) |
| `ai_runs` | Every AI call: kind, input, output, output_json, evidence, provider, model, status, error, duration |

## System

| Table | Holds |
| --- | --- |
| `job_runs` | job, trigger (schedule / catch-up / cli / admin / test), started / finished, status (running / ok / partial / skipped / failed), stats jsonb, error |
| `source_health` | per source: last ok / error, consecutive failures, requests today, robots.txt blocks |
| `kv` | small key-value settings and markers (for example the 2026-12-05 data cleanup note), cursors of the rotating jobs, unfinished Snapchat reads (`snap_read:<name>`), about the read of Google's ads (`google_ads`) |
| `schema_migrations` | applied migration versions |

## Roles

- Owner connection: the local OS user (trust authentication on the Unix socket).
- `aquascout_reader`: LOGIN, NOINHERIT, `default_transaction_read_only = on`, `statement_timeout = 20s`; SELECT on
  the market tables listed in `setup.READER_TABLES` only. Used by MCP `run_sql` and therefore by the AI.

## Backups

`backup` job at 01:30: `pg_dump -Fc` into `data/backups/aquascout-YYYYMMDD-HHMM.dump`, newest 5 kept. Restore:

```bash
createdb aquascout_restore && pg_restore -d aquascout_restore data/backups/<file>.dump
```
