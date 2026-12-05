-- app_ads_overlap evidence stored its sample of shared ad accounts in set order, which changes between runs, so
-- every publishers run added another row for the same studio (302 rows for 64 studio/publisher pairs on
-- 2026-12-05). Links are unaffected: resolve() never removes a link, and the next publishers run writes one row
-- per pair again, now with a sorted sample.
DELETE FROM publisher_evidence WHERE kind = 'app_ads_overlap';
