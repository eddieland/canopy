-- The question stays in said. Its explanation is the model's data, never part of the status reason.
ALTER TABLE exploration_rounds ADD COLUMN decision_json TEXT;
-- Which round left a question waiting, or after which canopy stopped a repeat. Cleared on a status change.
ALTER TABLE explorations ADD COLUMN waiting_after INTEGER;
