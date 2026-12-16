-- Why a worker filed each follow-up (DESIGN §18), as its result says: `piece` for a part of its own ticket's work, as
-- an approved split or an authorized reply asked, and `found` for work it came across outside the ticket. The worker's
-- claim, as the rest of its result is, and it authorizes nothing. NULL for every follow-up from before canopy asked.
ALTER TABLE follow_ups ADD COLUMN reason TEXT CHECK (reason IN ('piece', 'found'));
