-- The exact commit an overseer's review request was refused `reviewed` for. Older refusals have only their rationale.
ALTER TABLE decisions ADD COLUMN review_head TEXT;

CREATE INDEX decisions_review_refusal ON decisions(pr, review_head, id DESC) WHERE review_head IS NOT NULL;
