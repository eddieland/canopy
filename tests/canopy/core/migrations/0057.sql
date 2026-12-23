-- sha256 of 0057_overseer_waits.sql: 9dd63ffa29ca4f4191eb15fce1bf5d38ea8f585756e66b87c2d70caf8e3f96b1

-- A ticket the overseer waited on in the latest tick, and the digest of what it was shown of it.
INSERT INTO overseer_waits (ticket_key, tick_id, digest, decided_at)
VALUES (
    (SELECT min(key) FROM tickets),
    (SELECT max(id) FROM ticks),
    'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',
    '2026-12-23T05:00:00Z'
);
