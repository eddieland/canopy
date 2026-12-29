-- The existing round id identifies the question in said. No new messages or inferred links.
ALTER TABLE exploration_rounds ADD COLUMN decision_json TEXT;
ALTER TABLE exploration_rounds ADD COLUMN reply_message_id INTEGER REFERENCES messages(id);
CREATE UNIQUE INDEX exploration_reply ON exploration_rounds(reply_message_id) WHERE reply_message_id IS NOT NULL;
ALTER TABLE explorations ADD COLUMN waiting_question_id INTEGER REFERENCES exploration_rounds(id);

-- Main recorded the reason for a wait, but no id on advice. A message and settlement can share a
-- timestamp in either order. Keep a real wait even then. Never turn a later source failure into a wait.
-- Where an open exploration has pending advice since that round began, ask for confirmation before
-- giving it to a round. Preserve the original advice and never guess which message answered the question.
UPDATE explorations AS e
SET status = 'stuck', waiting_question_id = r.id, status_reason = 'round ' || r.n || ' asks you a question'
FROM exploration_rounds AS r
WHERE r.exploration_id = e.id AND r.outcome = 'stuck' AND r.said IS NOT NULL
  AND r.n = (SELECT max(n) FROM exploration_rounds WHERE exploration_id = e.id)
  AND ((e.status = 'stuck' AND e.status_reason = 'round ' || r.n || ' asks you a question')
    OR (e.status = 'open' AND EXISTS (
        SELECT 1 FROM messages AS m
        WHERE m.subject_kind = 'exploration' AND m.subject_id = CAST(e.id AS TEXT)
          AND m.source = 'operator' AND m.id > coalesce(r.message_id, 0)
          AND NOT EXISTS (SELECT 1 FROM exploration_answers WHERE message_id = m.id)
    )));
