#!/bin/sh
# Install canopy the way README step 2 does, as a new user would, and run it end to end against the fakes (ROADMAP M5).
# Everything happens under a temporary HOME with its own uv tool and cache directories, so nothing from this checkout's
# virtual environment or the caller's home is visible. Needs uv, git, python3, and network access to the package index.
#
# Usage: tests/install-check.sh [SOURCE]
#   SOURCE is anything `uv tool install` accepts: this checkout by default, eddieland-canopy to check what README tells
#   people to run, or a wheel built for a release, with UV_FIND_LINKS naming the directory of the wheels it requires.
set -eu

repo=$(cd "$(dirname "$0")/.." && pwd)
source=${1:-$repo}
work=$(mktemp -d)
# canopy leaves its agents' snapshot unwritable (DESIGN §33), so write permission goes back before the removal.
trap 'chmod -R u+w "$work" 2>/dev/null; rm -rf "$work"' EXIT

export HOME="$work/home"
export XDG_CONFIG_HOME="$HOME/.config" XDG_DATA_HOME="$HOME/.local/share" XDG_CACHE_HOME="$HOME/.cache"
export UV_TOOL_DIR="$work/tools" UV_TOOL_BIN_DIR="$work/bin" UV_CACHE_DIR="$work/uv-cache"
export USER=installcheck
unset VIRTUAL_ENV CANOPY_TICK_ID
mkdir -p "$HOME"
# The environment uv tool installs canopy in, named for its distribution (D046).
tool_python="$UV_TOOL_DIR/eddieland-canopy/bin/python"

fail() {
    echo "install-check: $*" >&2
    exit 1
}

echo "install-check: uv tool install $source"
uv tool install --quiet "$source"

# The installed canopy first, then the fake treehouse and agent. The fakes are stdlib-only scripts.
export PATH="$UV_TOOL_BIN_DIR:$repo/tests/fakes:$PATH"
[ "$(command -v canopy)" = "$UV_TOOL_BIN_DIR/canopy" ] || fail "canopy on PATH is $(command -v canopy), not the install"

canopy --version
canopy --help >/dev/null
# The sinks canopy ships come with the same install (DESIGN §20).
for sink in canopy-notify-desktop canopy-notify-slack; do
    [ "$(command -v "$sink")" = "$UV_TOOL_BIN_DIR/$sink" ] || fail "$sink was not installed with canopy"
    # canopy's own --help succeeds too, so the usage line must name the sink: a command that runs canopy fails here.
    usage=$("$sink" --help </dev/null) || fail "$sink --help failed"
    echo "$usage" | grep -q "^Usage: $sink " || fail "$sink --help did not print the sink's usage"
done
# canopy's GitHub reader and poster too (DESIGN §29), its Jira connector and poster and its Slack connector (§30,
# M64), and its local artifact store (§38).
for program in canopy-connect-github canopy-post-github canopy-connect-jira canopy-post-jira canopy-connect-slack \
    canopy-artifacts; do
    [ "$(command -v "$program")" = "$UV_TOOL_BIN_DIR/$program" ] || fail "$program was not installed with canopy"
    usage=$("$program" --help </dev/null) || fail "$program --help failed"
    echo "$usage" | grep -q "^Usage: $program " || fail "$program --help did not print its usage"
done
# The sandbox wrapper too (DESIGN §24). It refuses to run without a role, naming itself.
[ "$(command -v canopy-sandbox)" = "$UV_TOOL_BIN_DIR/canopy-sandbox" ] || fail "canopy-sandbox was not installed"
status=0
usage=$(canopy-sandbox 2>&1 </dev/null) || status=$?
[ "$status" = 2 ] || fail "canopy-sandbox with no role exited $status, not 2"
echo "$usage" | grep -q "usage: canopy-sandbox " || fail "canopy-sandbox did not print its usage"
# Its templates and srt's lockfile ship in the package: setup copies the templates, and names the version it would
# install. With nothing but canopy on PATH, npm and bubblewrap are missing, so it exits 1 and installs nothing.
status=0
sandbox=$(PATH="$UV_TOOL_BIN_DIR" canopy sandbox setup) || status=$?
[ "$status" = 1 ] || fail "canopy sandbox setup exited $status with nothing to install srt with"
[ -s "$XDG_CONFIG_HOME/canopy/sandbox/worker.json" ] || fail "canopy sandbox setup did not copy the templates"
echo "$sandbox" | grep -q "npm is not on PATH, so srt [0-9.]* is not installed" || fail "canopy sandbox setup: $sandbox"
# Output is captured before grep, so a command that fails after printing the expected text still fails the check.
skill=$(canopy skill)
echo "$skill" | grep -qx 'name: canopy' || fail "canopy skill did not print the operator skill"
canopy skill --install >/dev/null || fail "canopy skill --install failed"
[ "$(cat "$HOME/.agents/skills/canopy/SKILL.md")" = "$skill" ] || fail "canopy skill --install did not save the skill"

# The journal's memory index needs SQLite built with FTS5 (DESIGN §28): every journal's migrations create it.
"$tool_python" -c '
import sqlite3
sqlite3.connect(":memory:").execute("CREATE VIRTUAL TABLE t USING fts5(x)")
' || fail "the installed Python's SQLite has no FTS5, which the journal's memory index needs"

# A workspace of one repository, cloned from a local origin as `canopy workspace add` clones any URL it is given.
origin="$work/project.git"
git init --quiet --bare "$origin"
seed="$work/seed"
git init --quiet "$seed"
git -C "$seed" -c user.name=install -c user.email=install@example.test commit --quiet --allow-empty -m initial
git -C "$seed" push --quiet "$origin" HEAD
workspace="$work/acme"
mkdir -p "$workspace"
cd "$workspace"
init=$(canopy init --provider github)
# init writes the workspace's private config, with the queue label and the tracker source to fill in, and no user
# config (DESIGN §12). Config requires a tracker source (§30), so it does not load until the operator names one.
private="$workspace/.canopy/config.toml"
grep -q '^labels = \["agent-ready-' "$private" || fail "canopy init did not write the label to $private"
grep -q '^# \[connect.sources.tracker\]$' "$private" || fail "canopy init did not write a tracker source to fill in"
echo "$init" | grep -q 'a tracker source is required' || fail "canopy init did not say a tracker source is needed"
config="$XDG_CONFIG_HOME/canopy/config.toml"
[ ! -e "$config" ] || fail "canopy init wrote the user config, $config"
# The fake connector as the tracker source, holding every ticket it is asked open and labeled with the queue label,
# and its query finding GH-1; and as the vcs source in place of canopy's GitHub reader, which reads no local origin.
label=$(sed -n 's/^labels = \["\(.*\)"\]$/\1/p' "$private")
cat >>"$private" <<TOML

[connect.sources.tracker]
kind = "tracker"
cmd = "connector tracker --labeled $label"

[connect.sources.vcs]
kind = "vcs"
cmd = "connector vcs"
TOML
export FAKE_CONNECTOR_STATE="$work/connector.json"
printf '{"tracker": {"query": ["GH-1"]}}\n' >"$FAKE_CONNECTOR_STATE"
canopy workspace add "project=$origin"
[ -d "$workspace/repos/project/.git" ] || fail "canopy workspace add did not clone the repository into the workspace"

# Point the runtime at the fake agent in the user config, which serves every workspace, keeping {definitions_dir} as
# the templates require. init writes no [runtime]: the defaults run OpenCode.
cat >>"$config" <<'TOML'

[runtime]
overseer_cmd = 'env OPENCODE_CONFIG_DIR={definitions_dir} agent --agent canopy-overseer --format json {prompt}'
worker_cmd = 'env OPENCODE_CONFIG_DIR={definitions_dir} agent --agent canopy-worker --format json {prompt}'
TOML

export FAKE_TREEHOUSE_STATE="$work/treehouse.json"
export FAKE_AGENT_RESULT="CANOPY_TICK_DONE"
# The overseer decides through its tool, as it does with no shell (DESIGN §27): the fake agent calls it through the
# server the tick names in its inline config, which runs the installed canopy.
decision='{"key": "GH-1", "action": "wait", "rationale": "install check"}'
export FAKE_AGENT_TOOLS="[[\"canopy_decide\", {\"decisions\": [$decision]}]]"
# The first tick records the query's GH-1, which the source reads on the next, so its overseer is given GH-1.
canopy tick --dry-run
canopy tick --dry-run
decisions=$(canopy decisions)
echo "$decisions" | grep -Eq 'GH-1 +wait +install check' || fail "the dry tick's decision was not recorded"
canopy status >/dev/null
found=$(canopy memory search cache)
echo "$found" | grep -q '^No memories found' || fail "canopy memory search did not search the index: $found"

# canopy runs each sink by the name in its cmd (DESIGN §20), as a child of its own process. The Slack sink has no
# webhook file and fails saying so; the desktop sink shows the test or fails in its own words. canopy run in a sink's
# place would reject the sink's arguments or print its own usage instead.
cat >>"$config" <<'TOML'

[notify.sinks.slack]
cmd = "canopy-notify-slack --webhook-file /nonexistent/slack-webhook"

[notify.sinks.desktop]
cmd = "canopy-notify-desktop"
TOML
sinks=$(canopy notify test) && fail "canopy notify test passed"
echo "$sinks" | grep -q '^slack: failed: exited 2: canopy-notify-slack: cannot read the webhook file' ||
    fail "canopy did not run canopy-notify-slack: $sinks"
echo "$sinks" | grep -Eq '^desktop: (delivered|failed: exited [12]: canopy-notify-desktop: )' ||
    fail "canopy did not run canopy-notify-desktop: $sinks"
sed -i.bak '/^\[notify\.sinks\./,$d' "$config"

# The web UI (DESIGN §22): the listener secret, then the loop serving the UI this install bundles. The wheel bundles it
# when npm was on PATH at build time.
secret=$(canopy secret 2>/dev/null)
[ "${#secret}" -ge 32 ] || fail "canopy secret printed no secret"
printf '\n[serve]\nport = 18765\n' >>"$private"
loop=$(canopy loop --dry-run --ticks 1)
echo "$loop" | grep -q 'web_ui="http://127.0.0.1:18765/' || fail "canopy loop did not serve the web UI"
if command -v npm >/dev/null; then
    if echo "$loop" | grep -q 'not built'; then fail "the web UI is not built into this install"; fi
fi

# The example chores ship in the wheel too: installing one copies its prompt and writes its table to the private file.
canopy chore install build-health >/dev/null || fail "canopy chore install build-health failed"
[ -s "$workspace/.canopy/chore-prompts/build-health.md" ] || fail "canopy chore install did not copy the prompt"
grep -q '^\[chores\.build-health\]$' "$private" || fail "canopy chore install did not write the table to $private"
# One that comes with its agent copies that too, for its command to run.
canopy chore install memory-tickets >/dev/null || fail "canopy chore install memory-tickets failed"
agent="$workspace/.canopy/chore-agents/memory-tickets/agents/canopy-memory-tickets.md"
[ -s "$agent" ] || fail "canopy chore install did not copy the agent to $agent"

# The migrations, prompts, personas, agent definitions, skills, plugins, and example chores came from the wheel, not
# from this checkout.
state="$workspace/.canopy"
ls "$state"/runtime/*/agents/canopy-worker.md >/dev/null || fail "no agent definitions snapshot in $state/runtime"
# With canopy's plugin beside the definitions, and nothing in it the operator can write (DESIGN §33).
ls "$state"/runtime/*/plugins/canopy.js >/dev/null || fail "no canopy plugin in the snapshot in $state/runtime"
# A link to the operator's own config has no mode of its own (DESIGN §13).
[ -z "$(find "$state"/runtime/*/ ! -type l -perm -u+w)" ] || fail "the snapshot in $state/runtime is writable"
"$tool_python" -c '
import sys
from pathlib import Path
from canopy.infra import resources
tool = Path(sys.argv[1]).resolve()  # resources resolves symlinks, such as macOS /var -> /private/var
for found in (
    resources.migrations_dir(),
    resources.prompts_dir(),
    resources.personas_dir(),
    resources.agents_dir(),
    resources.skills_dir(),
    resources.plugins_dir(),
    resources.example_chores_dir(),
):
    if not found.is_relative_to(tool):
        sys.exit(f"install-check: {found} is outside the installed tool")
' "$UV_TOOL_DIR"

echo "install-check: ok"
