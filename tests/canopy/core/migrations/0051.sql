-- sha256 of 0051_attention_hides.sql: 6065aa0ca9f71b3ae44c62c4b01826ac9ede01609aa94feb771e446bd6681289

-- A ticket hidden from the attention list for a week.
INSERT INTO attention_hides (ticket_key, hidden_at, hidden_until, channel)
VALUES ('PROJ-1', '2026-12-17T12:00:00Z', '2026-12-24T12:00:00Z', 'cli');
