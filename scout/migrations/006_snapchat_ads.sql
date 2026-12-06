-- Snapchat's public Ads Gallery (job snap_ads). One row per video or picture and game: the same one often runs in many
-- ads, so views, countries and dates cover all of them.
ALTER TABLE ad_creatives
    ADD COLUMN status            text,     -- active (not paused by the advertiser) | stopped; null: the source does not say
    ADD COLUMN impressions       bigint,   -- times shown, as the source reports it (Snapchat: EU and Turkey)
    ADD COLUMN impressions_gain  bigint,   -- of them added since gain_since, the day of the check before
    ADD COLUMN gain_since        date,
    ADD COLUMN ads               integer,  -- ads that use this video or picture
    ADD COLUMN playable_url      text,     -- page of the playable shown with the ad
    ADD COLUMN found_at          timestamptz NOT NULL DEFAULT now();  -- first import; fetched_at moves with every refresh
UPDATE ad_creatives SET found_at = fetched_at;
CREATE INDEX ad_creatives_views ON ad_creatives (impressions DESC NULLS LAST);

-- Which advertiser names were searched in an ad library, when, and what came back: a game without ads can then say
-- what was checked instead of looking as if it runs none.
CREATE TABLE ad_searches (
    source      text NOT NULL,             -- snap_api
    term        text NOT NULL,             -- words of the paying advertiser's name, lower case
    checked_at  timestamptz NOT NULL DEFAULT now(),
    next_check  timestamptz NOT NULL,
    found       integer NOT NULL,          -- ads read
    matched     integer NOT NULL,          -- of them for tracked games
    complete    boolean NOT NULL,          -- false: more ads exist than were read
    error       text,
    PRIMARY KEY (source, term)
);

-- An ad names both store versions of its game, and a game page shows the ads of both. Versions whose ids differ only in
-- upper and lower case (com.TornadoBear.WayOfKings / com.TornadoBear.WayofKings) were never joined: 15 games on 2026-12-06.
CREATE INDEX apps_bundle_lower ON apps (lower(bundle_id)) WHERE platform = 'ios';
CREATE INDEX apps_package_lower ON apps (lower(store_id)) WHERE platform = 'android';
UPDATE apps i SET counterpart_id = a.id FROM apps a
 WHERE i.platform = 'ios' AND a.platform = 'android' AND lower(i.bundle_id) = lower(a.store_id)
   AND i.counterpart_id IS NULL AND a.counterpart_id IS NULL;
UPDATE apps a SET counterpart_id = i.id FROM apps i
 WHERE i.platform = 'ios' AND a.platform = 'android' AND i.counterpart_id = a.id AND a.counterpart_id IS NULL;
