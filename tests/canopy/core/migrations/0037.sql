-- sha256 of 0037_follow_up_fates.sql: 8650e4df3f3fed7692f285f91db611ae7cc76cc4cd8f40140c50061148ec9347

-- Creates no table, so seeds no row; a follow-up read labeled and closed, and asked for, shows the columns are taken.
UPDATE follow_ups
SET labeled_at = '2026-10-20T09:00:00.000Z', closed_at = '2026-10-22T09:00:00.000Z', closed_as = 'declined',
    asked_at = '2026-10-22T08:00:00.000Z', misses = 1
WHERE key = (SELECT min(key) FROM follow_ups);
