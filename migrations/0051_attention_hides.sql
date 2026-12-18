-- Tickets the operator hid from the attention list (`canopy hide KEY`, DESIGN §14): while a row holds, none of the
-- ticket's items is listed or notified, whatever raises them, and the loop works the ticket as before. `hidden_until`
-- is when the hide lapses, NULL for one that holds until `--undo`, which deletes the row; a lapsed one reads as none,
-- and hiding the ticket again replaces it. No agent canopy runs can add one.
CREATE TABLE attention_hides (
    ticket_key    TEXT PRIMARY KEY,
    hidden_at     TEXT NOT NULL,
    hidden_until  TEXT,
    channel       TEXT NOT NULL CHECK (channel IN ('cli', 'web'))
);
