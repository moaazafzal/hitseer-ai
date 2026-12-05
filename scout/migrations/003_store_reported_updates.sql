-- Store-reported updates for games first seen before 2026-12-05 evening: the store's own date and version of the
-- current release, when it came out at least a day after the first release and within the last 30 days. The previous
-- version is unknown (first_seen = true). New games get the same event at ingest (ingest._store_reported_update).
INSERT INTO app_events(app_id, kind, occurred_at, old, new, source)
SELECT a.id, 'version_update', a.store_updated_at, NULL,
       jsonb_build_object('version', a.version, 'notes', left(coalesce(a.release_notes, ''), 4000), 'first_seen', true),
       CASE a.platform WHEN 'ios' THEN 'itunes_lookup' WHEN 'android' THEN 'play_details' ELSE 'steam_appdetails' END
FROM apps a
WHERE a.detail_fetched_at IS NOT NULL AND a.version IS NOT NULL
  AND a.store_updated_at >= now() - interval '30 days'
  AND a.released_at IS NOT NULL AND a.store_updated_at - a.released_at >= interval '1 day'
  AND NOT EXISTS (SELECT 1 FROM app_events e WHERE e.app_id = a.id AND e.kind = 'version_update');
