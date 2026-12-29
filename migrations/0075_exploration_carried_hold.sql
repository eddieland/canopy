-- An unfinished round that relied on a previous test of its leader cannot extend automatic work.
ALTER TABLE exploration_rounds ADD COLUMN carried_hold INTEGER NOT NULL DEFAULT 0 CHECK (carried_hold IN (0, 1));

-- An early pause cannot reset the count of quiet attempts. Reopening it permits one follow-up.
ALTER TABLE exploration_rounds ADD COLUMN early_pause INTEGER NOT NULL DEFAULT 0 CHECK (early_pause IN (0, 1));
UPDATE exploration_rounds SET early_pause = 1
WHERE outcome IN ('unchanged', 'revised') AND (reply_message_id IS NOT NULL OR EXISTS (
    SELECT 1 FROM explorations AS e WHERE e.id = exploration_id AND e.waiting_after = n
));
