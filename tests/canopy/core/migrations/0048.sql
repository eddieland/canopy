-- sha256 of 0048_follow_up_reason.sql: 5d16fd4ae081e9b90a120295719c18379ce3c03163ac378f54c85e9bfdcdfff9

-- Creates no table, so seeds no row; a follow-up filed as a piece of its parent's work shows the column is taken.
UPDATE follow_ups SET reason = 'piece' WHERE key = (SELECT min(key) FROM follow_ups);
