-- The settings each tick ran under (DESIGN §11), once per digest, so a query dates a setting's change rather than a
-- reader inferring it from how runs were spaced. `settings` is JSON, each key under its section as the files spell it:
-- what `canopy config show` lists, each number, switch, and choice, each chore's too, and the trusted reviewers, with
-- the model each role and chore asks for. Text, commands, and paths are left out, since they may carry a host or a
-- token. `digest` is the sha256 of `settings`, in hex. Written by the first tick that carries a digest, and never
-- changed: the settings are their digest's. Never removed (§26), as the ticks that name it are not.
CREATE TABLE effective_configs (
    digest       TEXT PRIMARY KEY,
    settings     TEXT NOT NULL,
    recorded_at  TEXT NOT NULL
);

-- The effective config's digest each tick ran under. NULL on every tick from before canopy recorded it.
ALTER TABLE ticks ADD COLUMN config_digest TEXT REFERENCES effective_configs(digest);
