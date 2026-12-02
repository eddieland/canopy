-- What each context at a PR's head says of itself (DESIGN §30): a commit status's description, or a check run's title,
-- as its writer set it, cut to one line. Untrusted text, shown to the operator beside a gate's state and never read by
-- the loop; NULL where the context set none, and for every row from before this migration until its PR is read again.
ALTER TABLE observed_checks ADD COLUMN description TEXT;
