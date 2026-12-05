-- Aqua Scout schema v1. Every fact keeps where it came from (source columns, raw jsonb where useful).
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- ------------------------------------------------------------------ publishers / developers
CREATE TABLE publishers (
    id            bigserial PRIMARY KEY,
    slug          text NOT NULL UNIQUE,
    name          text NOT NULL,
    domains       text[] NOT NULL DEFAULT '{}',
    sdk_markers   text[] NOT NULL DEFAULT '{}',     -- X-Ray SDK names that identify this publisher
    account_names text[] NOT NULL DEFAULT '{}',     -- store account names owned by the publisher itself
    hq_country    text,
    kind          text NOT NULL DEFAULT 'publisher', -- publisher | studio_group
    starred       boolean NOT NULL DEFAULT false,
    notes         text,
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE developers (
    id                     bigserial PRIMARY KEY,
    platform               text NOT NULL CHECK (platform IN ('ios', 'android', 'steam')),
    store_dev_id           text NOT NULL,
    name                   text NOT NULL,
    website                text,
    email                  text,
    address                text,
    phone                  text,
    country                text,          -- ISO2, see country_source
    country_source         text,          -- address | manual | publisher
    privacy_url            text,
    publisher_id           bigint REFERENCES publishers(id) ON DELETE SET NULL,
    publisher_score        real,
    starred                boolean NOT NULL DEFAULT false,
    watched                boolean NOT NULL DEFAULT false,
    is_game_dev            boolean NOT NULL DEFAULT false,
    app_count              int NOT NULL DEFAULT 0,
    game_count             int NOT NULL DEFAULT 0,
    first_seen_at          timestamptz NOT NULL DEFAULT now(),
    last_fetched_at        timestamptz,
    portfolio_checked_at   timestamptz,
    extra                  jsonb NOT NULL DEFAULT '{}',
    UNIQUE (platform, store_dev_id)
);
CREATE INDEX developers_name_trgm ON developers USING gin (name gin_trgm_ops);
CREATE INDEX developers_publisher ON developers (publisher_id);

-- ------------------------------------------------------------------ apps
CREATE TABLE apps (
    id                  bigserial PRIMARY KEY,
    platform            text NOT NULL CHECK (platform IN ('ios', 'android', 'steam')),
    store_id            text NOT NULL,        -- iOS track id | Android package | Steam appid
    bundle_id           text,
    title               text NOT NULL,
    developer_id        bigint REFERENCES developers(id) ON DELETE SET NULL,
    is_game             boolean,
    genre               text,
    genre_id            text,
    genres              text[] NOT NULL DEFAULT '{}',
    store_tags          text[] NOT NULL DEFAULT '{}',   -- the store's own tags (Play category chips, Steam genres)
    price               numeric(10, 2),
    currency            text,
    is_free             boolean,
    has_iap             boolean,
    iap_range           text,
    iap_items           jsonb,                          -- [{name, price}] from the App Store page
    has_ads             boolean,
    content_rating      text,
    released_at         date,
    store_updated_at    timestamptz,
    version             text,
    min_os              text,
    size_bytes          bigint,
    summary             text,
    description         text,
    release_notes       text,
    icon_url            text,
    header_url          text,
    screenshots         jsonb NOT NULL DEFAULT '[]',
    video_url           text,
    store_url           text,
    languages           text[],
    rating              real,
    rating_count        bigint,
    review_count        bigint,
    histogram           bigint[],
    installs_min        bigint,
    installs_exact      bigint,
    installs_label      text,
    status              text NOT NULL DEFAULT 'active',  -- active | removed
    tags                text[] NOT NULL DEFAULT '{}',    -- merged mechanic/theme tags
    offer_tags          text[] NOT NULL DEFAULT '{}',    -- free | paid | iap | ads | no_ads | subscription
    tracked_reasons     text[] NOT NULL DEFAULT '{}',    -- chart | new_feed | dev_watch | discovery | watchlist | manual | steam
    priority            smallint NOT NULL DEFAULT 5,     -- 1 = refresh first
    counterpart_id      bigint,                          -- same game on the other store
    first_seen_at       timestamptz NOT NULL DEFAULT now(),
    detail_fetched_at   timestamptz,
    page_fetched_at     timestamptz,                     -- App Store web page (IAPs, histogram, similar)
    last_chart_at       timestamptz,
    best_rank           int,
    extra               jsonb NOT NULL DEFAULT '{}',
    search              tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('simple', coalesce(title, '')), 'A') ||
        setweight(to_tsvector('simple', coalesce(summary, '')), 'B') ||
        setweight(to_tsvector('simple', left(coalesce(description, ''), 3000)), 'C')
    ) STORED,
    UNIQUE (platform, store_id)
);
CREATE INDEX apps_search ON apps USING gin (search);
CREATE INDEX apps_title_trgm ON apps USING gin (title gin_trgm_ops);
CREATE INDEX apps_developer ON apps (developer_id);
CREATE INDEX apps_released ON apps (released_at DESC NULLS LAST);
CREATE INDEX apps_updated ON apps (store_updated_at DESC NULLS LAST);
CREATE INDEX apps_first_seen ON apps (first_seen_at DESC);
CREATE INDEX apps_tags ON apps USING gin (tags);
CREATE INDEX apps_bundle ON apps (bundle_id);
CREATE INDEX apps_refresh ON apps (platform, priority, detail_fetched_at NULLS FIRST);

-- one row per app per day; the history behind every chart on an app page
CREATE TABLE app_snapshots (
    app_id          bigint NOT NULL REFERENCES apps(id) ON DELETE CASCADE,
    day             date NOT NULL,
    captured_at     timestamptz NOT NULL DEFAULT now(),
    rating          real,
    rating_count    bigint,
    review_count    bigint,
    installs_min    bigint,
    installs_exact  bigint,
    price           numeric(10, 2),
    version         text,
    metrics         jsonb NOT NULL DEFAULT '{}',   -- platform specific (steam ccu/owners, histogram)
    PRIMARY KEY (app_id, day)
);

CREATE TABLE app_versions (
    app_id       bigint NOT NULL REFERENCES apps(id) ON DELETE CASCADE,
    version      text NOT NULL,
    released_at  timestamptz,
    notes        text,
    min_os       text,
    size_bytes   bigint,
    source       text NOT NULL,
    PRIMARY KEY (app_id, version)
);

-- every detected change; feeds Timeline, Transfers, Home feed and Alerts
CREATE TABLE app_events (
    id           bigserial PRIMARY KEY,
    app_id       bigint NOT NULL REFERENCES apps(id) ON DELETE CASCADE,
    kind         text NOT NULL,
    occurred_at  timestamptz NOT NULL,
    detected_at  timestamptz NOT NULL DEFAULT now(),
    old          jsonb,
    new          jsonb,
    source       text
);
CREATE INDEX app_events_kind_time ON app_events (kind, occurred_at DESC);
CREATE INDEX app_events_app ON app_events (app_id, occurred_at DESC);
CREATE INDEX app_events_id_kind ON app_events (id, kind);

-- ------------------------------------------------------------------ charts
CREATE TABLE chart_runs (
    id           bigserial PRIMARY KEY,
    platform     text NOT NULL,
    country      text NOT NULL,
    chart        text NOT NULL,   -- top_free | top_paid | top_grossing | new_free | new_paid | play_category | steam_*
    category     text NOT NULL,   -- genre id / slug
    captured_at  timestamptz NOT NULL DEFAULT now(),
    source       text NOT NULL,
    app_ids      bigint[] NOT NULL
);
CREATE INDEX chart_runs_lookup ON chart_runs (platform, country, chart, category, captured_at DESC);
CREATE INDEX chart_runs_apps ON chart_runs USING gin (app_ids);
CREATE INDEX chart_runs_time ON chart_runs (captured_at DESC);

-- ------------------------------------------------------------------ reviews
CREATE TABLE reviews (
    id                bigserial PRIMARY KEY,
    app_id            bigint NOT NULL REFERENCES apps(id) ON DELETE CASCADE,
    source_review_id  text NOT NULL,
    country           text,
    author            text,
    rating            smallint,
    title             text,
    body              text,
    version           text,
    created_at        timestamptz,
    UNIQUE (app_id, source_review_id)
);
CREATE INDEX reviews_app_time ON reviews (app_id, created_at DESC);

-- ------------------------------------------------------------------ tags
CREATE TABLE tags (
    slug         text PRIMARY KEY,
    name         text NOT NULL,
    kind         text NOT NULL,        -- mechanic | theme | genre | style | business
    patterns     text[] NOT NULL DEFAULT '{}',
    description  text
);
CREATE TABLE app_tag_sources (
    app_id      bigint NOT NULL REFERENCES apps(id) ON DELETE CASCADE,
    tag         text NOT NULL,
    source      text NOT NULL,         -- rule | store | ai | manual
    confidence  real NOT NULL DEFAULT 1,
    PRIMARY KEY (app_id, tag, source)
);

-- ------------------------------------------------------------------ publisher evidence
CREATE TABLE publisher_evidence (
    id            bigserial PRIMARY KEY,
    publisher_id  bigint NOT NULL REFERENCES publishers(id) ON DELETE CASCADE,
    developer_id  bigint REFERENCES developers(id) ON DELETE CASCADE,
    app_id        bigint REFERENCES apps(id) ON DELETE CASCADE,
    kind          text NOT NULL,     -- account_name | privacy_domain | email_domain | website_domain | app_ads_manager | app_ads_overlap | sdk | ad_account | transfer | manual
    detail        jsonb NOT NULL DEFAULT '{}',
    weight        real NOT NULL,
    detected_at   timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX publisher_evidence_unique ON publisher_evidence (publisher_id, coalesce(developer_id, 0), coalesce(app_id, 0), kind, md5(detail::text));

CREATE TABLE app_ads_txt (
    domain       text PRIMARY KEY,
    fetched_at   timestamptz,
    http_status  int,
    lines        jsonb NOT NULL DEFAULT '[]',   -- [{system, account, rel}]
    variables    jsonb NOT NULL DEFAULT '{}',   -- OWNERDOMAIN, MANAGERDOMAIN, CONTACT...
    sha256       text,
    error        text
);

-- ------------------------------------------------------------------ X-Ray / Game DNA
CREATE TABLE xray_reports (
    id                 bigserial PRIMARY KEY,
    app_id             bigint REFERENCES apps(id) ON DELETE SET NULL,
    package            text,
    version_name       text,
    version_code       text,
    input_source       text NOT NULL,       -- upload | path | adb | apkpure
    input_ref          text,
    status             text NOT NULL,       -- queued | running | done | failed
    mode               text NOT NULL DEFAULT 'xray',   -- xray | dna
    created_at         timestamptz NOT NULL DEFAULT now(),
    started_at         timestamptz,
    finished_at        timestamptz,
    engine             text,
    engine_version     text,
    scripting_backend  text,
    abis               text[],
    sdk_count          int,
    keys               jsonb NOT NULL DEFAULT '{}',   -- AdMob app id, AppLovin key, Facebook app id ...
    permissions        text[],
    summary            jsonb NOT NULL DEFAULT '{}',
    dna                jsonb,
    out_dir            text,
    log                text,
    error              text
);
CREATE INDEX xray_reports_app ON xray_reports (app_id, created_at DESC);

CREATE TABLE xray_sdks (
    report_id  bigint NOT NULL REFERENCES xray_reports(id) ON DELETE CASCADE,
    sdk        text NOT NULL,
    category   text,
    evidence   text[] NOT NULL DEFAULT '{}',
    PRIMARY KEY (report_id, sdk)
);
CREATE INDEX xray_sdks_sdk ON xray_sdks (sdk);

-- ------------------------------------------------------------------ ads
CREATE TABLE ad_creatives (
    id              bigserial PRIMARY KEY,
    source          text NOT NULL,     -- meta_api | adscope | store_video
    source_ad_id    text NOT NULL,
    app_id          bigint REFERENCES apps(id) ON DELETE SET NULL,
    network         text,              -- meta | google | tiktok | youtube ...
    advertiser      text,
    advertiser_id   text,
    format          text,              -- video | image | carousel | playable | text
    countries       text[],
    platforms       text[],
    first_seen      date,
    last_seen       date,
    media_url       text,
    thumb_url       text,
    landing_url     text,
    title           text,
    body            text,
    raw             jsonb,
    fetched_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source, source_ad_id)
);
CREATE INDEX ad_creatives_app ON ad_creatives (app_id, last_seen DESC);
CREATE INDEX ad_creatives_seen ON ad_creatives (first_seen DESC);

-- ------------------------------------------------------------------ users & workspace
CREATE TABLE users (
    id              bigserial PRIMARY KEY,
    username        text NOT NULL UNIQUE,
    password_hash   text NOT NULL,
    role            text NOT NULL DEFAULT 'member',   -- admin | member | viewer
    created_at      timestamptz NOT NULL DEFAULT now(),
    last_login_at   timestamptz
);
CREATE TABLE api_keys (
    id            bigserial PRIMARY KEY,
    user_id       bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name          text NOT NULL,
    prefix        text NOT NULL,
    key_hash      text NOT NULL UNIQUE,
    created_at    timestamptz NOT NULL DEFAULT now(),
    last_used_at  timestamptz,
    revoked_at    timestamptz
);
CREATE TABLE lists (
    id          bigserial PRIMARY KEY,
    user_id     bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name        text NOT NULL,
    kind        text NOT NULL DEFAULT 'watchlist',   -- bookmarks | watchlist | competitors
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, name)
);
CREATE TABLE list_items (
    id            bigserial PRIMARY KEY,
    list_id       bigint NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
    app_id        bigint REFERENCES apps(id) ON DELETE CASCADE,
    developer_id  bigint REFERENCES developers(id) ON DELETE CASCADE,
    publisher_id  bigint REFERENCES publishers(id) ON DELETE CASCADE,
    note          text,
    added_at      timestamptz NOT NULL DEFAULT now(),
    CHECK (num_nonnulls(app_id, developer_id, publisher_id) = 1)
);
CREATE UNIQUE INDEX list_items_unique ON list_items (list_id, coalesce(app_id, 0), coalesce(developer_id, 0), coalesce(publisher_id, 0));

CREATE TABLE saved_searches (
    id           bigserial PRIMARY KEY,
    user_id      bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name         text NOT NULL,
    params       jsonb NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    last_run_at  timestamptz
);

CREATE TABLE alert_rules (
    id               bigserial PRIMARY KEY,
    user_id          bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name             text NOT NULL,
    kind             text NOT NULL,   -- saved_search | app_update | transfer | developer_new_app | rank_move | installs_milestone | new_ad | watchlist_any
    params           jsonb NOT NULL DEFAULT '{}',
    channels         text[] NOT NULL DEFAULT '{inapp}',   -- inapp | webhook | macos
    webhook_url      text,
    active           boolean NOT NULL DEFAULT true,
    created_at       timestamptz NOT NULL DEFAULT now(),
    cursor_event_id  bigint NOT NULL DEFAULT 0,
    last_checked_at  timestamptz
);
CREATE TABLE alert_events (
    id          bigserial PRIMARY KEY,
    rule_id     bigint NOT NULL REFERENCES alert_rules(id) ON DELETE CASCADE,
    user_id     bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title       text NOT NULL,
    body        text,
    link        text,
    payload     jsonb NOT NULL DEFAULT '{}',
    created_at  timestamptz NOT NULL DEFAULT now(),
    delivery    jsonb NOT NULL DEFAULT '{}',
    read_at     timestamptz
);
CREATE INDEX alert_events_user ON alert_events (user_id, created_at DESC);

-- ------------------------------------------------------------------ AI
CREATE TABLE ai_runs (
    id           bigserial PRIMARY KEY,
    user_id      bigint REFERENCES users(id) ON DELETE SET NULL,
    kind         text NOT NULL,   -- playground | ideas | gdd | art_style | tagging | radar_summary
    input        jsonb NOT NULL DEFAULT '{}',
    output       text,
    output_json  jsonb,
    evidence     jsonb,
    provider     text,
    model        text,
    status       text NOT NULL DEFAULT 'running',
    error        text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    duration_ms  int
);
CREATE TABLE ideas (
    id          bigserial PRIMARY KEY,
    run_id      bigint REFERENCES ai_runs(id) ON DELETE SET NULL,
    title       text NOT NULL,
    pitch       text NOT NULL,
    body        jsonb NOT NULL DEFAULT '{}',
    tags        text[] NOT NULL DEFAULT '{}',
    references_ jsonb NOT NULL DEFAULT '[]',
    starred     boolean NOT NULL DEFAULT false,
    in_showcase boolean NOT NULL DEFAULT false,
    gdd_run_id  bigint REFERENCES ai_runs(id) ON DELETE SET NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- ------------------------------------------------------------------ reports
CREATE TABLE radar_days (
    day           date PRIMARY KEY,
    generated_at  timestamptz NOT NULL DEFAULT now(),
    stats         jsonb NOT NULL DEFAULT '{}',
    picks         jsonb NOT NULL DEFAULT '[]',
    summary       text
);
CREATE TABLE opportunities (
    id           bigserial PRIMARY KEY,
    computed_at  timestamptz NOT NULL DEFAULT now(),
    kind         text NOT NULL,    -- rising_app | tag_momentum | tag_combo | niche_gap | publisher_focus
    key          text NOT NULL,
    title        text NOT NULL,
    score        real NOT NULL,
    evidence     jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX opportunities_latest ON opportunities (computed_at DESC, kind, score DESC);

-- ------------------------------------------------------------------ operations
CREATE TABLE job_runs (
    id           bigserial PRIMARY KEY,
    job          text NOT NULL,
    trigger      text NOT NULL DEFAULT 'schedule',
    started_at   timestamptz NOT NULL DEFAULT now(),
    finished_at  timestamptz,
    status       text NOT NULL DEFAULT 'running',   -- running | ok | partial | failed | skipped
    stats        jsonb NOT NULL DEFAULT '{}',
    error        text
);
CREATE INDEX job_runs_job ON job_runs (job, started_at DESC);

CREATE TABLE source_health (
    source                text PRIMARY KEY,
    last_ok_at            timestamptz,
    last_error_at         timestamptz,
    last_error            text,
    consecutive_failures  int NOT NULL DEFAULT 0,
    requests_day          date,
    requests_today        int NOT NULL DEFAULT 0,
    blocked_by_robots     int NOT NULL DEFAULT 0
);

CREATE TABLE kv (
    key         text PRIMARY KEY,
    value       jsonb NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now()
);
