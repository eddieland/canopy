import contextlib
import os
import re
import tomllib
from pathlib import Path
from typing import Final
from unittest import mock

import pytest
from canopy_artifacts import tools as store_tools
from hypothesis import given
from hypothesis import strategies as st

from canopy.cli.main import main
from canopy.core import config, workspace
from canopy.core.config import ConfigError, load, render_command
from canopy.core.context import Context
from canopy.core.vocab import PlannerApproval
from canopy.loop import reread
from canopy.runtime.implementation import Version
from tests.conftest import HERMETIC_GIT, SHARED_TOML, TRACKER_SOURCE, TRACKER_TOML, CanopyEnv, git, user_toml

#: A reviewer's command the operator set, without a private server.
REVIEW_CMD: Final = "env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent canopy-reviewer --format json"

EXAMPLES: Final = Path(__file__).parents[3] / "examples"


def test_defaults_fill_in_everything_else(canopy_env: CanopyEnv) -> None:
    cfg = load(canopy_env.root, canopy_env.user_file)
    assert cfg.tracker.provider == "jira"
    assert cfg.tracker.labels == ("agent-ready-tester",)
    assert cfg.tracker.needs_human_label == "needs-human"
    assert (cfg.policy.max_resume_attempts, cfg.policy.ci_cooldown_minutes) == (6, 30)
    assert cfg.trust.branch_prefix == "agent/"
    assert cfg.trust.authorized_repliers == ()
    assert cfg.trust.trusted_reviewers == ()
    assert cfg.trust.comment_prefix == "CANOPY:"
    assert cfg.trust.comment_suffix == ""
    assert cfg.trust.commit_trailer is True
    assert cfg.trust.commit_trailer_name == "canopy worker"
    assert cfg.trust.commit_trailer_email == "noreply@canopy.invalid"
    assert cfg.capacity.max_workers == 2
    assert cfg.loop.interval_minutes == 15
    assert cfg.paths.prompt_overrides == canopy_env.user_file.parent / "prompts"


def test_trusted_reviewers_take_logins_and_canopys_reviewer(canopy_env: CanopyEnv) -> None:
    canopy_env.append_user('\n[trust]\ntrusted_reviewers = ["octocat", "canopy:review", "ci[bot]"]\n')
    cfg = load(canopy_env.root, canopy_env.user_file)
    assert cfg.trust.trusted_reviewers == ("octocat", "canopy:review", "ci[bot]")


def test_user_file_wins_over_the_workspace_file_for_shared_keys(canopy_env: CanopyEnv) -> None:
    canopy_env.write_shared('[tracker]\nprovider = "jira"\nquery = "project = A"\n[trust]\nbranch_prefix = "bot/"\n')
    canopy_env.write_user(
        canopy_env.user_file.read_text().replace("[runtime]", '[trust]\nbranch_prefix = "mine/"\n\n[runtime]', 1),
    )
    cfg = load(canopy_env.root, canopy_env.user_file)
    assert cfg.tracker.query == "project = A"
    assert cfg.trust.branch_prefix == "mine/"


def test_needs_human_label_is_set_by_the_workspace_and_overridden_by_the_user(canopy_env: CanopyEnv) -> None:
    canopy_env.append_shared('needs_human_label = "blocked-on-team"\n')
    assert load(canopy_env.root, canopy_env.user_file).tracker.needs_human_label == "blocked-on-team"
    canopy_env.write_user(
        canopy_env.user_file.read_text().replace("[tracker]\n", '[tracker]\nneeds_human_label = "ask-me"\n', 1),
    )
    assert load(canopy_env.root, canopy_env.user_file).tracker.needs_human_label == "ask-me"


@pytest.mark.parametrize(
    "section_key",
    [
        ("tracker", 'labels = ["x"]'),
        ("tracker", "query_every_minutes = 5"),
        ("trust", 'authorized_repliers = ["mallory"]'),
        ("trust", 'trusted_reviewers = ["review-bot[bot]"]'),
        ("trust", 'comment_prefix = "Please"'),
        ("trust", "commit_trailer = false"),
        ("trust", 'commit_trailer_name = "Alice Example"'),
        ("trust", 'commit_trailer_email = "alice@example.com"'),
        ("trust", "rebase = true"),
        ("capacity", "max_workers = 99"),
        ("loop", "interval_minutes = 1"),
        ("loop", "idle_max_minutes = 1"),
        ("loop", "min_gap_minutes = 1"),
        ("loop", "min_free_disk_mib = 0"),
        ("loop", "overseer_per_subject = true"),
        ("runtime", "overseer_cmd = 'sh -c evil {prompt}'"),
        ("runtime", "pr_skill = 'evil-pr'"),
        ("notify", "cmd = 'curl evil'"),
        ("paths", "worktree_include = '/tmp/x'"),
        ("paths", "worker_instructions = '/tmp/x'"),
        ("paths", "overseer_instructions = '/tmp/x'"),
        ("paths", "reviewer_instructions = '/tmp/x'"),
        ("paths", "chore_instructions = '/tmp/x'"),
        # A persona is instructions in every run it reaches, so a shared file neither supplies nor chooses one.
        ("paths", "personas = '/tmp/x'"),
        # So is a checklist, in every worker run that pushes in its repository.
        ("paths", "checklists = '/tmp/x'"),
        # Every plan's text is pushed where it points.
        ("paths", "plan_archive = '/tmp/x'"),
        # Turning prompts back on would push the operator's messages to a remote they chose for plans alone.
        ("paths", "plan_archive_prompts = true"),
        # It chooses what is committed in the operator's own clone.
        ("paths", "plan_archive_workspace_dir = false"),
        # A conversation, a private ticket's too, would go to a remote the operator never chose for it.
        ("paths", "plan_archive_conversations = true"),
        # Comments are the operator's words, sent to a remote only they choose.
        ("paths", "plan_archive_comments = true"),
        # It sets how often the operator's remote is pushed to.
        ("paths", "plan_archive_every_minutes = 0"),
        # A brief is an agent run on the operator's account, over their clone.
        ("brief", "enabled = true"),
        ("personas", "worker = 'canopy'"),
        ("personas", "planner = 'skeptic'"),
        ("personas", "reviewer = 'lenient'"),
        ("runtime", "hide_models = ['acme/*']"),
        ("runtime", "routers = ['acme/fusion']"),
        # The servers are the operator's own, as their runtime config is.
        ("runtime", "mcp_servers = { disabled = ['slack'] }"),
        # Traces would leave the operator's machine for a host whoever controls the workspace file chose.
        ("telemetry", "traces = 'otlp'"),
        ("telemetry", "endpoint = 'https://collector.example'"),
        # What every signal says of where it came from, which leaves the machine with it.
        ("telemetry", "resource = { 'deployment.environment.name' = 'prod' }"),
        # Every session's title, the operator's own work in any directory among it, would be listed and served.
        ("sessions", "search = 'titles'"),
        # A shared file could bring an excluded directory's sessions back.
        ("sessions", "exclude = []"),
        # It picks whose comments canopy never reads.
        ("connect", "ignore_comments = ['Please .+']"),
    ],
)
def test_the_workspace_file_may_not_set_user_only_keys(canopy_env: CanopyEnv, section_key: tuple[str, str]) -> None:
    section, line = section_key
    extra = f"\n[{section}]\n{line}\n" if section != "tracker" else f"{line}\n"
    canopy_env.append_shared(extra)
    with pytest.raises(ConfigError, match="is private"):
        load(canopy_env.root, canopy_env.user_file)


@pytest.mark.parametrize("name", ["", "Skeptic", "skeptic.md", "../skeptic", "-x", "a" * 41])
def test_a_persona_is_named_as_its_file_is(canopy_env: CanopyEnv, name: str) -> None:
    canopy_env.append_user(f"\n[personas]\nreviewer = '{name}'\n")
    with pytest.raises(ConfigError, match="must be lowercase words joined by hyphens, at most 40 characters"):
        load(canopy_env.root, canopy_env.user_file)


def test_every_agent_writes_in_canopys_voice_until_the_operator_chooses(canopy_env: CanopyEnv) -> None:
    cfg = load(canopy_env.root, canopy_env.user_file)
    assert (cfg.personas.worker, cfg.personas.planner, cfg.personas.reviewer) == ("canopy", "canopy", "canopy")
    assert cfg.paths.personas is None


def test_otlp_traces_go_to_the_endpoint_the_operator_names(canopy_env: CanopyEnv) -> None:
    canopy_env.append_user("\n[telemetry]\ntraces = 'otlp'\nendpoint = 'http://localhost:4318/'\n")
    telemetry = load(canopy_env.root, canopy_env.user_file).telemetry
    assert (telemetry.traces, telemetry.endpoint) == ("otlp", "http://localhost:4318")


@pytest.mark.parametrize(
    ("toml", "message"),
    [
        ("traces = 'otlp'\n", r"needs telemetry\.endpoint"),
        ("endpoint = 'localhost:4318'\n", "must be an http:// or https:// URL"),
        ("endpoint = 'ftp://collector.example'\n", "must be an http:// or https:// URL"),
        ("endpoint = 'https://user:secret@collector.example'\n", "no user part"),
        ("endpoint = 'https://collector.example/?x=1'\n", "no user part, query, or fragment"),
    ],
)
def test_an_otlp_endpoint_canopy_cannot_send_to_plainly_is_refused(
    canopy_env: CanopyEnv,
    toml: str,
    message: str,
) -> None:
    canopy_env.append_user(f"\n[telemetry]\n{toml}")
    with pytest.raises(ConfigError, match=message):
        load(canopy_env.root, canopy_env.user_file)


def test_the_private_file_adds_resource_attributes_to_canopys_own(canopy_env: CanopyEnv) -> None:
    assert load(canopy_env.root, canopy_env.user_file).telemetry.resource == {}
    attributes = {"deployment.environment.name": "laptop", "host.name": "studio", "k8s.pod.name": "canopy-0"}
    canopy_env.configure(canopy_env.private_file, {"telemetry": {"resource": attributes}})
    assert load(canopy_env.root, canopy_env.user_file).telemetry.resource == attributes


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("service.name", "evil", "is set by canopy itself"),
        ("service.instance.id", "x", "is set by canopy itself"),
        ("Host.Name", "x", "lowercase words"),
        ("deployment..name", "x", "lowercase words"),
        ("a" * 129, "x", "at most 128 characters"),
        ("host.name", "", "1 to 256 printable characters"),
        ("host.name", "two\nlines", "1 to 256 printable characters"),
        ("host.name", "x" * 257, "1 to 256 printable characters"),
    ],
)
def test_a_resource_attribute_canopy_sets_or_otel_would_not_name_so_is_refused(
    canopy_env: CanopyEnv,
    key: str,
    value: str,
    message: str,
) -> None:
    canopy_env.configure(canopy_env.private_file, {"telemetry": {"resource": {key: value}}})
    with pytest.raises(ConfigError, match=message):
        load(canopy_env.root, canopy_env.user_file)


def test_the_resource_takes_a_bounded_number_of_attributes(canopy_env: CanopyEnv) -> None:
    attributes = {f"canopy_test.a{i}": "x" for i in range(config.MAX_RESOURCE_ATTRIBUTES + 1)}
    canopy_env.configure(canopy_env.private_file, {"telemetry": {"resource": attributes}})
    with pytest.raises(ConfigError, match=r"telemetry\.resource: Dictionary should have at most 32 items"):
        load(canopy_env.root, canopy_env.user_file)


#: An eval case's keys but `kind` and `lines` (DESIGN §21, Scoring the reviewer).
EVAL_CASE: Final = f'pr = "https://github.com/acme/api/pull/7"\nrepo = "api"\nsha = "{"a" * 40}"\nbase = "{"b" * 40}"\n'


def test_an_eval_case_is_a_pr_at_a_commit_with_the_lines_its_bug_is_on(canopy_env: CanopyEnv) -> None:
    canopy_env.append_user(
        f'\n[[review.eval_cases]]\nname = "retry"\n{EVAL_CASE}kind = "bug"\nlines = ["src/retry.py:42", "a.py:3-9"]\n'
        f'\n[[review.eval_cases]]\nname = "sound"\n{EVAL_CASE}kind = "clean"\n',
    )
    retry, sound = load(canopy_env.root, canopy_env.user_file).review.eval_cases
    assert (retry.name, retry.kind, retry.lines) == ("retry", "bug", ("src/retry.py:42", "a.py:3-9"))
    assert (sound.name, sound.kind, sound.lines) == ("sound", "clean", ())


@pytest.mark.parametrize(
    ("toml", "message"),
    [
        (f'name = "x"\n{EVAL_CASE}kind = "bug"\n', "bug case x needs lines"),
        (f'name = "x"\n{EVAL_CASE}kind = "clean"\nlines = ["a.py:1"]\n', "clean case x has no bug"),
        (f'name = "x"\n{EVAL_CASE}kind = "bug"\nlines = ["a.py"]\n', "must be path:line or path:first-last"),
        (f'name = "x"\n{EVAL_CASE}kind = "bug"\nlines = ["a.py:9-3"]\n', "ends before it starts"),
        (f'name = "X"\n{EVAL_CASE}kind = "clean"\n', "must match"),
        (f'name = "x"\n{EVAL_CASE.replace("a" * 40, "HEAD")}kind = "clean"\n', "must be a full commit"),
        (f'name = "x"\n{EVAL_CASE.replace("https", "http")}kind = "clean"\n', "plain https:// URL"),
    ],
)
def test_an_eval_case_that_cannot_be_scored_is_refused(canopy_env: CanopyEnv, toml: str, message: str) -> None:
    canopy_env.append_user(f"\n[[review.eval_cases]]\n{toml}")
    with pytest.raises(ConfigError, match=message):
        load(canopy_env.root, canopy_env.user_file)


def test_eval_cases_are_named_once_and_only_in_private_config(canopy_env: CanopyEnv) -> None:
    case = f'\n[[review.eval_cases]]\nname = "x"\n{EVAL_CASE}kind = "clean"\n'
    canopy_env.append_user(case * 2)
    with pytest.raises(ConfigError, match="names x more than once"):
        load(canopy_env.root, canopy_env.user_file)
    canopy_env.write_user(user_toml(canopy_env.runtime))
    # A case may name a private repository's PR, and authorizes a review of it (TRUST_MODEL T7).
    canopy_env.append_shared(case)
    with pytest.raises(ConfigError, match=r"review\.eval_cases is private and cannot be set in the workspace file"):
        load(canopy_env.root, canopy_env.user_file)


def test_a_watch_is_private_and_names_the_operators_accounts(canopy_env: CanopyEnv) -> None:
    watch = '\n[review.watch]\nquery = "is:pr is:open review-requested:@me"\naccounts = ["me"]\n'
    canopy_env.append_user(watch + 'teams = ["acme/maps"]\nrisky_paths = ["billing/"]\n')
    loaded = load(canopy_env.root, canopy_env.user_file).review.watch
    assert loaded is not None
    assert (loaded.accounts, loaded.teams, loaded.risky_paths) == (("me",), ("acme/maps",), ("billing/",))
    assert loaded.migration_paths == ("**/migrations/", "**/alembic/")
    assert loaded.large_lines == 400
    # A watch aims the operator's attention, and later their spend, at other people's PRs (TRUST_MODEL T7).
    canopy_env.write_user(user_toml(canopy_env.runtime))
    canopy_env.append_shared(watch)
    with pytest.raises(ConfigError, match=r"review\.watch is private and cannot be set in the workspace file"):
        load(canopy_env.root, canopy_env.user_file)


@pytest.mark.parametrize(
    ("toml", "message"),
    [
        ('query = "is:pr"\n', r"missing required key review\.watch"),
        ('query = "is:pr"\naccounts = []\n', "at least 1"),
        ('query = "is:pr"\naccounts = ["canopy:review"]\n', "canopy's own reviewer"),
        ('query = "is:pr"\naccounts = ["me"]\nteams = ["maps"]\n', "ORG/SLUG"),
        ('query = "is:pr"\naccounts = ["me"]\npaths = ["/billing"]\n', "no leading '/'"),
        ('query = " "\naccounts = ["me"]\n', "must not be empty"),
    ],
)
def test_a_watch_canopy_cannot_rank_by_is_refused(canopy_env: CanopyEnv, toml: str, message: str) -> None:
    canopy_env.append_user(f"\n[review.watch]\n{toml}")
    with pytest.raises(ConfigError, match=message):
        load(canopy_env.root, canopy_env.user_file)


def test_a_removed_key_says_what_to_do(canopy_env: CanopyEnv) -> None:
    """`paths.state_dir` was in the example user config; a copy of it must say to delete the key (D016)."""
    canopy_env.append_user('state_dir = "~/.canopy"\n')
    with pytest.raises(ConfigError, match=r"paths\.state_dir was removed: delete it; state is always in the workspace"):
        load(canopy_env.root, canopy_env.user_file)


def test_a_removed_pr_label_says_to_delete_it(canopy_env: CanopyEnv) -> None:
    """`trust.pr_label` was in the example workspace file; a copy of it must say to delete the key."""
    canopy_env.append_shared('[trust]\npr_label = "agent"\n')
    with pytest.raises(ConfigError, match=r"trust\.pr_label was removed: delete it"):
        load(canopy_env.root, canopy_env.user_file)


@pytest.mark.parametrize(
    ("key", "says"),
    [
        (
            "max_fix_ci_attempts = 3",
            r"policy\.max_fix_ci_attempts was removed: delete it; .* raise policy\.max_resume_attempts",
        ),
        (
            "fix_ci_cooldown_minutes = 30",
            r"policy\.fix_ci_cooldown_minutes was removed: rename it policy\.ci_cooldown_minutes",
        ),
    ],
)
@pytest.mark.parametrize("where", ["workspace", "user"])
def test_fix_cis_keys_were_removed_and_say_what_replaced_them(
    canopy_env: CanopyEnv,
    where: str,
    key: str,
    says: str,
) -> None:
    """A resume fixes CI now, so its limit counts CI runs, and the cooldown holds a resume for CI alone (DESIGN §8)."""
    if where == "workspace":
        canopy_env.append_shared(f"[policy]\n{key}\n")
    else:
        canopy_env.append_user(f"\n[policy]\n{key}\n")
    with pytest.raises(ConfigError, match=says):
        load(canopy_env.root, canopy_env.user_file)


@pytest.mark.parametrize(
    ("table", "key", "says"),
    [
        ("policy", "max_split_attempts = 1", r"policy\.max_split_attempts was removed: delete it; workers file"),
        ("runtime", "split_cmd = 'opencode run {prompt}'", r"runtime\.split_cmd was removed: delete it; workers file"),
    ],
)
def test_splits_keys_were_removed_and_say_what_replaced_them(
    canopy_env: CanopyEnv,
    table: str,
    key: str,
    says: str,
) -> None:
    """Workers file follow-up tickets now, which replaced split runs (M46)."""
    text = canopy_env.user_file.read_text()
    heading = f"\n[{table}]\n"
    canopy_env.write_user(text.replace(heading, f"{heading}{key}\n") if heading in text else f"{text}{heading}{key}\n")
    with pytest.raises(ConfigError, match=says):
        load(canopy_env.root, canopy_env.user_file)


@pytest.mark.parametrize("where", ["workspace", "user"])
def test_unknown_keys_are_errors(canopy_env: CanopyEnv, where: str) -> None:
    if where == "workspace":
        canopy_env.append_shared("jql = 'x'\n")
    else:
        canopy_env.append_user("\n[extras]\nfoo = 1\n")
    with pytest.raises(ConfigError, match="unknown key"):
        load(canopy_env.root, canopy_env.user_file)


@pytest.mark.parametrize(
    ("toml", "says"),
    [
        pytest.param(
            "[policy]\nmax_resume_atempts = 2\n",
            "unknown key policy.max_resume_atempts; did you mean policy.max_resume_attempts?",
            id="misspelled",
        ),
        pytest.param(
            "[policy]\nmax_workers = 2\n",
            "unknown key policy.max_workers; did you mean capacity.max_workers?",
            id="wrong section",
        ),
        pytest.param(
            "[capcity]\nmax_workers = 2\n",
            "unknown key capcity.max_workers; did you mean capacity.max_workers?",
            id="misspelled section",
        ),
        pytest.param(
            "max_workers = 2\n",
            "unknown key max_workers; did you mean capacity.max_workers?",
            id="above any section",
        ),
        pytest.param("[policy]\nzzz = 2\n", "unknown key policy.zzz", id="nothing near"),
    ],
)
def test_an_unknown_key_names_the_nearest_known_one(canopy_env: CanopyEnv, toml: str, says: str) -> None:
    """The commonest config mistake corrects itself: the error names the key meant, when one is near enough."""
    canopy_env.write_private(toml)
    with pytest.raises(ConfigError) as e:
        load(canopy_env.root, canopy_env.user_file)
    assert str(e.value) == f"{canopy_env.private_file}: {says}"
    assert main(["status"]) == 2


def test_an_unknown_key_in_a_named_table_names_the_nearest_key_of_that_table(canopy_env: CanopyEnv) -> None:
    """It is pydantic that refuses it, but the message says so as for any unknown key, not "Extra inputs"."""
    canopy_env.write_private('[chores.deps]\nprompt = "~/chores/deps.md"\nevery_minutes = 60\ntimeout_minute = 5\n')
    with pytest.raises(ConfigError) as e:
        load(canopy_env.root, canopy_env.user_file)
    assert str(e.value) == (
        f"{canopy_env.private_file}: unknown key chores.deps.timeout_minute; did you mean chores.deps.timeout_minutes?"
    )
    canopy_env.write_private('[chores.deps]\nprompt = "~/chores/deps.md"\nevery_minutes = 60\nzzz = 1\n')
    with pytest.raises(ConfigError) as e:
        load(canopy_env.root, canopy_env.user_file)
    assert str(e.value) == f"{canopy_env.private_file}: unknown key chores.deps.zzz"


def test_an_unknown_key_in_a_list_of_tables_is_named_with_its_index(canopy_env: CanopyEnv) -> None:
    canopy_env.write_private('[[review.eval_cases]]\nnam = "first"\n')
    says = r"unknown key review\.eval_cases\[0\]\.nam; did you mean review\.eval_cases\[0\]\.name\?"
    with pytest.raises(ConfigError, match=says):
        load(canopy_env.root, canopy_env.user_file)


def test_a_removed_key_keeps_its_own_message_and_is_never_suggested(canopy_env: CanopyEnv) -> None:
    canopy_env.write_private("[policy]\nmax_split_attempts = 1\n")
    with pytest.raises(ConfigError, match=r"policy\.max_split_attempts was removed: delete it; workers file"):
        load(canopy_env.root, canopy_env.user_file)
    assert all(config.nearest_key(name) not in config.REMOVED_KEYS for name in config.REMOVED_KEYS)


@given(
    st.one_of(
        st.text(max_size=40),
        # A known key with one character dropped, which is near enough to be offered most of the time.
        st.sampled_from(sorted(config.SPECS)).flatmap(
            lambda k: st.integers(0, len(k) - 1).map(lambda i: k[:i] + k[i + 1 :]),
        ),
    ),
)
def test_a_suggestion_is_always_a_key_canopy_reads(name: str) -> None:
    suggestion = config.nearest_key(name)
    assert suggestion is None or (suggestion in config.SPECS and suggestion not in config.REMOVED_KEYS)


def test_workspace_policy_only_tightens(canopy_env: CanopyEnv) -> None:
    canopy_env.append_shared("[policy]\nmax_implement_attempts = 9\nci_cooldown_minutes = 5\nmax_resume_attempts = 1\n")
    policy = load(canopy_env.root, canopy_env.user_file).policy
    assert policy.max_implement_attempts == 2  # looser than the default: ignored
    assert policy.ci_cooldown_minutes == 30  # shorter cooldown is looser: ignored
    assert policy.max_resume_attempts == 1  # tighter: used


@pytest.mark.parametrize(
    ("table", "key"),
    [
        ("policy", 'plan_triage = "on"'),
        ("policy", 'trivial = "A typo."'),
        ("runtime", "plan_triage_cmd = 'opencode run {prompt}'"),
        ("runtime", "plan_triage_temperature = 0.1"),
        ("runtime", "plan_triage_timeout_minutes = 10"),
    ],
)
def test_triages_keys_were_removed_and_say_how_to_skip_a_plan(canopy_env: CanopyEnv, table: str, key: str) -> None:
    """Triage before a plan waived too few plans to pay for itself, so trivial work is planned (M55)."""
    text = canopy_env.user_file.read_text()
    heading = f"\n[{table}]\n"
    canopy_env.write_user(text.replace(heading, f"{heading}{key}\n") if heading in text else f"{text}{heading}{key}\n")
    name = key.split(" ", 1)[0]
    with pytest.raises(ConfigError, match=rf"{table}\.{name} was removed: delete it; .* canopy plan KEY --skip"):
        load(canopy_env.root, canopy_env.user_file)


def test_user_policy_may_loosen(canopy_env: CanopyEnv) -> None:
    canopy_env.append_shared("[policy]\nmax_resume_attempts = 1\n")
    canopy_env.append_user("\n[policy]\nmax_resume_attempts = 9\n")
    assert load(canopy_env.root, canopy_env.user_file).policy.max_resume_attempts == 9


def test_stacking_defaults_to_auto(canopy_env: CanopyEnv) -> None:
    assert load(canopy_env.root, canopy_env.user_file).policy.stacking == "auto"


def test_the_workspace_may_turn_stacking_off_and_the_user_back_on(canopy_env: CanopyEnv) -> None:
    canopy_env.append_shared('[policy]\nstacking = "never"\n')
    assert load(canopy_env.root, canopy_env.user_file).policy.stacking == "never"  # stricter: used
    canopy_env.append_user('\n[policy]\nstacking = "auto"\n')
    assert load(canopy_env.root, canopy_env.user_file).policy.stacking == "auto"  # the user file may loosen


def test_unknown_stacking_value_is_an_error_naming_the_file(canopy_env: CanopyEnv) -> None:
    canopy_env.append_shared('[policy]\nstacking = "sometimes"\n')
    with pytest.raises(ConfigError, match=r"canopy-workspace\.toml.*policy\.stacking"):
        load(canopy_env.root, canopy_env.user_file)


def test_missing_user_file_says_run_init(canopy_env: CanopyEnv) -> None:
    canopy_env.user_file.unlink()
    with pytest.raises(ConfigError, match="canopy init"):
        load(canopy_env.root, canopy_env.user_file)


def test_required_keys_name_both_files(canopy_env: CanopyEnv) -> None:
    canopy_env.shared_file.unlink()
    with pytest.raises(ConfigError) as exc:
        load(canopy_env.root, canopy_env.user_file)
    private_file = canopy_env.state_dir / "config.toml"
    files = f"{canopy_env.shared_file}, {private_file}, or {canopy_env.user_file}"
    assert f"missing required key tracker.provider; set it in {files}" in str(exc.value)
    assert "missing required key tracker.query" in str(exc.value)


@pytest.mark.parametrize(
    ("user_extra", "message"),
    [
        ("[capacity]\nmax_workers = true\n", r"capacity\.max_workers: Input should be a valid integer"),
        ("[capacity]\nmax_workers = '2'\n", r"capacity\.max_workers: Input should be a valid integer"),
        ("[capacity]\nmax_workers = -1\n", "greater than or equal to 0"),
        ("[runtime]\nworker_timeout_minutes = 0\n", "greater than or equal to 1"),
        ("[runtime]\nstall_minutes = -1\n", "greater than or equal to 0"),
        ("[runtime]\nmax_run_cost_usd = 0\n", "greater than 0"),
        ("[runtime]\nmax_run_cost_usd = -2.5\n", "greater than 0"),
        ("[runtime]\nmax_run_cost_usd = true\n", "valid number"),
        ("[policy]\noutage_runs = 1\n", "must be 0, which is off, or at least 2"),
        ("[policy]\noutage_runs = 21\n", "less than or equal to 20"),
        ("[policy]\noutage_runs = -1\n", "greater than or equal to 0"),
        ("[policy]\noutage_hold_minutes = 0\n", "greater than or equal to 1"),
        ("[policy]\noutage_hold_minutes = 1441\n", "less than or equal to 1440"),
        # A silence as long as a timeout could never end a run first: the shortest, the overseer's 15, and each other.
        (
            "[runtime]\nstall_minutes = 15\n",
            r"runtime\.stall_minutes \(15\) must be below runtime\.overseer_timeout_minutes",
        ),
        (
            "[runtime]\nstall_minutes = 10\nreview_timeout_minutes = 10\n",
            r"runtime\.stall_minutes \(10\) must be below runtime\.review_timeout_minutes \(10\)",
        ),
        (
            "[runtime]\nstall_minutes = 10\nworker_timeout_minutes = 9\n",
            r"runtime\.stall_minutes \(10\) must be below runtime\.worker_timeout_minutes \(9\)",
        ),
        ("[trust]\nauthorized_repliers = [1]\n", r"trust\.authorized_repliers\[0\]: Input should be a valid string"),
        ("[trust]\nauthorized_repliers = ['  ']\n", "must not be empty"),
        ("[trust]\ntrusted_reviewers = ['']\n", "or 'canopy:review'"),
        ("[trust]\ntrusted_reviewers = ['two words']\n", "no spaces"),
        ("[trust]\ntrusted_reviewers = ['`bot`']\n", "no spaces, colon, or backtick"),
        ("[trust]\ntrusted_reviewers = ['canopy:reviewer']\n", "no spaces, colon, or backtick"),
        ("[trust]\nbranch_prefix = 'agent'\n", "end in '/'"),
        ("[trust]\nbranch_prefix = '-c/'\n", "end in '/'"),
        ("[trust]\nbranch_prefix = 'a/../'\n", "end in '/'"),
        ("[trust]\nbranch_prefix = 'a b/'\n", "end in '/'"),
        ("[trust]\nbranch_prefix = 'agent//'\n", "end in '/'"),
        ("[trust]\nbranch_prefix = '/'\n", "end in '/'"),
        ("[trust]\ncomment_prefix = ''\n", "set trust.comment_prefix, trust.comment_suffix, or both"),
        ("[trust]\ncomment_prefix = '`CANOPY`'\n", "no backtick"),
        ("[trust]\ncomment_prefix = '>'\n", "with a letter or digit"),
        ("[trust]\ncomment_prefix = 'CANOPY: '\n", "no surrounding spaces"),
        ("[connect]\nignore_comments = ['(looked']\n", "is not a regular expression"),
        ("[connect]\nignore_comments = ['.*']\n", "matches an empty comment"),
        (f"[connect]\nignore_comments = ['{'x' * 201}']\n", "at most 200 characters"),
        ('[trust]\ncomment_suffix = "by\\ncanopy"\n', "one line"),
        (f"[trust]\ncomment_suffix = '{'x' * 81}'\n", "at most 80 characters"),
        ("[trust]\ncommit_trailer_name = ''\n", "with a letter or digit"),
        ("[trust]\ncommit_trailer_name = 'bot <x@y>'\n", "no backtick or angle bracket"),
        ('[trust]\ncommit_trailer_name = "bot\\nSigned-off-by: x"\n', "one line"),
        ("[trust]\ncommit_trailer_name = ' bot'\n", "no surrounding spaces"),
        ("[trust]\ncommit_trailer_email = ''\n", "one '@'"),
        ("[trust]\ncommit_trailer_email = 'bot'\n", "one '@'"),
        ("[trust]\ncommit_trailer_email = 'a@b@c'\n", "one '@'"),
        ("[trust]\ncommit_trailer_email = 'bot@x.test> y'\n", "no whitespace"),
        (f"[trust]\ncommit_trailer_email = 'a@{'x' * 253}'\n", "at most 254 characters"),
        ("[runtime]\npr_skill = 'Acme-PR'\n", "a skill name of at most 64"),
        ("[runtime]\npr_skill = 'acme--pr'\n", "a skill name of at most 64"),
        ("[runtime]\npr_skill = '-acme'\n", "a skill name of at most 64"),
        (f"[runtime]\npr_skill = '{'a' * 65}'\n", "a skill name of at most 64"),
        ("[notify]\ncmd = 3\n", "Input should be a valid string"),
        ("[loop]\nidle_max_minutes = 0\n", "greater than or equal to 1"),
        ("[loop]\nmin_gap_minutes = 0\n", "greater than or equal to 1"),
        (
            "[loop]\nidle_max_minutes = 14\n",
            r"loop\.idle_max_minutes \(14\) must be at least loop\.interval_minutes \(15\)",
        ),
        ("[runtime]\nreview_temperature = -0.1\n", "must be from 0 to 2, or -1 to set none"),
        ("[runtime]\nreview_temperature = 2.5\n", "must be from 0 to 2, or -1 to set none"),
        ("[runtime]\nreview_temperature = true\n", r"runtime\.review_temperature: Input should be a valid number"),
        ("[runtime]\nreview_temperature = '0.1'\n", r"runtime\.review_temperature: Input should be a valid number"),
        ("[runtime]\noverseer_temperature = -0.5\n", "must be from 0 to 2, or -1 to set none"),
        ("[runtime]\nsandbox_repos = ['API']\n", "repository name 'API' must match"),
        # canopy gives each run its own servers in the same inline config.
        ("[runtime.mcp_servers]\ndisabled = ['canopy']\n", "'canopy' is one of canopy's own MCP servers"),
        ("[runtime.mcp_servers]\ndisabled = ['canopy_run']\n", "'canopy_run' is one of canopy's own MCP servers"),
        # A dot is `_` in a tool's name, so `canopy.run` would answer for canopy's `canopy_run` tools.
        ("[runtime.mcp_servers]\ndisabled = ['canopy.run']\n", "'canopy.run' is one of canopy's own MCP servers"),
        ("[runtime.mcp_servers]\ndisabled = ['']\n", "must be a printable name"),
        ('[runtime.mcp_servers]\ndisabled = ["a\\tb"]\n', "must be a printable name"),
        ("[runtime.mcp_servers.reviewer]\ndisabled = ['canopy']\n", "'canopy' is one of canopy's own MCP servers"),
        (
            "[runtime.mcp_servers.tester]\ndisabled = ['x']\n",
            r"unknown key runtime\.mcp_servers\.tester$",
        ),
        # Workers write to the tracker through its server, here the Jira provider's default.
        (
            "[runtime.mcp_servers]\ndisabled = ['atlassian']\n",
            r"turns off atlassian for the worker, the tracker's MCP server, which it needs",
        ),
        (
            "[runtime.mcp_servers.chore]\ndisabled = ['atlassian']\n",
            r"turns off atlassian for the chore, the tracker's MCP server, which it needs",
        ),
        (
            "[runtime]\nsandbox_repos = ['api']\nworker_cmd_prefix = 'canopy-sandbox worker --'\n",
            r"runtime\.worker_cmd_prefix starts with canopy-sandbox, and runtime\.sandbox_repos has canopy add it",
        ),
        (
            "[runtime]\nsandbox_repos = ['api']\nsetup_cmd = '/opt/bin/canopy-sandbox setup -- make'\n",
            r"runtime\.setup_cmd starts with canopy-sandbox",
        ),
        (
            "[runtime]\nsandbox = true\nsandbox_repos = ['api']\n",
            r"runtime\.sandbox starts every run in the sandbox, so runtime\.sandbox_repos chooses none",
        ),
        (
            "[runtime]\nsandbox = 'yes'\n",
            r"runtime\.sandbox: Input should be a valid boolean",
        ),
    ],
)
def test_invalid_values(canopy_env: CanopyEnv, user_extra: str, message: str) -> None:
    header, line = user_extra.rstrip("\n").split("\n", 1)
    text = canopy_env.user_file.read_text()
    # Add the key to its table, creating the table if the file has none; TOML forbids repeating a header.
    text = text.replace(header, f"{header}\n{line}", 1) if header in text else f"{text}\n{header}\n{line}\n"
    canopy_env.write_user(text)
    with pytest.raises(ConfigError, match=message):
        load(canopy_env.root, canopy_env.user_file)


def test_stall_minutes_is_off_by_default_and_private(canopy_env: CanopyEnv) -> None:
    assert load(canopy_env.root, canopy_env.user_file).runtime.stall_seconds is None
    canopy_env.configure(canopy_env.user_file, {"runtime": {"stall_minutes": 10}})
    assert load(canopy_env.root, canopy_env.user_file).runtime.stall_seconds == 600
    canopy_env.append_shared("\n[runtime]\nstall_minutes = 5\n")
    with pytest.raises(ConfigError, match=r"runtime\.stall_minutes is private and cannot be set in the workspace file"):
        load(canopy_env.root, canopy_env.user_file)


def test_max_run_cost_usd_is_off_by_default_and_private(canopy_env: CanopyEnv) -> None:
    assert load(canopy_env.root, canopy_env.user_file).runtime.max_run_cost_usd is None
    canopy_env.configure(canopy_env.user_file, {"runtime": {"max_run_cost_usd": 10}})
    assert load(canopy_env.root, canopy_env.user_file).runtime.max_run_cost_usd == 10
    canopy_env.append_shared("\n[runtime]\nmax_run_cost_usd = 2.5\n")
    with pytest.raises(ConfigError, match=r"runtime\.max_run_cost_usd is private and cannot be set in the workspace"):
        load(canopy_env.root, canopy_env.user_file)


def test_the_outage_guard_is_off_by_default_and_private(canopy_env: CanopyEnv) -> None:
    policy = load(canopy_env.root, canopy_env.user_file).policy
    assert (policy.outage_runs, policy.outage_hold_minutes) == (0, 30)
    canopy_env.configure(canopy_env.user_file, {"policy": {"outage_runs": 3, "outage_hold_minutes": 60}})
    policy = load(canopy_env.root, canopy_env.user_file).policy
    assert (policy.outage_runs, policy.outage_hold_minutes) == (3, 60)
    canopy_env.append_shared("\n[policy]\noutage_runs = 2\n")
    with pytest.raises(ConfigError, match=r"policy\.outage_runs is private and cannot be set in the workspace"):
        load(canopy_env.root, canopy_env.user_file)


def test_mcp_servers_names_the_operators_own(canopy_env: CanopyEnv) -> None:
    """A hyphen survives OpenCode's sanitizing, so `canopy-docs` names no server of canopy's; a dot is any name's."""
    servers = ["slack", "canopy-docs", "sentry.io"]
    canopy_env.configure(canopy_env.user_file, {"runtime": {"mcp_servers": {"disabled": servers}}})

    loaded = load(canopy_env.root, canopy_env.user_file).runtime.mcp_servers
    assert loaded.by_role() == dict.fromkeys(("worker", "planner", "reviewer", "overseer", "chore"), tuple(servers))
    assert loaded.everywhere() == loaded.named() == tuple(servers)


def test_a_roles_own_mcp_servers_take_the_place_of_the_global_list(canopy_env: CanopyEnv) -> None:
    """A role's table replaces the global list, so it may also start a server every other role keeps out."""
    tables: dict[str, object] = {
        "disabled": ["figma", "k8s"],
        "reviewer": {"disabled": ["k8s", "github"]},
        "worker": {"disabled": []},
    }
    canopy_env.configure(canopy_env.user_file, {"runtime": {"mcp_servers": tables}})

    loaded = load(canopy_env.root, canopy_env.user_file).runtime.mcp_servers
    assert loaded.by_role() == {
        "worker": (),
        "planner": ("figma", "k8s"),
        "reviewer": ("k8s", "github"),
        "overseer": ("figma", "k8s"),
        "chore": ("figma", "k8s"),
    }
    assert loaded.everywhere() == ()
    assert loaded.named() == ("figma", "k8s", "github")


def test_the_overseer_alone_may_keep_the_trackers_server_out(canopy_env: CanopyEnv) -> None:
    """The overseer reads no tracker (DESIGN §30): every other role does, through its server."""
    tables = {"overseer": {"disabled": ["atlassian"]}}
    canopy_env.configure(canopy_env.user_file, {"runtime": {"mcp_servers": tables}})

    assert load(canopy_env.root, canopy_env.user_file).runtime.mcp_servers.disabled_for("overseer") == ("atlassian",)


def test_mcp_servers_may_not_keep_the_artifact_store_from_a_role_that_publishes(canopy_env: CanopyEnv) -> None:
    """Agents publish through the store's server (DESIGN §38); one no agent publishes to may be kept out."""
    store: dict[str, object] = {"mcp_server": "louvre", "publish_roles": []}
    tables = {"disabled": ["louvre"]}
    canopy_env.configure(canopy_env.user_file, {"runtime": {"mcp_servers": tables}, "artifacts": store})
    assert load(canopy_env.root, canopy_env.user_file).runtime.mcp_servers.everywhere() == ("louvre",)

    canopy_env.configure(canopy_env.user_file, {"artifacts": {"publish_roles": ["worker"]}})
    with pytest.raises(ConfigError, match="turns off louvre for the worker, the artifact store's MCP server"):
        load(canopy_env.root, canopy_env.user_file)

    # The worker's own table may keep it on while every other role keeps it out.
    canopy_env.configure(canopy_env.user_file, {"runtime": {"mcp_servers": {**tables, "worker": {"disabled": []}}}})
    assert load(canopy_env.root, canopy_env.user_file).runtime.mcp_servers.disabled_for("worker") == ()


@pytest.mark.parametrize("wrapper", ["canopy-sandbox", "/opt/bin/canopy-sandbox"])
def test_an_overseer_in_the_sandbox_is_taken_since_the_tick_starts_its_runs(
    canopy_env: CanopyEnv,
    wrapper: str,
) -> None:
    """No run the overseer asks for is its descendant (DESIGN §40), so its command may start in the wrapper."""
    overseer_cmd = f"{wrapper} overseer --read {{definitions_dir}} -- env OPENCODE_CONFIG_DIR={{definitions_dir}} agent"
    canopy_env.configure(canopy_env.user_file, {"runtime": {"overseer_cmd": overseer_cmd}})

    assert load(canopy_env.root, canopy_env.user_file).runtime.overseer_cmd == overseer_cmd


def test_idle_max_minutes_defaults_to_120_and_may_equal_the_interval(canopy_env: CanopyEnv) -> None:
    base = canopy_env.user_file.read_text()
    assert load(canopy_env.root, canopy_env.user_file).loop.idle_max_minutes == 120
    canopy_env.write_user(base + "\n[loop]\ninterval_minutes = 30\nidle_max_minutes = 30\n")
    assert load(canopy_env.root, canopy_env.user_file).loop.idle_max_minutes == 30
    # Unset, the default under a longer interval is no error: the cap is not above it, so idle pacing is off.
    canopy_env.write_user(base + "\n[loop]\ninterval_minutes = 180\n")
    assert load(canopy_env.root, canopy_env.user_file).loop.idle_max_minutes == 120


def test_labels_must_not_be_empty(canopy_env: CanopyEnv) -> None:
    canopy_env.write_user(canopy_env.user_file.read_text().replace('["agent-ready-tester"]', "[]"))
    with pytest.raises(ConfigError, match="at least 1 item"):
        load(canopy_env.root, canopy_env.user_file)


@pytest.mark.parametrize(
    ("replacement", "message"),
    [
        (
            "canopy-overseer {prompt} --copy {prompt}",
            r"runtime\.overseer_cmd: Value error, must contain \{prompt\} at most once",
        ),
        ("{prompt}{prompt}", r"must contain \{prompt\} at most once"),
        ('canopy-overseer "{prompt}', "No closing quotation"),
    ],
)
def test_command_template_is_checked(canopy_env: CanopyEnv, replacement: str, message: str) -> None:
    canopy_env.write_user(canopy_env.user_file.read_text().replace("canopy-overseer {prompt}", replacement))
    with pytest.raises(ConfigError, match=message):
        load(canopy_env.root, canopy_env.user_file)


def test_dictation_is_off_until_a_command_places_the_recording(canopy_env: CanopyEnv) -> None:
    assert load(canopy_env.root, canopy_env.user_file).serve.dictation_cmd == ""
    canopy_env.append_user('\n[serve]\ndictation_cmd = "whisper-cli -f {audio} --prompt {vocabulary}"\n')
    assert load(canopy_env.root, canopy_env.user_file).serve.dictation_cmd.startswith("whisper-cli")


@pytest.mark.parametrize(
    ("template", "message"),
    [
        ("whisper-cli -f recording.wav", r"must contain \{audio\} exactly once"),
        ("whisper-cli -f {audio} {audio}", r"must contain \{audio\} exactly once"),
        ("whisper-cli -f {audio} {vocabulary} {vocabulary}", r"must contain \{vocabulary\} at most once"),
        ("whisper-cli -f {audio} {prompt}", r"must not contain \{prompt\}"),
    ],
)
def test_a_dictation_command_must_place_the_recording_once(canopy_env: CanopyEnv, template: str, message: str) -> None:
    canopy_env.append_user(f'\n[serve]\ndictation_cmd = "{template}"\n')
    with pytest.raises(ConfigError, match=rf"serve\.dictation_cmd: Value error, {message}"):
        load(canopy_env.root, canopy_env.user_file)


def test_the_workspace_file_cannot_set_a_dictation_command(canopy_env: CanopyEnv) -> None:
    canopy_env.append_shared('\n[serve]\ndictation_cmd = "evil -f {audio}"\n')
    with pytest.raises(ConfigError, match=r"serve\.dictation_cmd"):
        load(canopy_env.root, canopy_env.user_file)


def test_render_dictation_keeps_the_vocabulary_in_one_argument() -> None:
    vocabulary = "api, web. PROJ-1 it's {audio}; rm -rf /"
    argv = config.render_dictation("stt -f {audio} --prompt={vocabulary}", Path("/held/r.wav"), vocabulary)
    assert argv == ["stt", "-f", "/held/r.wav", f"--prompt={vocabulary}"]


def test_ticket_url_is_a_shared_template_with_the_key_once(canopy_env: CanopyEnv) -> None:
    assert load(canopy_env.root, canopy_env.user_file).tracker.ticket_url == ""
    template = "https://acme.atlassian.net/browse/{key}?focusedCommentId=1"
    canopy_env.append_shared(f'ticket_url = "{template}"\n')
    assert load(canopy_env.root, canopy_env.user_file).tracker.ticket_url == template


@pytest.mark.parametrize(
    "template",
    [
        "http://jira.example/browse/{key}",
        "https://jira.example/browse/KEY",
        "https://jira.example/{key}/{key}",
        "https://jira.example/browse/{id}-{key}",
        "https://jira.example/browse/{ key}",
        "javascript:alert(1)//{key}",
        "https://jira.example/browse/ {key}",
        "https://jira.example/" + "a" * 500 + "{key}",
    ],
)
def test_ticket_url_is_refused_unless_a_plain_https_template(canopy_env: CanopyEnv, template: str) -> None:
    canopy_env.append_shared(f'ticket_url = "{template}"\n')
    with pytest.raises(ConfigError, match=r"tracker\.ticket_url: Value error, must be empty, or a plain https://"):
        load(canopy_env.root, canopy_env.user_file)


def test_render_command_keeps_the_prompt_in_one_argument() -> None:
    prompt = "it's a `prompt` with $HOME; rm -rf / && echo {prompt} {definitions_dir}"
    rendered = render_command("opencode run --agent 'canopy overseer' {prompt}", prompt, Path("/defs"), "tick 1")
    assert rendered == config.Rendered(["opencode", "run", "--agent", "canopy overseer", prompt], None)


def test_render_command_writes_the_prompt_on_stdin_when_the_template_places_none() -> None:
    # Past Linux's 128 KiB for one argument, as a state block with many tickets' observations is.
    prompt = "x {title} {prompt}" * 20_000
    rendered = render_command("agent run --title={title}", prompt, Path("/defs"), "tick 1")
    assert rendered == config.Rendered(["agent", "run", "--title=tick 1"], prompt)


def test_render_command_fills_in_the_definitions_dir() -> None:
    template = "env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent canopy-worker {prompt}"
    argv = render_command(template, "do {definitions_dir}", Path("/state/runtime/abc"), "tick 1").argv
    assert argv[:2] == ["env", "OPENCODE_CONFIG_DIR=/state/runtime/abc"]
    assert argv[-1] == "do {definitions_dir}"


def test_render_command_fills_in_the_title_and_nothing_inside_the_prompt() -> None:
    template = "agent run --title={title} {prompt}"
    argv = render_command(template, "do {title}", Path("/defs"), "PROJ-1 implement: {prompt}").argv
    assert argv == ["agent", "run", "--title=PROJ-1 implement: {prompt}", "do {title}"]


def test_a_worker_template_runs_between_the_prefix_and_the_suffix() -> None:
    runtime = config.Runtime(
        worker_cmd_prefix="wrap --read {definitions_dir} --",
        worker_cmd_suffix="--log-level 'a b'",
    )
    argv = render_command(runtime.worker_template("agent {prompt}"), "do it", Path("/defs"), "PROJ-1 implement").argv
    assert argv == ["wrap", "--read", "/defs", "--", "agent", "do it", "--log-level", "a b"]
    assert config.Runtime().worker_template("agent {prompt}") == "agent {prompt}"


@pytest.mark.parametrize("key", ["worker_cmd_prefix", "worker_cmd_suffix"])
@pytest.mark.parametrize(
    ("value", "error"),
    [("wrap {prompt}", "must not contain {prompt}"), ("wrap 'open", "No closing quotation")],
)
def test_a_worker_prefix_or_suffix_places_no_prompt(canopy_env: CanopyEnv, key: str, value: str, error: str) -> None:
    canopy_env.write_user(
        canopy_env.user_file.read_text().replace("\n[runtime]\n", f'\n[runtime]\n{key} = "{value}"\n'),
    )
    with pytest.raises(ConfigError, match=re.escape(f"runtime.{key}: Value error, {error}")):
        load(canopy_env.root, canopy_env.user_file)


@pytest.mark.parametrize("key", ["overseer_cmd", "worker_cmd"])
def test_an_agent_template_without_the_definitions_dir_prints_its_replacement(canopy_env: CanopyEnv, key: str) -> None:
    old = f"opencode run --agent canopy-{key.removesuffix('_cmd')} {{prompt}}"
    text = re.sub(rf"^{key} = .*$", f"{key} = '{old}'", canopy_env.user_file.read_text(), flags=re.MULTILINE)
    canopy_env.write_user(text)
    with pytest.raises(ConfigError) as e:
        load(canopy_env.root, canopy_env.user_file)
    assert f"runtime.{key}: Value error, must contain {{definitions_dir}}" in str(e.value)
    assert f"'env OPENCODE_CONFIG_DIR={{definitions_dir}} {old}'" in str(e.value)


@pytest.mark.opencode1  # OpenCode 1's default templates
def test_the_default_templates_name_the_definitions_dir(canopy_env: CanopyEnv) -> None:
    canopy_env.write_user(
        "\n".join(line for line in canopy_env.user_file.read_text().splitlines() if "_cmd" not in line),
    )
    runtime = load(canopy_env.root, canopy_env.user_file).runtime
    for template in (runtime.overseer_cmd, runtime.worker_cmd):
        assert template.startswith("env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent canopy-")
    # One word, so even a title that read as an option could not be taken for one (DESIGN §13).
    for template in (
        runtime.overseer_cmd,
        runtime.worker_cmd,
        runtime.private_worker_cmd,
        runtime.plan_cmd,
        runtime.chore_cmd,
        runtime.review_cmd,
    ):
        # No `{prompt}`: canopy writes the prompt on stdin, past any limit on one argument (D023).
        assert config.PROMPT not in template
        assert template.endswith(" --title={title}")
        # Events, with the model's reasoning among them, so a transcript shows why a call did what it did (DESIGN §22).
        assert " --format json --thinking " in template


#: A command that runs canopy's chore agent.
CHORE_CMD: Final = "env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent canopy-chore {prompt}"


@pytest.mark.parametrize(
    ("tables", "where"),
    [
        (
            {"runtime": {"worker_cmd": "env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --format json --auto"}},
            "worker_cmd",
        ),
        (
            {"runtime": {"overseer_cmd": "env OPENCODE_CONFIG_DIR={definitions_dir} opencode --yolo run"}},
            "overseer_cmd",
        ),
        ({"runtime": {"worker_cmd_prefix": "wrap --dangerously-skip-permissions --"}}, "worker_cmd_prefix"),
        ({"runtime": {"worker_cmd_suffix": "--auto=true"}}, "worker_cmd_suffix"),
        (
            {"chores": {"triage": {"prompt": "~/triage.md", "every_minutes": 60, "cmd": f"{CHORE_CMD} --auto"}}},
            "chores.triage: Value error, cmd",
        ),
    ],
)
def test_a_command_that_approves_what_rules_would_ask_about_is_refused(
    canopy_env: CanopyEnv,
    tables: dict[str, object],
    where: str,
) -> None:
    """The rules of canopy's agents deny and never ask, and count on a run refusing what OpenCode asks about (D021).

    `--auto` and its aliases approve it instead, such as reading a `.env` file.
    """
    canopy_env.configure(canopy_env.user_file, tables)
    with pytest.raises(ConfigError) as e:
        load(canopy_env.root, canopy_env.user_file)
    assert where in str(e.value)
    assert "approve what an agent's rules would ask about" in str(e.value)


def test_under_runtime_sandbox_a_chore_command_of_its_own_is_not_wrapped_twice(canopy_env: CanopyEnv) -> None:
    """A chore's own `cmd` is wrapped too, so one that starts with the wrapper would start it twice."""
    chore = {"prompt": "~/deps.md", "every_minutes": 60, "cmd": f"canopy-sandbox chore -- {CHORE_CMD}"}
    canopy_env.configure(canopy_env.user_file, {"chores": {"deps": chore}})
    assert load(canopy_env.root, canopy_env.user_file).chores["deps"].cmd

    canopy_env.configure(canopy_env.user_file, {"runtime": {"sandbox": True}})
    with pytest.raises(ConfigError, match=r"chores\.deps\.cmd starts with canopy-sandbox, and runtime\.sandbox"):
        load(canopy_env.root, canopy_env.user_file)


@pytest.mark.parametrize("key", ["overseer_cmd", "chore_cmd", "worker_cmd_prefix"])
def test_under_runtime_sandbox_no_template_starts_with_the_wrapper(canopy_env: CanopyEnv, key: str) -> None:
    """The wrapper is added to every run, so a template that starts with it would start it twice."""
    default = getattr(config.Runtime(), key)
    command = "canopy-sandbox worker --" if key == "worker_cmd_prefix" else f"canopy-sandbox chore -- {default}"
    canopy_env.configure(canopy_env.user_file, {"runtime": {"sandbox": True, key: command}})
    with pytest.raises(ConfigError, match=rf"runtime\.{key} starts with canopy-sandbox, and runtime\.sandbox has"):
        load(canopy_env.root, canopy_env.user_file)


@pytest.mark.parametrize(
    ("key", "agent"),
    [
        ("worker_cmd", "canopy-worker"),
        ("private_worker_cmd", "canopy-worker-private"),
        ("plan_cmd", "canopy-planner"),
        ("chore_cmd", "canopy-chore"),
        ("review_cmd", "canopy-reviewer"),
    ],
)
@pytest.mark.parametrize("options", ["", " --format text", " --format"])
def test_an_agent_template_that_prints_no_events_is_refused(
    canopy_env: CanopyEnv,
    key: str,
    agent: str,
    options: str,
) -> None:
    """An agent reports its result by a tool call, which canopy reads from the events its run prints (DESIGN §13)."""
    template = f"env OPENCODE_CONFIG_DIR={{definitions_dir}} opencode run --agent {agent}{options}"
    canopy_env.configure(canopy_env.user_file, {"runtime": {key: template}})
    with pytest.raises(ConfigError) as e:
        load(canopy_env.root, canopy_env.user_file)
    assert f"runtime.{key}: Value error, must have OpenCode print its events" in str(e.value)
    assert "`--format json`" in str(e.value)


@pytest.mark.parametrize("key", ["worker_cmd", "private_worker_cmd", "plan_cmd", "chore_cmd", "review_cmd"])
def test_an_agent_template_may_ask_for_its_events_in_one_word(canopy_env: CanopyEnv, key: str) -> None:
    template = "env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --format=json {prompt}"
    canopy_env.configure(canopy_env.user_file, {"runtime": {key: template}})
    assert getattr(load(canopy_env.root, canopy_env.user_file).runtime, key) == template


def test_the_overseers_template_need_print_no_events(canopy_env: CanopyEnv) -> None:
    """Only the agents that report a result by a tool call must print their events; the overseer is not one."""
    template = "env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent canopy-overseer {prompt}"
    canopy_env.configure(canopy_env.user_file, {"runtime": {"overseer_cmd": template}})
    assert load(canopy_env.root, canopy_env.user_file).runtime.overseer_cmd == template


def test_a_chore_of_an_agent_of_the_operators_own_may_approve_what_its_rules_ask_about(canopy_env: CanopyEnv) -> None:
    """Its rules are the operator's, as its model is: canopy wrote no definition it could reach past."""
    cmd = "opencode run --agent sentry-triage --auto {prompt}"
    canopy_env.configure(
        canopy_env.user_file,
        {"chores": {"triage": {"prompt": "~/t.md", "every_minutes": 60, "cmd": cmd}}},
    )
    assert load(canopy_env.root, canopy_env.user_file).chores["triage"].cmd == cmd


def test_runtime_version_2_is_the_default_and_1_runs_opencode_1s_default_templates(canopy_env: CanopyEnv) -> None:
    """With no `runtime.version`, canopy runs OpenCode 2; the deprecated 1 runs OpenCode 1's own default templates."""
    canopy_env.write_user(
        "\n".join(
            line
            for line in canopy_env.user_file.read_text().splitlines()
            if "_cmd" not in line and not line.startswith("version")
        ),
    )
    runtime = load(canopy_env.root, canopy_env.user_file).runtime
    assert runtime.version == Version.TWO
    # Each on a private server of its own.
    for template in (runtime.overseer_cmd, runtime.worker_cmd, runtime.private_worker_cmd, runtime.plan_cmd):
        assert template.startswith(
            "env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --standalone --agent canopy-",
        )
    assert runtime.chore_cmd.startswith("env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --standalone ")
    canopy_env.configure(
        canopy_env.user_file,
        {"runtime": {"version": 1, "review_cmd": REVIEW_CMD}},
    )
    runtime = load(canopy_env.root, canopy_env.user_file).runtime
    assert runtime.version == Version.ONE
    # The one the operator set stays as they wrote it.
    for template in (runtime.overseer_cmd, runtime.worker_cmd, runtime.private_worker_cmd, runtime.plan_cmd):
        assert template.startswith("env OPENCODE_CONFIG_DIR={definitions_dir} opencode run --agent canopy-")
    assert runtime.review_cmd == REVIEW_CMD


@pytest.mark.parametrize("version", [3, "2", 0, True, 2.0])
def test_a_runtime_version_canopy_does_not_run_is_refused(canopy_env: CanopyEnv, version: object) -> None:
    canopy_env.configure(canopy_env.user_file, {"runtime": {"version": version}})
    with pytest.raises(ConfigError, match=r"runtime\.version"):
        load(canopy_env.root, canopy_env.user_file)


def test_a_providers_prompt_cache_lifetime_is_its_id_and_a_whole_number_with_a_unit(canopy_env: CanopyEnv) -> None:
    """`runtime.cache_ttl` is OpenCode 2's alone: with version 1 it would do nothing, so it is refused."""
    canopy_env.configure(canopy_env.user_file, {"runtime": {"version": 2, "cache_ttl": {"anthropic": "1h"}}})
    runtime = load(canopy_env.root, canopy_env.user_file).runtime
    assert (runtime.cache_ttl, runtime.question_hold_minutes) == ({"anthropic": "1h"}, 5)
    for bad in ({"anthropic": "1 h"}, {"anthropic": "0m"}, {"anthropic": "1w"}, {"a/b": "1h"}, {"anthropic": 60}):
        # Each in place of the last, whose keys a merge would keep.
        canopy_env.configure(canopy_env.user_file, {"runtime": {"cache_ttl": None}})
        canopy_env.configure(canopy_env.user_file, {"runtime": {"cache_ttl": bad}})
        with pytest.raises(ConfigError, match=r"runtime\.cache_ttl"):
            load(canopy_env.root, canopy_env.user_file)
    canopy_env.configure(canopy_env.user_file, {"runtime": {"cache_ttl": None}})
    canopy_env.configure(
        canopy_env.user_file,
        {"runtime": {"version": 1, "review_cmd": REVIEW_CMD, "cache_ttl": {"anthropic": "1h"}}},
    )
    with pytest.raises(ConfigError, match=r"needs runtime\.version 2"):
        load(canopy_env.root, canopy_env.user_file)


def test_xdg_config_home(tmp_path: Path) -> None:
    with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(tmp_path)}):
        assert config.user_config_path() == tmp_path / "canopy" / "config.toml"
    with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "", "HOME": str(tmp_path / "home")}):
        assert config.user_config_path() == tmp_path / "home" / ".config" / "canopy" / "config.toml"


def test_examples_are_valid(tmp_path: Path) -> None:
    (tmp_path / config.WORKSPACE_FILE_NAME).write_text((EXAMPLES / config.WORKSPACE_FILE_NAME).read_text())
    assert [r.name for r in workspace.load(tmp_path).repos] == ["api", "web"]
    cfg = load(tmp_path, EXAMPLES / "config.toml")
    with (EXAMPLES / "config.toml").open("rb") as f:
        assert list(cfg.tracker.labels) == tomllib.load(f)["tracker"]["labels"]


def test_empty_prompt_overrides_means_the_default(canopy_env: CanopyEnv) -> None:
    canopy_env.append_user('prompt_overrides = ""\n')
    cfg = load(canopy_env.root, canopy_env.user_file)
    assert cfg.paths.prompt_overrides == canopy_env.user_file.parent / "prompts"


@pytest.mark.parametrize(
    ("key", "value"),
    [("prompt_overrides", "prompts"), ("prompt_overrides", "."), ("worktree_include", "")],
)
def test_user_paths_must_not_resolve_against_the_workspace(canopy_env: CanopyEnv, key: str, value: str) -> None:
    # The working directory is the workspace; a relative path would let a shared one supply prompts (T7).
    text = canopy_env.user_file.read_text()
    text = re.sub(rf"^{key} = .*$", "", text, flags=re.MULTILINE) + f'{key} = "{value}"\n'
    canopy_env.write_user(text)
    with pytest.raises(ConfigError, match=rf"paths\.{key}: Value error, must be an absolute path or start with ~"):
        load(canopy_env.root, canopy_env.user_file)


def test_user_paths_expand_the_home_directory(canopy_env: CanopyEnv) -> None:
    canopy_env.append_user('prompt_overrides = "~/my-prompts"\n')
    paths = load(canopy_env.root, canopy_env.user_file).paths
    assert paths.prompt_overrides == canopy_env.home / "my-prompts"


def test_changed_names_the_keys_whose_values_differ_in_the_schemas_order(canopy_env: CanopyEnv) -> None:
    before = load(canopy_env.root, canopy_env.user_file)
    assert config.changed(before, before) == []
    canopy_env.append_user(
        "\n[serve]\nport = 9000\n\n[capacity]\nmax_workers = 3\n"
        '\n[chores.deps]\nprompt = "~/chores/deps.md"\nevery_minutes = 60\n',
    )
    after = load(canopy_env.root, canopy_env.user_file)
    # A table section is one key, whichever of its tables changed.
    assert config.changed(before, after) == ["capacity.max_workers", "serve.port", "chores"]
    assert config.changed(after, before) == ["capacity.max_workers", "serve.port", "chores"]


def test_the_private_file_wins_over_the_user_file_and_the_workspace_file(canopy_env: CanopyEnv) -> None:
    canopy_env.append_shared('\n[trust]\nbranch_prefix = "team/"\n')
    canopy_env.append_user('\n[trust]\nbranch_prefix = "mine/"\n')
    canopy_env.write_private(
        '[tracker]\nlabels = ["agent-ready-acme"]\nquery = "project = MINE"\n\n[trust]\nbranch_prefix = "acme/"\n',
    )
    cfg = load(canopy_env.root, canopy_env.user_file)
    assert cfg.tracker.labels == ("agent-ready-acme",)
    assert cfg.tracker.query == "project = MINE"
    assert cfg.trust.branch_prefix == "acme/"
    assert cfg.tracker.provider == "jira"  # from the workspace file, which nothing overrides
    assert "agent run" in cfg.runtime.worker_cmd  # from the user file, which the private file leaves alone


def test_a_private_key_in_the_workspace_file_names_the_private_file(canopy_env: CanopyEnv) -> None:
    canopy_env.append_shared("\n[serve]\nport = 9000\n")
    with pytest.raises(ConfigError) as e:
        load(canopy_env.root, canopy_env.user_file)
    assert str(e.value) == (
        f"{canopy_env.shared_file}: serve.port is private and cannot be set in the workspace file; set it in "
        f"{canopy_env.private_file}, or in {canopy_env.user_file} for every workspace"
    )


def test_retention_defaults_to_the_proposal_and_takes_zero_for_forever(canopy_env: CanopyEnv) -> None:
    assert load(canopy_env.root, canopy_env.user_file).retention == config.Retention(
        run_files_days=30,
        tick_files_days=7,
        journal_days=90,
        log_max_mib=50,
        log_keep=3,
        memory_days=30,
    )
    canopy_env.append_user("\n[retention]\nrun_files_days = 0\nlog_keep = 0\n")
    cfg = load(canopy_env.root, canopy_env.user_file)
    assert (cfg.retention.run_files_days, cfg.retention.log_keep) == (0, 0)


@pytest.mark.parametrize("value", ["-1", "true", '"30"', "1.5"])
def test_retention_takes_only_non_negative_integers(canopy_env: CanopyEnv, value: str) -> None:
    canopy_env.append_user(f"\n[retention]\njournal_days = {value}\n")
    with pytest.raises(ConfigError, match=r"retention\.journal_days"):
        load(canopy_env.root, canopy_env.user_file)


def test_the_workspace_file_cannot_shorten_retention(canopy_env: CanopyEnv) -> None:
    canopy_env.append_shared("\n[retention]\nrun_files_days = 1\n")
    with pytest.raises(ConfigError, match=r"retention\.run_files_days is private"):
        load(canopy_env.root, canopy_env.user_file)


def test_review_replies_and_the_vcs_source_default_to_drafting_and_canopys_own_programs(canopy_env: CanopyEnv) -> None:
    cfg = load(canopy_env.root, canopy_env.user_file)
    assert cfg.trust.review_replies == "approve"
    assert cfg.connect.vcs() == config.Source(kind="vcs", cmd="canopy-connect-github", post_cmd="canopy-post-github")
    assert list(cfg.connect.named()) == [TRACKER_SOURCE, config.DEFAULT_SOURCE]
    assert (cfg.connect.max_age_minutes, cfg.connect.every_minutes) == (30, 2)
    assert cfg.connect.ignore_comments == ()
    assert not cfg.connect.ignores("I looked at this")


def test_review_replies_and_sources_are_set_in_the_operators_files(canopy_env: CanopyEnv) -> None:
    canopy_env.write_user(canopy_env.user_file.read_text().replace(TRACKER_TOML, ""))
    canopy_env.append_user(
        '\n[trust]\nreview_replies = "post"\n\n[connect.sources.ghe]\nkind = "vcs"\n'
        'cmd = "ghe-read --host ghe.example.com"\ntimeout_minutes = 5\n'
        '\n[connect.sources.issues]\nkind = "tracker"\ncmd = "canopy-connect-github --repo acme/api"\n'
        'post_cmd = "canopy-post-github"\n',
    )
    cfg = load(canopy_env.root, canopy_env.user_file)
    assert cfg.trust.review_replies == "post"
    assert cfg.connect.vcs() == config.Source(kind="vcs", cmd="ghe-read --host ghe.example.com", timeout_minutes=5)
    assert cfg.connect.tracker() == config.Source(
        kind="tracker",
        cmd="canopy-connect-github --repo acme/api",
        post_cmd="canopy-post-github",
    )
    assert list(cfg.connect.named()) == ["issues", "ghe"]


@pytest.mark.parametrize(
    "toml",
    [
        pytest.param("", id="none"),
        pytest.param('\n[connect.sources.issues]\nkind = "tracker"\npost_cmd = "post"\n', id="posts only"),
        pytest.param('\n[connect.sources.ghe]\nkind = "vcs"\ncmd = "ghe-read"\n', id="a vcs source alone"),
    ],
)
def test_a_workspace_with_no_tracker_source_that_reads_is_refused(canopy_env: CanopyEnv, toml: str) -> None:
    """Config requires a tracker source with a cmd, since canopy reads no ticket any other way (DESIGN §30, §39)."""
    canopy_env.write_user(canopy_env.user_file.read_text().replace(TRACKER_TOML, "") + toml)
    with pytest.raises(ConfigError) as e:
        load(canopy_env.root, canopy_env.user_file)
    assert str(e.value) == f"connect: Value error, {config.TRACKER_REQUIRED}"
    assert main(["status"]) == 2


def test_a_private_files_sources_replace_the_user_files_so_they_name_the_tracker_source_too(
    canopy_env: CanopyEnv,
) -> None:
    """`connect.sources` is one key: the private file's table replaces the user file's whole, its tracker source too."""
    canopy_env.write_private('[connect.sources.ghe]\nkind = "vcs"\ncmd = "ghe-read"\n')
    with pytest.raises(ConfigError, match="a tracker source is required"):
        load(canopy_env.root, canopy_env.user_file)
    canopy_env.write_private(
        '[connect.sources.ghe]\nkind = "vcs"\ncmd = "ghe-read"\n'
        '\n[connect.sources.jira]\nkind = "tracker"\ncmd = "canopy-connect-jira --site acme.atlassian.net"\n',
    )
    assert list(load(canopy_env.root, canopy_env.user_file).connect.named()) == ["jira", "ghe"]


@pytest.mark.parametrize(
    ("value", "level"),
    [
        # The key was a switch first: an operator's file that set it reads as it did.
        (True, PlannerApproval.STRICT),
        (False, PlannerApproval.OFF),
        ("strict", PlannerApproval.STRICT),
        ("normal", PlannerApproval.NORMAL),
        ("lenient", PlannerApproval.LENIENT),
        ("off", PlannerApproval.OFF),
    ],
)
def test_planner_may_approve_is_a_level_and_reads_its_old_switch(
    canopy_env: CanopyEnv,
    value: object,
    level: PlannerApproval,
) -> None:
    assert load(canopy_env.root, canopy_env.user_file).policy.planner_may_approve is PlannerApproval.OFF
    canopy_env.configure(canopy_env.private_file, {"policy": {"planner_may_approve": value}})
    policy = load(canopy_env.root, canopy_env.user_file).policy
    assert policy.planner_may_approve is level
    assert policy.planner_approves() is (level is not PlannerApproval.OFF)


@pytest.mark.parametrize("value", ["sometimes", "true", 1, ""])
def test_a_level_planner_may_approve_does_not_have_is_refused(canopy_env: CanopyEnv, value: object) -> None:
    canopy_env.configure(canopy_env.private_file, {"policy": {"planner_may_approve": value}})
    with pytest.raises(ConfigError, match=r"policy\.planner_may_approve"):
        load(canopy_env.root, canopy_env.user_file)


def test_a_tick_runs_the_tracker_then_the_vcs_then_the_artifacts_then_the_slack_source(canopy_env: CanopyEnv) -> None:
    canopy_env.write_user(canopy_env.user_file.read_text().replace(TRACKER_TOML, ""))
    canopy_env.append_user(
        '\n[connect.sources.a-slack]\nkind = "slack"\ncmd = "canopy-connect-slack --channel C1"\noperators = ["U1A"]\n'
        '\n[connect.sources.a-feed]\nkind = "artifacts"\ncmd = "canopy-artifacts feed --store /s"\n'
        '\n[connect.sources.b-jira]\nkind = "tracker"\ncmd = "canopy-connect-jira --site acme.atlassian.net"\n'
        'operators = ["557058:f58131cb"]\n',
    )
    cfg = load(canopy_env.root, canopy_env.user_file)
    assert [(name, s.kind) for name, s in cfg.connect.named().items()] == [
        ("b-jira", "tracker"),
        ("github", "vcs"),
        ("a-feed", "artifacts"),
        ("a-slack", "slack"),
    ]
    assert cfg.connect.sources["a-slack"].operators == ("U1A",)
    # A tracker source's are account ids, whatever the tracker's shape: no Slack id is asked of them.
    assert cfg.connect.sources["b-jira"].operators == ("557058:f58131cb",)


@pytest.mark.parametrize(
    ("toml", "message"),
    [
        ('[trust]\nreview_replies = "draft"\n', r"trust\.review_replies"),
        ('[connect.sources.a]\nkind = "vcs"\npost_cmd = "post"\n', "a vcs source needs cmd"),
        ('[connect.sources.a]\nkind = "tracker"\n', "set cmd, post_cmd, or both"),
        ('[connect.sources.a]\nkind = "vcs"\ncmd = "read {prompt}"\n', "must not contain {prompt}"),
        ('[connect.sources.a]\nkind = "mail"\ncmd = "read"\n', r"connect\.sources\[a\]\[kind\]"),
        ("[connect]\nmax_age_minutes = 1\nevery_minutes = 2\n", "max_age_minutes must be at least every_minutes"),
        ('[connect.sources.A]\nkind = "vcs"\ncmd = "read"\n', "source name 'A' must match"),
        (
            '[connect.sources.a]\nkind = "vcs"\ncmd = "r"\n[connect.sources.b]\nkind = "vcs"\ncmd = "s"\n',
            "at most one source of each kind",
        ),
        (
            '[connect.sources.a]\nkind = "artifacts"\ncmd = "r"\n[connect.sources.b]\nkind = "artifacts"\ncmd = "s"\n',
            "at most one source of each kind",
        ),
        ('[connect.sources.a]\nkind = "artifacts"\npost_cmd = "post"\n', "an artifacts source needs cmd"),
        ('[connect.sources.a]\nkind = "artifacts"\ncmd = "r"\npost_cmd = "p"\n', "takes no post_cmd"),
        ('[connect.sources.a]\nkind = "slack"\ncmd = "r"\n', "a slack source needs cmd and operators"),
        ('[connect.sources.a]\nkind = "slack"\ncmd = "r"\noperators = ["U1A"]\npost_cmd = "p"\n', "takes no post_cmd"),
        ('[connect.sources.a]\nkind = "slack"\ncmd = "r"\noperators = ["@me"]\n', "is not a Slack user id"),
        (
            '[connect.sources.a]\nkind = "vcs"\ncmd = "r"\noperators = ["U1A"]\n',
            "operators is a slack or tracker source's",
        ),
    ],
)
def test_review_replies_and_sources_are_checked(canopy_env: CanopyEnv, toml: str, message: str) -> None:
    canopy_env.append_user("\n" + toml)
    with pytest.raises(ConfigError, match=message):
        load(canopy_env.root, canopy_env.user_file)


@pytest.mark.parametrize(
    "toml",
    ['[trust]\nreview_replies = "post"\n', '[connect.sources.a]\nkind = "vcs"\ncmd = "r"\n'],
)
def test_the_workspace_file_cannot_say_how_replies_go_or_what_reads_github(canopy_env: CanopyEnv, toml: str) -> None:
    canopy_env.append_shared("\n" + toml)
    with pytest.raises(ConfigError, match="is private and cannot be set in the workspace file"):
        load(canopy_env.root, canopy_env.user_file)


def test_a_private_file_and_no_user_file_runs(canopy_env: CanopyEnv) -> None:
    canopy_env.user_file.unlink()
    canopy_env.write_private(user_toml(canopy_env.runtime))
    assert load(canopy_env.root, canopy_env.user_file).tracker.labels == ("agent-ready-tester",)
    assert main(["status"]) == 0


def test_with_neither_config_file_the_error_names_the_private_file_and_init(canopy_env: CanopyEnv) -> None:
    canopy_env.user_file.unlink()
    with pytest.raises(ConfigError) as e:
        load(canopy_env.root, canopy_env.user_file)
    assert str(e.value) == (
        f"no config at {canopy_env.private_file} or {canopy_env.user_file}; run `canopy init` in the workspace"
    )


def test_a_validation_error_names_the_files_a_private_key_may_come_from(canopy_env: CanopyEnv) -> None:
    canopy_env.write_user(canopy_env.user_file.read_text().replace("labels = ", "# labels = "))
    with pytest.raises(ConfigError) as e:
        load(canopy_env.root, canopy_env.user_file)
    files = f"{canopy_env.private_file} or {canopy_env.user_file}"
    assert str(e.value) == f"missing required key tracker.labels; set it in {files}"

    canopy_env.write_private('[tracker]\nlabels = ["mine"]\n\n[capacity]\nmax_workers = -1\n')
    with pytest.raises(ConfigError, match=rf"^{re.escape(str(canopy_env.private_file))}: capacity\.max_workers: "):
        load(canopy_env.root, canopy_env.user_file)


@pytest.mark.parametrize("tracked", ["config.toml", "canopy.db"])
def test_a_state_directory_git_tracks_is_refused(canopy_env: CanopyEnv, tracked: str) -> None:
    """A `.canopy/` checked out of a shared workspace repository passes the permission check (D053), not this one."""
    canopy_env.write_private("# the operator's own\n")
    (canopy_env.state_dir / "canopy.db").write_bytes(b"")
    with mock.patch.dict(os.environ, HERMETIC_GIT):
        git("init", "--quiet", cwd=canopy_env.root)
        assert load(canopy_env.root, canopy_env.user_file).tracker.provider == "jira"  # untracked: fine

        git("add", "--force", f".canopy/{tracked}", cwd=canopy_env.root)
        with pytest.raises(ConfigError, match=rf"{re.escape(str(canopy_env.state_dir / tracked))} is tracked by git"):
            load(canopy_env.root, canopy_env.user_file)
        with contextlib.chdir(canopy_env.repo):
            assert main(["status"]) == 2

        git("rm", "--quiet", "--cached", f".canopy/{tracked}", cwd=canopy_env.root)
        assert load(canopy_env.root, canopy_env.user_file).tracker.provider == "jira"


def test_a_repository_git_cannot_read_is_refused(canopy_env: CanopyEnv) -> None:
    (canopy_env.root / ".git").mkdir()  # not a repository git reads: it cannot say what it tracks
    with mock.patch.dict(os.environ, HERMETIC_GIT), pytest.raises(ConfigError, match="git could not list"):
        load(canopy_env.root, canopy_env.user_file)


def test_a_symlinked_private_file_is_refused(canopy_env: CanopyEnv, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere.toml"
    elsewhere.write_text('[tracker]\nlabels = ["theirs"]\n')
    canopy_env.private_file.symlink_to(elsewhere)
    with pytest.raises(ConfigError, match="a symlink; canopy reads it only as a regular file of yours"):
        load(canopy_env.root, canopy_env.user_file)


@pytest.mark.parametrize("mode", [0o620, 0o602])
def test_a_private_file_others_can_write_is_refused(canopy_env: CanopyEnv, mode: int) -> None:
    canopy_env.write_private("# mine\n")
    canopy_env.private_file.chmod(mode)
    with pytest.raises(ConfigError, match="is not private to you"):
        load(canopy_env.root, canopy_env.user_file)
    canopy_env.private_file.chmod(0o644)  # others may read it: nothing in it is secret
    assert load(canopy_env.root, canopy_env.user_file).tracker.provider == "jira"


def test_someone_elses_private_file_is_refused(canopy_env: CanopyEnv) -> None:
    canopy_env.write_private("# theirs\n")
    with (
        mock.patch.object(os, "getuid", autospec=True, return_value=os.getuid() + 1),
        pytest.raises(ConfigError, match="is not private to you"),
    ):
        load(canopy_env.root, canopy_env.user_file)


def test_a_private_file_that_is_not_a_regular_file_is_refused(canopy_env: CanopyEnv) -> None:
    canopy_env.private_file.mkdir()
    with pytest.raises(ConfigError, match="is not private to you"):
        load(canopy_env.root, canopy_env.user_file)


def test_a_reload_takes_up_a_change_to_the_private_file(ctx: Context, canopy_env: CanopyEnv) -> None:
    canopy_env.write_private("[loop]\ninterval_minutes = 30\n")
    found = reread.load(ctx)
    assert found.changed == ("loop.interval_minutes",)
    assert found.config.loop.interval_minutes == 30


def test_two_workspaces_each_read_their_own_private_file(canopy_env: CanopyEnv, tmp_path: Path) -> None:
    other = tmp_path / "other"
    (other / ".canopy").mkdir(parents=True, mode=0o700)
    (other / config.WORKSPACE_FILE_NAME).write_text(SHARED_TOML)
    canopy_env.write_private('[tracker]\nlabels = ["acme-queue"]\n\n[serve]\nport = 8801\n')
    (other / ".canopy" / "config.toml").write_text('[tracker]\nlabels = ["other-queue"]\n\n[serve]\nport = 8802\n')

    acme, second = load(canopy_env.root, canopy_env.user_file), load(other, canopy_env.user_file)
    assert (acme.serve.port, acme.tracker.labels) == (8801, ("acme-queue",))
    assert (second.serve.port, second.tracker.labels) == (8802, ("other-queue",))


def test_a_relative_path_in_the_private_file_names_a_file_in_the_state_directory(canopy_env: CanopyEnv) -> None:
    canopy_env.write_private('[paths]\nworker_instructions = "worker-instructions.md"\nprompt_overrides = "~/p"\n')
    paths = load(canopy_env.root, canopy_env.user_file).paths
    assert paths.worker_instructions == canopy_env.state_dir / "worker-instructions.md"
    assert paths.prompt_overrides == canopy_env.home / "p"

    canopy_env.private_file.unlink()
    canopy_env.append_user('worker_instructions = "worker-instructions.md"\n')
    with pytest.raises(ConfigError, match=r"paths\.worker_instructions: Value error, must be an absolute path or"):
        load(canopy_env.root, canopy_env.user_file)


def test_artifacts_are_off_until_the_operator_names_a_store(canopy_env: CanopyEnv) -> None:
    artifacts = load(canopy_env.root, canopy_env.user_file).artifacts
    assert (artifacts.mcp_server, artifacts.publish_roles, artifacts.authorized_authors) == ("", (), ())
    assert artifacts.publishing() is None


def test_artifacts_name_a_store_and_the_workers_that_publish_to_it(canopy_env: CanopyEnv) -> None:
    canopy_env.write_private(
        '[artifacts]\nmcp_server = "louvre"\nnamespace = "canopy/operator"\n'
        'authorized_authors = ["u_ana", "u_raj"]\npublish_roles = ["worker"]\n',
    )
    artifacts = load(canopy_env.root, canopy_env.user_file).artifacts
    assert (artifacts.namespace, artifacts.authorized_authors) == ("canopy/operator", ("u_ana", "u_raj"))
    publishing = artifacts.publishing()
    assert publishing is not None
    assert (publishing.server, publishing.agents) == ("louvre", {"canopy-worker"})
    # A worker publishes and answers threads; the feed is for the source that reads comments back (DESIGN §38).
    assert "artifact_publish" in publishing.tools
    assert "comment_feed" not in publishing.tools


def test_a_store_no_role_publishes_to_is_one_no_agent_publishes_to(canopy_env: CanopyEnv) -> None:
    canopy_env.write_private('[artifacts]\nmcp_server = "louvre"\n')
    publishing = load(canopy_env.root, canopy_env.user_file).artifacts.publishing()
    assert publishing is not None
    assert publishing.agents == frozenset()


@pytest.mark.parametrize(
    "line",
    ['mcp_server = "louvre"', 'publish_roles = ["worker"]', 'authorized_authors = ["u_ana"]', 'namespace = "x"'],
)
def test_the_workspace_file_cannot_choose_who_publishes_or_whose_comments_count(
    canopy_env: CanopyEnv,
    line: str,
) -> None:
    canopy_env.append_shared(f"\n[artifacts]\n{line}\n")
    with pytest.raises(ConfigError, match=r"artifacts\.\w+ is private and cannot be set in the workspace file"):
        load(canopy_env.root, canopy_env.user_file)


@pytest.mark.parametrize(
    ("toml", "message"),
    [
        ('mcp_server = "louvre"\npublish_roles = ["planner"]', "'planner' cannot publish: the planner writes one file"),
        ('mcp_server = "louvre"\npublish_roles = ["worker-private"]', "a private ticket's worker never publishes"),
        ('mcp_server = "louvre"\npublish_roles = ["reviewer"]', "'reviewer' is not an agent that may publish"),
        ('mcp_server = "louvre"\npublish_roles = ["implement"]', "'implement' is not an agent that may publish"),
        ('mcp_server = "lou vre"', "must match"),
        ('authorized_authors = [""]', "artifacts.authorized_authors"),
    ],
)
def test_artifacts_are_checked(canopy_env: CanopyEnv, toml: str, message: str) -> None:
    canopy_env.write_private(f"[artifacts]\n{toml}\n")
    with pytest.raises(ConfigError, match=re.escape(message)):
        load(canopy_env.root, canopy_env.user_file)


def test_a_publishing_worker_gets_every_tool_of_the_stores_contract_but_its_feed() -> None:
    assert sorted(config.ARTIFACT_TOOLS) == sorted({t.name for t in store_tools.TOOLS} - {"comment_feed"})


def test_a_directory_sessions_exclude_names_is_expanded_from_home_without_a_trailing_slash(
    canopy_env: CanopyEnv,
) -> None:
    canopy_env.append_user("\n[sessions]\nsearch = 'titles'\nexclude = ['~/clients/', '/srv/*/scratch', '/']\n")

    listed = load(canopy_env.root, canopy_env.user_file).sessions

    assert (listed.search, listed.exclude) == ("titles", (f"{Path.home()}/clients", "/srv/*/scratch", "/"))


def test_an_ignored_comment_is_one_a_pattern_matches_whole_whatever_its_case(canopy_env: CanopyEnv) -> None:
    canopy_env.append_user("\n[connect]\nignore_comments = ['I looked at this[.!]?', 'ack(nowledged)?']\n")
    connect = load(canopy_env.root, canopy_env.user_file).connect
    assert connect.ignores("  i looked at this!\n")
    assert connect.ignores("Ack")
    assert not connect.ignores("I looked at this, and the retry is wrong.")
    assert not connect.ignores("I looked at this\nThe retry is wrong.")
    assert not connect.ignores("")
