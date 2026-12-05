-- Permanent public page of each ad (Meta Ad Library / TikTok Ad Library / Google Ads Transparency Center), shown
-- when the creative's media link has expired at the CDN. Filled by ads_import.
ALTER TABLE ad_creatives ADD COLUMN IF NOT EXISTS view_url text;
-- Never keep URLs that carry an access token (Meta's ad_snapshot_url did).
UPDATE ad_creatives SET landing_url = NULL WHERE landing_url ILIKE '%access_token=%';
UPDATE ad_creatives SET raw = raw - 'ad_snapshot_url' WHERE raw ? 'ad_snapshot_url';
