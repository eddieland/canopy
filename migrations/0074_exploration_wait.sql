-- A legacy round may have asked a question, been answered, then lost a source before the next
-- round could start. 0073 also picked up that later, unrelated stop. Undo ambiguous restorations
-- in the same upgrade transaction, also for journals already through 0073. Leave quiet stops alone.
UPDATE explorations AS e
SET waiting_after = NULL
WHERE e.waiting_after IS NOT NULL
  AND EXISTS (
      SELECT 1 FROM exploration_rounds AS r
      WHERE r.exploration_id = e.id AND r.n = e.waiting_after AND r.outcome = 'stuck'
        AND (r.reply_message_id IS NOT NULL OR e.status != 'stuck'
          OR e.status_reason IS NOT ('round ' || r.n || ' asks you a question')
          OR EXISTS (SELECT 1 FROM exploration_changes WHERE exploration_id = e.id AND after_round >= r.n)
          OR EXISTS (SELECT 1 FROM exploration_sources WHERE exploration_id = e.id AND after_round >= r.n)
          OR EXISTS (
              SELECT 1 FROM messages AS m
              WHERE m.subject_kind = 'exploration' AND m.subject_id = CAST(e.id AS TEXT)
                AND m.source = 'operator' AND m.at >= r.ended_at
          ))
  );
