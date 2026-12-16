-- Whether a plan's planner recommends splitting its work, and why, in a line (DESIGN §25): `none` or `recommended`,
-- from its result's `split`. NULL when the planner said neither, as for every plan from before canopy asked, or one
-- outside those, which drops alone; a planner's approval counts only with `none`. The reason is kept only with one.
ALTER TABLE plans ADD COLUMN split TEXT CHECK (split IN ('none', 'recommended'));
ALTER TABLE plans ADD COLUMN split_reason TEXT CHECK (split_reason IS NULL OR split IS NOT NULL);
