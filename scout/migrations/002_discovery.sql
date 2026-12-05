-- Crawl frontier for discovery (Play similar/related links, cross-store bundle ids, Steam catalog).
CREATE TABLE discovery_queue (
    platform     text NOT NULL,
    store_id     text NOT NULL,
    source       text NOT NULL,          -- related | category | games_home | dev_page | ios_bundle | apple_similar | steam_catalog
    priority     smallint NOT NULL DEFAULT 5,
    added_at     timestamptz NOT NULL DEFAULT now(),
    attempts     smallint NOT NULL DEFAULT 0,
    last_try_at  timestamptz,
    outcome      text,                   -- game | not_game | not_found | error
    PRIMARY KEY (platform, store_id)
);
CREATE INDEX discovery_queue_next ON discovery_queue (platform, outcome, priority, added_at);
