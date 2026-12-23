-- What the overseer was shown of each ticket it last waited on, as a digest, so a later tick can tell whether anything
-- has changed on the ticket since (issue #2709). One row per ticket: the latest live tick that closed `ok` and in which
-- the overseer recorded `wait` on it, and no dispatch or refusal, writes it, and one in which it recorded anything else
-- drops it.
CREATE TABLE overseer_waits (
    ticket_key  TEXT PRIMARY KEY REFERENCES tickets(key),
    tick_id     INTEGER NOT NULL REFERENCES ticks(id),
    digest      TEXT NOT NULL,
    decided_at  TEXT NOT NULL
);
