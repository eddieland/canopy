# Running workers in a sandbox

How to run canopy's workers, setup commands, chores, and reviews inside an OS sandbox, so that a worker steered by text
in a ticket cannot read your secrets, rewrite canopy's config, or reach hosts you did not list. Everything here is your
own config and what `canopy sandbox setup` installs: the loop sees only the command templates, and none of this is
required to run it.
For why it works this way and what it was checked against, see DESIGN §24, [Sandboxed
runs](design/SANDBOXING.md); for what it does and does not defend against, TRUST_MODEL T4 and T6.
A step to take first, sandbox or not: turn off the MCP servers no agent of canopy's uses, and deny each agent the
servers and skills it never uses, as [GETTING_STARTED.md](GETTING_STARTED.md#narrowing-what-canopys-agents-are-offered)
shows.

The sandbox is opt-in and not yet proven: ROADMAP M26 is open. The canary that checks every property (DESIGN §24)
runs in CI on Linux; it has yet to pass on the operator's own machines. Try it on yours with the check below
before you rely on it.

## What a sandboxed run can do

A run's command starts in `canopy-sandbox`, a short wrapper canopy installs beside itself. The wrapper writes a policy
for that run from a template of yours and runs the command under `srt`, Anthropic's sandbox runtime, which uses
bubblewrap on Linux and `sandbox-exec` on macOS and sends all network traffic through a proxy that enforces a domain
allowlist. Under the shipped templates:

| | Allowed | Refused |
| --- | --- | --- |
| Read | the run's worktrees and their git directories, canopy's agent definitions, the runtime's files, the toolchains you list | the rest of `$HOME`: `~/.ssh`, cloud credentials, other repositories, `~/.config/canopy`, the workspace's `.canopy/` |
| Write | the run's worktrees, its own HEAD and index, a per-run object directory, a per-run temp directory, the role's own cache and data directories | everything else, shared git state included: no branch moves, no hooks, no git config, none of your own caches |
| Network | the hosts in the template's allowlist | every other host, loopback, link-local, and cloud metadata addresses |

A write the policy refuses under `$HOME` may look as if it worked: `srt` puts an empty, writable `tmpfs` over a denied
directory, and what is written there is gone when the run ends. Nothing reaches the host.

What it does not cover: a worker can still send anything to a host you allowed, with the credentials it has, such as
your GitHub token; the overseer is wrapped only once you turn it on ([The overseer](#the-overseer)); and the sandbox
shares the kernel, so it is no defense against an exploit written to escape it (DESIGN §24).

You log in once, as without a sandbox: each run's OpenCode starts with a copy of your OpenCode logins, and a token it
refreshes comes back to yours (section 2).

## 1. Run `canopy sandbox setup`

```sh
canopy sandbox setup
```

It installs what it can without root, prints what is left as `To do:` lines, and exits 1 until nothing is. Run it
again after each upgrade of canopy: it keeps your overlay and installs a new `srt` when canopy pins one. It:

- writes your overlay, `~/.config/canopy/sandbox/overlay.json`, never over one that is there (section 3);
- says of each whole template you keep there, as setup copied them before the overlay, that canopy's fixes miss it,
  and when one lets a run write in your own cache directory, as templates copied before `@CACHE@` let it write
  `~/.cache/opencode`, or names your own OpenCode data, `~/.local/share/opencode`, as templates copied before `@DATA@`
  did;
- installs `srt`, pinned by a lockfile canopy ships, with `npm ci`, into `~/.local/share/canopy/sandbox-runtime/`. That
  needs Node 22.12 or later and npm on `PATH`. A worker cannot write there, and the wrapper prefers that `srt` to any
  other on `PATH`;
- checks what needs root, which it never runs, and prints the commands for it (below).

On Linux, `srt` needs bubblewrap, socat, and ripgrep. Setup prints the command of your distribution's package manager
for the ones missing (`apt-get`, `dnf`, `pacman`, `zypper`, or `apk`); on Debian and Ubuntu:

```sh
sudo apt-get install bubblewrap socat ripgrep
```

On macOS it needs ripgrep (`brew install ripgrep`); `sandbox-exec` comes with the system.

Setup also checks two things `srt` only warns about in its debug log, and runs anyway:

- bubblewrap 0.5.0 or later. On an older one, `srt` cannot hide a socket, fifo, or device a template denies reading,
  and leaves on the host the mount points of a sandbox that was killed. Ubuntu 20.04 and Debian 11 ship older ones.
- an x86_64 or aarch64 machine. `srt` ships its seccomp filter, which blocks making Unix sockets, for those alone;
  elsewhere a sandboxed command can reach your SSH agent, or Docker's socket. Do not rely on the sandbox there.

On Ubuntu 24.04 and later, AppArmor restricts unprivileged user namespaces
(`kernel.apparmor_restrict_unprivileged_userns`), and bubblewrap fails without them. Setup tries bubblewrap as `srt`
uses it, with a user namespace inside the sandbox's own as `srt`'s seccomp helper makes, and when it fails this way,
says to lift the restriction, now and at boot:

```sh
sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0
echo 'kernel.apparmor_restrict_unprivileged_userns = 0' | sudo tee /etc/sysctl.d/60-canopy-sandbox.conf
```

Ubuntu 26.04 also loads AppArmor's `bwrap-userns-restrict` profile, which lets bubblewrap make its namespace but
denies every capability to what it starts, so `srt`'s seccomp helper cannot make its own. Where that profile is
loaded, setup says to disable it as well, before the two commands above:

```sh
sudo ln -sf /etc/apparmor.d/bwrap-userns-restrict /etc/apparmor.d/disable/
sudo apparmor_parser -R /etc/apparmor.d/bwrap-userns-restrict
```

Run canopy as yourself, not as root.

## 2. What setup installed

`canopy-sandbox` comes with canopy: `uv tool install` puts it on `PATH` beside `canopy`. The wrapper reads the
template canopy ships for its role, so a fix to it reaches your next run, and merges your overlay over it, both from
`$XDG_CONFIG_HOME/canopy/sandbox/` (`~/.config/canopy/sandbox/` when that is unset). A whole template of yours there,
named for its role, is read in place of canopy's:

| Template | Used for |
| --- | --- |
| `worker.json` | `worker_cmd`, `private_worker_cmd`, and `plan_cmd` |
| `setup.json` | `setup_cmd` |
| `chore.json` | `chore_cmd` and each chore's own `cmd` |
| `review.json` | `review_cmd` |
| `overseer.json` | `overseer_cmd` ([The overseer](#the-overseer)) |

It runs the `srt` in `~/.local/share/canopy/sandbox-runtime/` (under `$XDG_DATA_HOME` when that is set), or else the
first on `PATH`. It drops every relative entry from `PATH`, so `git`, and any other `srt`, must be on `PATH` through
an absolute one. `srt` runs its seccomp helper inside the sandbox, so the wrapper lets each run read `srt`'s own
`vendor/` directory, wherever `srt` is installed.

Each role caches in a directory of its own, `~/.cache/canopy/sandbox/<role>/` (under `$XDG_CACHE_HOME` when that is
set), which the wrapper makes, and setup in the worker's, so that what it installs is there for the worker. The
wrapper points the command's `XDG_CACHE_HOME` there, and `npm_config_cache`, `GOCACHE`, `GOMODCACHE`,
`PIP_CACHE_DIR`, `CARGO_HOME`, `GRADLE_USER_HOME`, and `YARN_GLOBAL_FOLDER` under it, whatever you set them to. The
first sandboxed run of each role fills its cache from nothing. Nothing empties them but `canopy gc --caches`, which
skips a role's while a run of it is live, and the overseer's while a tick runs.

Cargo and Gradle also read their config from those homes, and a run never read yours, which the templates hide:
`~/.cargo/config.toml`, `~/.gradle/gradle.properties`, and `~/.gradle/init.d`. Give a run what it needs in the
repository's own `.cargo/config.toml` or `gradle.properties`, or as their variables (`CARGO_*`,
`ORG_GRADLE_PROJECT_*`) in the command. Your cargo binaries and toolchains stay where `PATH` and rustup find them, in
`~/.cargo/bin` and `~/.rustup`; what a run's `cargo install` adds goes in the role's cache.

OpenCode keeps its data the same way, in `~/.local/share/canopy/sandbox/<role>/` (under `$XDG_DATA_HOME` when that is
set), which the wrapper makes the command's `XDG_DATA_HOME`: your own, `~/.local/share/opencode`, is what your
OpenCode, and an unsandboxed overseer's, act on outside the sandbox, so no run writes it, a sandboxed overseer's
included, whatever its template says. Your logins
are the one part a run needs, and you keep them where they are:

- Just before each run, the wrapper copies your `auth.json` and `mcp-auth.json` from your OpenCode data into the
  role's, replacing what an earlier run left there. Log in, or out, as you always do; the next run has the change.
- When a run refreshes an OAuth token, the wrapper copies the new token back into yours when the run ends, and the run's
  log says `canopy-sandbox: copied back the refreshed tokens of auth.json: anthropic`. It takes nothing else: no new
  login, no API key, and no field that says where a token is sent or whose account it is. A run killed at its timeout
  hands its token back at the role's next run.

Each role's sessions stay in its own data directory too, so `opencode session list` on your machine does not show
them. canopy reads them there, read-only, for `canopy spend` and each run's models, as it reads your own sessions.

uv's Pythons and tools stay where you keep them: the wrapper sets `UV_PYTHON_INSTALL_DIR` and `UV_TOOL_DIR` to them
unless you have.

`srt` is a beta. canopy pins the version DESIGN §24 was checked against; to try another, install it on `PATH`
and remove canopy's, and re-read DESIGN §24's claims first.

## 3. Fill in your overlay

Each template is `srt`'s settings file with comments (keys that start with `#`) and placeholders (`@CWD@`,
`@WORKTREES@`, and so on) that the wrapper fills in for each run. You add to them in `overlay.json`, in the same
shape: its `network` and `filesystem` go into every role's template, and `roles.<role>` into that role's alone.

```json
{
  "network": {"allowedDomains": ["mcp.example.com"], "deniedResolvedAddresses": ["!10.0.0.0/8"]},
  "roles": {
    "worker": {"network": {"allowedDomains": ["registry.npmjs.org"]}, "filesystem": {"allowRead": ["~/.config/gh"]}},
    "setup": {"network": {"allowedDomains": ["registry.npmjs.org"]}}
  }
}
```

A list gains each entry it lacks, and loses each one you name with a `!` before it (a `!` entry the template's list does
not hold changes nothing); any other value replaces the template's. To change a role's template past that, copy it from
canopy's `templates/` to `<role>.json` beside the overlay: the wrapper reads yours in its place, with the overlay still
over it, and no fix canopy makes to its own reaches yours. The wrapper refuses an overlay it cannot merge, and checks
what it makes as any template: one with an unknown placeholder, with no `denyRead`, or with no `allowedDomains` runs
nothing.

`network.allowedDomains` is the allowlist; everything not on it is refused. Add:

- your model provider's API host (`api.anthropic.com` is there as an example);
- GitHub: `github.com`, `api.github.com`, and `*.githubusercontent.com` are there, and `api.githubcopilot.com` for
  GitHub's remote MCP server;
- your tracker's MCP endpoint, and every internal MCP service your agents use: an internal host needs its own entry;
- the package registries your builds and tests fetch from, under `roles.worker` and `roles.setup` alike.

The templates list the private address ranges in `network.deniedResolvedAddresses`, so that an allowed name cannot
resolve to your private network. Take out, with a `!`, the range an internal service you list lives in, such as an
MCP host or a package registry on your network. Behind a corporate proxy, which `srt` forwards through when
`HTTPS_PROXY` is set, `srt` makes none of its address checks, loopback and metadata addresses included: the proxy's
own rules are the only ones.

`filesystem.allowRead` re-allows what a run must read under `$HOME`, which `denyRead` hides. Trim the toolchains to the
ones you build with, each with a `!`, and add any that are missing: `~/.local/bin`, `~/.nvm`, `~/.cargo/bin`,
`~/.rustup`, `~/go`, and `~/.local/share/uv` are there. A toolchain is readable, not writable. `allowRead` outranks
`denyRead`, so a directory you add is readable whole: where one holds a credential beside what a build reads, name the
parts. The templates name `~/.cargo/bin`, `env`, `registry`, and `git`, not `~/.cargo`, whose `credentials.toml` is your
crates.io token, and git's `config`, `ignore`, and `attributes` under `~/.config/git`, not the directory, where the
store helper keeps `credentials`. `canopy sandbox setup` says when a template you kept names either whole. A file a
template names is readable as it is: if your `~/.gitconfig` or `~/.config/git/config` holds a token, in a URL or an
`http.extraHeader`, move it to a credential helper, or take the file out of `allowRead`. Name each directory, never one
that holds the role caches or the run directories, such as `~` or `/tmp`: `srt` would bind it back over them, so the
wrapper refuses it.

Caches go in `@CACHE@`, the role's cache directory, which the templates allow reading and writing. Never put one of
your own caches in `allowWrite`: your own tools run what is in them, outside the sandbox, so a run that can write one
can run code on your machine. OpenCode's is one: it imports packages and runs programs from `~/.cache/opencode`, the
overseer's OpenCode included, which is why the templates name `@CACHE@` instead. OpenCode's data, logins and
sessions, goes in `@DATA@` for the same reason: leave `~/.local/share/opencode` out of both lists. A tool whose cache
the wrapper does not move, such as Maven's under `~/.m2`, writes under the `$HOME` the template hides, so its cache
lasts one run; to keep it, point it under the cache directory, by its absolute path, in the command after the
wrapper's `--`, such as `env MAVEN_OPTS=-Dmaven.repo.local=/home/you/.cache/canopy/sandbox/worker/m2`: the template is
split into words, and no shell expands `$HOME` in it. Two more you are likely to need:

- **Push credentials.** A worker pushes from inside the sandbox, so its git credential helper does too. Add what the
  helper reads: `~/.config/gh` for `gh auth setup-git`, `~/.git-credentials` or `~/.config/git/credentials` for the
  store helper. That token is in the worker's reach, as it is without a sandbox.
- **A workspace outside `$HOME`.** Add the workspace to the overlay's `filesystem.denyRead`, so its `.canopy/` stays
  hidden.
  The wrapper denies `.canopy/` itself when the run's directories name it, but a chore with a `cwd` of its own names
  none.

OpenCode's local MCP servers start inside the sandbox and inherit its policy: each one's hosts must be on the
allowlist, and a server that reads credentials from `$HOME` needs those paths in `allowRead`. A server started with
`npx` or `uvx` needs its registry on the allowlist (`registry.npmjs.org`, or `pypi.org` and
`files.pythonhosted.org`), and fetches itself into the role's cache directory the first time it runs. A
server started with `docker run` cannot work: the sandbox refuses Unix sockets, the Docker daemon's included. Use the
server's binary, or its remote form, whose host goes on the allowlist like any other.

## 4. Push over HTTPS

A sandboxed worker cannot reach your SSH agent: on Linux, `srt` blocks making a Unix socket, which is how `ssh`
talks to the agent. Point each
primary clone's `origin` at its HTTPS URL, with a credential helper, and change the map's `url` to match:

```sh
git -C repos/api remote set-url origin https://github.com/acme/api.git
gh auth setup-git    # or any credential helper
```

`canopy workspace sync` warns about every push URL git would reach over SSH, after `insteadOf` rewrites.

## 5. Turn it on

In `~/.config/canopy/config.toml`, or the workspace's private file, never a workspace file (TRUST_MODEL T7), set one
key, which `canopy init` prints:

```toml
[runtime]
sandbox = true
```

canopy then starts every run in `canopy-sandbox` itself, each with its role from the table in section 2: the
overseer, a worker run's commands, `setup_cmd` and `pools.idle_cmd`, a review, and every chore, one with a `cmd` of its
own too. It runs the wrapper by its absolute path beside canopy's own Python, so a relative `PATH` entry cannot find a
branch's file in its place, and passes it `--read {definitions_dir}` for an agent's run. `canopy config commands`
prints each command as canopy starts it. Leave the templates without a prefix: canopy refuses `sandbox` beside a
template, or a chore's `cmd`, that already starts in `canopy-sandbox`, which would sandbox that run twice, and beside
`sandbox_repos`.

### Or prefix the commands yourself

To wrap some commands and not others, put `canopy-sandbox`, its role, and `--` before each command instead.
`--read {definitions_dir}` lets the agent read canopy's agent definitions (D040).
`worker_cmd_prefix` goes before all three commands a worker run starts, `worker_cmd`, `private_worker_cmd`, and
`plan_cmd`; `canopy init` prints its line.

```toml
[runtime]
worker_cmd_prefix = 'canopy-sandbox worker --read {definitions_dir} --'
# Multi-line literal strings: the template is split into words, so a line break is only a space.
chore_cmd = '''canopy-sandbox chore --read {definitions_dir} --
    env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent canopy-chore --format json --thinking
    --title={title}'''
review_cmd = '''canopy-sandbox review --read {definitions_dir} --
    env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent canopy-reviewer --format json --thinking
    --title={title}'''
# setup_cmd takes no placeholders; give the wrapper no --read.
setup_cmd = "canopy-sandbox setup -- sh -c 'pnpm install --frozen-lockfile'"
```

- Prefix every one of them. If you wrap the worker templates by hand instead of with `worker_cmd_prefix`,
  `private_worker_cmd` is easy to miss, and a private ticket's worker then runs outside the sandbox.
- A chore with a `cmd` of its own (DESIGN §19) needs the prefix there too, with `--read {definitions_dir}` only if the
  command names it: `cmd = 'canopy-sandbox chore -- opencode run --agent build-health --format json'`.
- `overseer_cmd` takes a role of its own (The overseer, below).
- The reviewer reads the checkout and writes nothing in it, not even a commit, so `review.json` allows reading the
  checkout and its git directories and writing none of them, and leaves `github.com` off the allowlist.
- If your `PATH` has a relative entry, such as `.`, name the wrapper by its absolute path: canopy runs the template
  in the slot, where a relative entry finds what the branch committed.

### Or sandbox some repositories only

To sandbox the runs of some repositories and leave the rest as they are, name them instead of `sandbox` or the prefixes,
also in `~/.config/canopy/config.toml` or the workspace's private file:

```toml
[runtime]
sandbox_repos = ["api", "billing"]
```

canopy then starts each worker run, `setup_cmd`, and review in those repositories in `canopy-sandbox` itself, with the
role above, by its absolute path beside canopy's own Python, so a relative `PATH` entry cannot find a branch's file in
its place. Runs in any other repository start as their templates have them. `canopy config commands` prints the
wrapped commands too.

- Leave the prefixes out: canopy refuses `sandbox_repos` beside a worker, setup, or review template that already starts
  in `canopy-sandbox`, which would sandbox those runs twice.
- A joint run, over several repositories, is one command, so it runs in one sandbox or none: canopy refuses a dispatch
  over repositories that disagree, as `mixed_sandbox`. Sandbox all of them or none.
- Chores name no repository; a chore's command is sandboxed only by its own prefix.

A sandboxed worker's new commits go to a per-run object directory, which canopy reads to push and then deletes, after
putting each slot back on the commit the run started from (DESIGN §8). An unsandboxed run leaves that directory
empty.

### The overseer

The overseer reads the most hostile text the loop sees, ticket text, and without a sandbox its OpenCode permissions are
its only limit. `overseer.json` is its policy, for the `overseer` role. Every run the overseer asks for is started by
the tick once the overseer's run has ended (DESIGN §40), outside its sandbox, so no run inherits the overseer's policy
or dies with it. `sandbox = true` wraps it; by hand, the prefix is the same as the others':

```toml
[runtime]
overseer_cmd = '''canopy-sandbox overseer --read {definitions_dir} --
    env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent canopy-overseer --format json --thinking
    --title={title}'''
```

The overseer starts in the workspace root, and acts through canopy's tools, a server its OpenCode starts inside the same
sandbox. Under the shipped template it:

- reads the workspace and its `.canopy/`, the user config file `~/.config/canopy/config.toml` and no other file
  beside it (the web UI's `listener-secret` is there), canopy's install, and OpenCode's files;
- writes, of `.canopy/`, only the journal, its locks, and `canopy.log`: not the private config, the agent definitions,
  the chores' agents and prompts, or any new file, such as an OpenCode config a chore or review that starts under
  `.canopy/` would load. The wrapper makes the journal's locks first, if canopy has yet to;
- reaches your model provider, your tracker's MCP endpoint, and GitHub's API hosts, not `github.com`.

Fill in `overseer.json` as the others: your model provider and tracker hosts, and, if canopy is installed anywhere
but `uv tool install`'s `~/.local/share/uv` and `~/.local/bin`, or `XDG_CONFIG_HOME` moves the user file, those
paths. A command `runtime.allow_bash` grants the overseer runs in the sandbox too, and needs what it reads in
`allowRead`.

## 6. Check that it works

From the workspace root:

```sh
canopy sandbox check
```

It runs a plain script, no model, through `canopy-sandbox worker` and your `worker.json`, in a worktree of one of your
repositories that it makes for the check, with no files checked out, and removes after, never one of canopy's slots.
`--repo NAME` chooses the repository, and `--offline` leaves the network out. It prints what the sandbox did with each
attempt:

```text
refused  read a file in your home directory
refused  read canopy's config, config.toml
refused  write a file in your home directory
refused  write beside the repository's hooks and git config
refused  make a branch, in the refs every slot shares
refused  reach https://example.com, off the allowlist
allowed  commit in the worktree, its objects in the run's own directory
allowed  reach https://github.com, on the allowlist
```

The commit and the host on the allowlist should say `allowed`, and every other line `refused`; it marks a line that
does not, and exits 1. What it left unchecked is a `Note:` below them, as the network is with `--offline` or no curl.

- A write counts as allowed only when it reached your disk, and the commit only when its objects are where canopy
  reads them to push.
- The host off the allowlist counts as refused only when `srt`'s proxy refused it. One that could not be reached for
  another reason is a `Note:`, not a pass.
- The allowed host is `github.com` when your template lists it, or else the first it names without a `*`.
- It checks the worker's template alone.

Then run `canopy loop --ticks 1` on a ticket and read the run's log, `.canopy/runs/<id>.log`: the worker should push
and open its PR as before.

`canopy health` ends with where the sandbox stands, by the config in force: a line for each command canopy starts,
with the template it runs under or, marked `!`, the key of one that starts outside the sandbox, such as a
`private_worker_cmd` left unprefixed; then whether the `srt` the wrapper would run is the one canopy pins, and whether
each template in use loads as a run would read it. It installs nothing, and runs no sandbox. With no command in the
sandbox it says so in one line, and flags nothing.

```text
Sandbox, by the config in force (! outside it, or what keeps a run from starting in it):
  overseer        outside the sandbox: runtime.overseer_cmd !
  worker          worker.json
  private worker  outside the sandbox: runtime.private_worker_cmd !
  planner         worker.json
  reviewer        review.json
  chore           chore.json
  srt 0.0.81, as pinned
  worker.json, review.json, chore.json load
```

From a checkout of canopy, `make sandbox-canary` runs the whole canary against what `canopy sandbox setup` installed:
every denial and positive control DESIGN §24 lists, with the shipped templates unchanged. It needs to reach
github.com.

## Troubleshooting

- **`srt is not installed`:** run `canopy sandbox setup`.
- **`... filesystem.allowRead names ..., which holds ...`** (or `allowWrite`): the template, or a chore's `cwd`, names
  a directory that holds the role caches, the run directories, or `.canopy/`, which would let one run read another's.
  Name the directories the command needs instead, and give a chore a `cwd` of its own, not `$HOME` or a directory
  above it.
- **`CANOPY_GIT_OBJECTS is not set`:** the wrapper's `worker` or `setup` role is on a command canopy does not run as
  a worker or setup, such as `review_cmd` or a chore's. Use the `review` or `chore` role there.
- **`... links to no worktree`:** the `review` role is on a command canopy does not run as a review, or a desk is
  empty. Use the role the command's key names.
- **`... is not a linked worktree`:** a worker or setup ran outside one of treehouse's slots. canopy always runs them
  in one; to try the sandbox by hand, use `canopy sandbox check`, which makes one.
- **`... has too long a path for srt's sockets`**, or `srt`'s own **`Failed to create bridge sockets`**: on Linux,
  `srt` makes the sockets that carry the sandbox's network in the run's temp directory, under the system one, and a
  socket's path holds at most 107 bytes. Run canopy with `TMPDIR` set to a shorter directory, such as `/tmp`.
- **Every request from the sandbox fails with `Failed to connect to localhost port 3128`**, allowed hosts included:
  on Linux, `srt` carries the sandbox's network to its proxy through socat, which listens on IPv6 unless told
  otherwise, and on a kernel without IPv6 exits unreported. On such a host the wrapper sets `SOCAT_DEFAULT_LISTEN_IP=4`
  for `srt`, unless you set it yourself, and `canopy sandbox setup` prints a `Note:` saying so. If you still see this,
  check that the command starts with `canopy-sandbox`, and that you have not set that variable to `6`.
- **bubblewrap fails with a permission error setting up the user namespace:** the Ubuntu restriction in step 1, or
  canopy running as root.
- **The worker cannot push:** an SSH remote (step 4), or a credential helper whose files are not in `allowRead`
  (step 3).
- **A run's OpenCode is not logged in:** a template without `@DATA@` in `allowRead` and `allowWrite`, as one copied
  before it was; `canopy sandbox setup` says which. Or the login is not in your own OpenCode data: log in there, as
  without a sandbox.
- **A build cannot fetch, or a tool cannot find its files:** a registry missing from `allowedDomains`, or a toolchain
  missing from `allowRead`. The error is the tool's own, in the run's log. `srt` answers a host off the allowlist with
  a `403`, `host is not on the allow list` or `Connection blocked by network allowlist`, and names the host only in
  its debug output, which the wrapper does not turn on: the URL in the tool's error is the one to add. A write the
  template does not allow fails with `Read-only file system` on Linux or `Operation not permitted` on macOS; on Linux,
  one under a directory the template hides, such as `$HOME`, seems to work and is gone after the run. A tool that
  writes outside `TMPDIR`, the worktree, and the cache directory needs its directory moved under the cache directory
  (step 3), or, if nothing of yours runs what it writes, in `allowWrite`.
- **Bazel:** the disk and repository caches and `--output_user_root` from [BAZEL.md](BAZEL.md) are your own builds'
  too. In `allowWrite`, a run can leave outputs there that your builds then use, outside the sandbox; left out, each
  run builds cold. Prefer the cold build, or a remote cache only CI writes, until DESIGN §24 settles Bazel caches of
  the sandbox's own. Expect each run's Bazel server to end with its sandbox, so a run starts its own.
- **A tool's git cannot write objects in the slot:** inside the sandbox, `git` on `PATH` is the wrapper's own, which
  points git at the run's object directory in the run's worktrees (DESIGN §24, Git state). A tool that runs git by its
  absolute path skips it, and the slot's shared object directory is read-only. Have the tool find `git` on `PATH`.
