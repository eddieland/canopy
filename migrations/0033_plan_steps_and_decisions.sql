-- How many `### Step` and `### Decision` headings a plan has (DESIGN §25): the work as its planner divided it, and the
-- choices it left to the operator. Set on a measured row and NULL on one that could not be measured, as the table's
-- other measurements are; NULL too on a row measured before these columns, of a version before 3, which the report
-- does not read: the tick measures each plan again.
ALTER TABLE plan_metrics ADD COLUMN steps INTEGER CHECK (
    (problem IS NOT NULL AND steps IS NULL) OR (problem IS NULL AND coalesce(steps >= 0, version < 3))
);
ALTER TABLE plan_metrics ADD COLUMN decisions INTEGER CHECK (
    (problem IS NOT NULL AND decisions IS NULL) OR (problem IS NULL AND coalesce(decisions >= 0, version < 3))
);
