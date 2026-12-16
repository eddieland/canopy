-- The `runtime.worker_model_rules` rule that chose a worker run's model (DESIGN §13), named by the facts of the
-- approved plan it matches, as `steps_at_least=3, effort=large`: so spend and failures split by rule, and a ticket's
-- resumes keep the model its implement's rule chose. NULL when a ticket's override, `runtime.models`, or the runtime's
-- default chose, and for every run from before this migration.
ALTER TABLE runs ADD COLUMN model_rule TEXT;
