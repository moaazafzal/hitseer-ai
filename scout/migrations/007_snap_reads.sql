-- Unfinished reads of long Snapchat ad lists wait in kv, now one per advertiser name (snap_read:<name>) and in a smaller
-- form. The single one of the first version cannot be continued.
DELETE FROM kv WHERE key = 'snap_read';
