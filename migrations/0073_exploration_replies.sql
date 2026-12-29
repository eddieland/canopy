-- Link the question to the first piece of advice sent while it waited. No message is made by a round.
ALTER TABLE exploration_rounds ADD COLUMN reply_message_id INTEGER REFERENCES messages(id);

-- Carry over an outstanding question recorded before 0072. No change to status or schedule.
UPDATE explorations
SET waiting_after = (
    SELECT CASE WHEN outcome = 'stuck' AND said IS NOT NULL THEN n END
    FROM exploration_rounds
    WHERE exploration_id = explorations.id
    ORDER BY n DESC LIMIT 1
)
WHERE status = 'stuck' AND waiting_after IS NULL;
