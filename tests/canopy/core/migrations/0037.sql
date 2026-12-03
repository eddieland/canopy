-- sha256 of 0037_follow_up_fates.sql: 8e61168bcca7252a06488ee66a306da7641daa99acfd7df48676b498244c0df0

-- Creates no table, so seeds no row; a follow-up read labeled and closed shows the columns are taken.
UPDATE follow_ups
SET labeled_at = '2026-10-20T09:00:00.000Z', closed_at = '2026-10-22T09:00:00.000Z', closed_as = 'declined'
WHERE key = (SELECT min(key) FROM follow_ups);
