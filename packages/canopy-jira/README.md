# canopy-jira

canopy's Jira programs. `canopy-connect-jira` (DESIGN §30) reads Jira Cloud's tickets and comments into canopy's
journal, and writes nothing to Jira. `canopy-post-jira` (§29, §46) posts one comment on a ticket, and writes nothing
else. canopy runs each as a command, a `tracker` source's, and never imports it, so the harness holds no token and
opens no connection (TRUST_MODEL T2, D003).

They are installed beside canopy: `uv tool install` puts them on `PATH`.

## Setup

1. Make an API token for your Atlassian account (Account settings, Security, API tokens).

2. Put your email and the token in a file of your own that nobody else can read, one line `EMAIL:API_TOKEN`:

   ```sh
   mkdir -p "${XDG_CONFIG_HOME:-$HOME/.config}/canopy"
   install -m 600 /dev/null "${XDG_CONFIG_HOME:-$HOME/.config}/canopy/jira-credentials"
   $EDITOR "${XDG_CONFIG_HOME:-$HOME/.config}/canopy/jira-credentials"
   ```

   The default is `$XDG_CONFIG_HOME/canopy/jira-credentials`; `--credentials-file` names another. A file that is not
   a regular file of yours, or that group or others can read, is refused. The credentials are never read from argv,
   the environment, or canopy's config.

3. Name the source in `~/.config/canopy/config.toml`, with the one site the credentials are sent to:

   ```toml
   [connect.sources.jira]
   kind = "tracker"
   cmd = "canopy-connect-jira --site acme.atlassian.net"
   ```

4. Run `canopy tick --dry-run`, and check that `canopy status` names the source with an `ok` run.

## Posting

Optional. A `post_cmd` on the source lets canopy comment on a ticket as you, with the same credentials file:

```toml
[connect.sources.jira]
kind = "tracker"
cmd = "canopy-connect-jira --site acme.atlassian.net"
post_cmd = "canopy-post-jira --site acme.atlassian.net"
```

It changes two things:

- Under `trust.review_replies = "approve"`, the default, a public ticket's worker drafts its ticket comment for you
  to approve instead of posting it itself, and canopy posts what you approve.
- With `trust.done_comment = true`, canopy comments once on a public ticket it marks done, when it saw each of its
  PRs merged (DESIGN §46). It never moves the ticket.

On stdin, one JSON object: `{"ticket": "PROJ-1", "body": TEXT}`, canopy's done comment, or
`{"issue": URL, "ticket": "PROJ-1", "body": TEXT}`, a ticket's draft, whose URL must be that ticket's page at the
site, `https://acme.atlassian.net/browse/PROJ-1`. The text is posted as it is, in plain paragraphs, each `https://`
URL a link to itself; Markdown is not rendered.

On stdout, a `comment` line with the new comment's id and URL, then an `end` line: `"submitted": true` once Jira has
the comment, `"submitted": false` when nothing was posted. No `end` line means the outcome is unknown, as when Jira's
reply broke off: the comment may be there, and it is not sent again.

Exit codes: 0 posted; 1 Jira refused, or the outcome is unknown; 2 the site, the credentials file, or stdin is not
usable, and nothing was posted.

An API token carries your whole account, so the token does not limit the poster to comments; the program does. The
comment is the only request it makes.

## Contract

The reader's. On stdin, one JSON object naming what to observe, each key optional: `query`, in JQL, and `tickets`,
each `{"key": "PROJ-1", "comments_since": TIME}`.

On stdout, one JSON line per observation, in the shapes [DESIGN §30](../../docs/design/CONNECTORS.md) gives:

- for each ticket asked for and read whole, its `ticket` line, with each label and when it was last added, then a
  `comment` line for each comment at or after its `comments_since`, or for every comment without one;
- for each open ticket the query returned, read to its last page, its `ticket` line;
- for each ticket one of those is blocked by, its `ticket` line;
- last, an `end` line naming the tickets read whole and, when the query was read to its last page, the open tickets it
  returned, in its order.

A ticket that could not be read whole prints only its error on stderr, so a cut-off read never looks like a ticket with
no comments.

Exit codes: 0 everything was read; 1 something was not, as the `end` line says; 2 the site, the credentials file, or
stdin is not usable, and nothing was read.
