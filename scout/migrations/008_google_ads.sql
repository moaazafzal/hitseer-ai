-- Ads on Google by company (scout/sources/google_ads.py, job google_ads), from the files of Google's Ads Transparency
-- Center: ads about games shown in the EEA and Turkey in the last 12 months. Kept are companies that are one of our
-- studios, and others that advertise apps: several ads in the last 30 days, mostly videos, that reach Google Play.
CREATE TABLE google_advertisers (
    id           text PRIMARY KEY,       -- AR and 20 digits, as in the links to Google; the smallest of its accounts
    name         text NOT NULL,          -- as Google shows it
    legal_name   text,                   -- only when it differs
    country      text,                   -- ISO2
    day          date NOT NULL,          -- of Google's data; the counts below look back from here
    ads          integer NOT NULL,       -- ads of the last 12 months about games and hobbies, as all counts below
    all_ads      integer NOT NULL,       -- and with those about other topics
    running      integer NOT NULL,       -- shown in the last 7 days
    month        integer NOT NULL,       -- shown in the last 30 days
    new          integer NOT NULL,       -- first shown in the last 30 days
    new_before   integer NOT NULL,       -- first shown in the 30 days before that
    views_min    bigint NOT NULL,        -- times shown until 90 days before `day`: Google gives a range per ad, these are the
    views_max    bigint,                 -- sums. null: no upper end (an ad with more than 10 million), 0: no ad has a number yet
    play_views   bigint NOT NULL,        -- at least so many of them in Google Play
    first_day    date NOT NULL,
    last_day     date NOT NULL,
    formats      jsonb NOT NULL,         -- {"video": 12, "image": 3} of the running ads, of all when none runs
    shown_on     jsonb NOT NULL,         -- {"play": 250000, "youtube": ...}: at least so often there
    countries    jsonb NOT NULL,         -- {"DE": 41, ...}: running ads per country
    months       jsonb NOT NULL,         -- {"2026-11": 35, ...}: ads by the month they started in
    top          jsonb NOT NULL,         -- the most shown and the newest ads
    accounts     jsonb NOT NULL,         -- [{"id", "name", "ads", "running"}]: a company may have several at Google
    history      jsonb NOT NULL DEFAULT '{}'   -- {"2026-12-07": 120, ...}: running ads at each weekly read
);
CREATE INDEX google_advertisers_running ON google_advertisers (running DESC);

-- Which studio accounts an advertiser is, by company name (google_ads.companies).
CREATE TABLE google_advertiser_studios (
    advertiser_id  text NOT NULL REFERENCES google_advertisers(id) ON DELETE CASCADE,
    developer_id   bigint NOT NULL REFERENCES developers(id) ON DELETE CASCADE,
    PRIMARY KEY (advertiser_id, developer_id)
);
CREATE INDEX google_advertiser_studios_dev ON google_advertiser_studios (developer_id);
