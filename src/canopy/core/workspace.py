"""The workspace: the directory canopy runs from, the repositories its queue works in, and their pools (DESIGN §18).

A directory with a `canopy-workspace.toml` is a workspace. Its map names each repository, cloned at `repos/<name>`,
with a treehouse pool under `.treehouse/` and canopy's state under `.canopy/`. canopy runs only from a workspace, even
for one repository: it reads no config from a code repository (D016).

The map's `[workspace]` and `[repos]` tables are read here; its `[tracker]`, `[policy]`, and `[trust]` tables are the
shared config layer, read by `config.load`. Summaries and `MAP.md` are data, like ticket text: they help choose a
repository and authorize nothing. Clone URLs are read only by `canopy workspace sync`, never by a tick, and to make the
web UI's branch links. A branch URL is only ever a link.
"""

from __future__ import annotations

import fnmatch
import re
import tomllib
import urllib.parse
from collections.abc import Container, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Final, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictStr,
    ValidationError,
    field_validator,
    model_validator,
)

from canopy.core import hostgit, treehouse
from canopy.core.config import (
    WORKSPACE_FILE_NAME,
    WORKSPACE_MAP_TABLES,
    WORKSPACE_STATE_DIR,
    ConfigError,
    RepoName,
    link_template,
)
from canopy.infra import logs

MAP_FILE_NAME: Final = "MAP.md"
#: The shared config file earlier canopy read from a repository's root. It is never read now; finding one only adds a
#: hint to the error that there is no workspace (D016).
OLD_REPO_FILE_NAME: Final = "canopy.toml"
REPOS_DIR: Final = "repos"
POOLS_DIR: Final = ".treehouse"
DESKS_DIR: Final = "desks"
MAX_SUMMARY: Final = 200
#: The longest name of a check a repository's `checks` names: a connector's longest (DESIGN §30).
MAX_CHECK_NAME: Final = 200
#: The characters that make a key of a repository's `checks` a pattern of names: `*` matches any run of characters,
#: `?` any one.
CHECK_WILDCARDS: Final = "*?"
#: Where a repository's `branch_url` puts a branch's name.
BRANCH_NAME: Final = "{branch}"
#: A GitHub clone URL as `git clone` takes it: https (credentials allowed, and dropped), scp-style SSH, or ssh://, with
#: an optional `.git` and trailing slash. Its owner and repository name make the default `branch_url` (D115).
GITHUB_URL_RE: Final = re.compile(
    r"(?:https://(?:[^@/\s]+@)?|ssh://git@|git@)github\.com[/:]([A-Za-z0-9-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?",
    re.IGNORECASE,
)


class CheckRole(StrEnum):
    """What a check at a PR's head means to canopy, as its repository's map says (DESIGN §30). Unnamed, it is CI."""

    #: CI: it holds the PR at `ci_running` while pending, makes it `ci_red` failing, and has to pass.
    CI = "ci"
    #: It waits on a person, such as an ownership or deploy approval: shown with the checks, never CI.
    HUMAN = "human"
    #: It gates the merge itself, such as a merge queue's status, never green on an open PR: left out of the checks.
    MERGE = "merge"
    #: It only recommends, such as an optional manual test, pending until someone runs it: it never holds the PR at
    #: `ci_running`, and is shown apart from CI, whose failure, ended, is the operator's unless its map says CI's.
    ADVISORY = "advisory"
    #: Retired, or advisory with nothing worth showing: left out of the checks.
    IGNORE = "ignore"
    #: A job that only fans the others in, such as a required summary job, red whenever one of them is: left out of the
    #: checks, which count each failure once already, in the job that failed.
    ROLLUP = "rollup"


@dataclass(frozen=True)
class CheckRules:
    """The roles a repository's map gives its checks, and the CI checks it requires at a PR's head (DESIGN §30)."""

    #: The role of each check the map names, by its exact name or by a pattern of names (`CHECK_WILDCARDS`).
    roles: Mapping[str, CheckRole] = field(default_factory=dict[str, CheckRole])
    #: The CI checks, by exact name, a PR's head has to report before it passes its checks.
    required: AbstractSet[str] = frozenset()
    #: The keys of `roles` that name advisory checks whose failure, ended, counts as CI's (`failure = "ci"`).
    ci_failures: AbstractSet[str] = frozenset()

    def role(self, name: str) -> CheckRole:
        """Return the role of the check `name`.

        Its exact name wins. Otherwise the most specific pattern that matches it does: the one with the most characters
        other than wildcards, and of those the first in sorted order. A check nothing matches is CI.

        Returns:
            The role.
        """
        key = self._key(name)
        return CheckRole.CI if key is None else self.roles[key]

    def fails_ci(self, name: str) -> bool:
        """Return whether the check `name` failing is CI's to fix: a CI check, or an advisory one with `failure = "ci"`.

        Returns:
            Whether it makes the PR `ci_red`, and a worker may be sent to fix it.
        """
        key = self._key(name)
        return key is None or self.roles[key] is CheckRole.CI or key in self.ci_failures

    @property
    def not_ci(self) -> Container[str]:
        """The checks whose failure is not CI's, as a container of their names: `name in rules.not_ci`."""
        return _NotCi(self)

    def _key(self, name: str) -> str | None:
        # The key of `roles` that gives `name` its role, as `role` says, or None for a check none names.
        if name in self.roles:
            return name
        matched = [key for key in self.roles if _is_check_pattern(key) and _glob_matches(key, name)]
        if not matched:
            return None
        return min(matched, key=lambda key: (-sum(c not in CHECK_WILDCARDS for c in key), key))


def _is_check_pattern(key: str) -> bool:
    # Whether a key of a repository's `checks` is a pattern of names rather than one exact name.
    return any(c in CHECK_WILDCARDS for c in key)


def _glob_matches(pattern: str, name: str) -> bool:
    # Only the two wildcards, as a check's name may hold `[` or `\`, which `fnmatch` reads as a class or an escape. A
    # star gives up one more character each time what follows it fails, so a match takes at most the product of the
    # lengths, where a regular expression of many stars could backtrack for as long as the map's author liked.
    p = n = 0
    star, mark = -1, 0
    while n < len(name):
        # A star in the pattern is a wildcard even where the name holds a `*` too, so it is tried first.
        if p < len(pattern) and pattern[p] == "*":
            star, mark, p = p, n, p + 1
        elif p < len(pattern) and pattern[p] in {"?", name[n]}:
            p, n = p + 1, n + 1
        elif star >= 0:
            mark += 1
            p, n = star + 1, mark
        else:
            return False
    return all(c == "*" for c in pattern[p:])


@dataclass(frozen=True)
class _NotCi:
    """The names of the checks whose failure `rules` says is not CI's."""

    rules: CheckRules

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and not self.rules.fails_ci(name)


def _summary(value: str) -> str:
    if len(value) > MAX_SUMMARY or "\n" in value or "\r" in value:
        raise ValueError(f"must be one line of at most {MAX_SUMMARY} characters")
    return value


def url_error(value: str) -> str | None:
    """Say why `value` cannot be a map's clone URL, or None if it can.

    Returns:
        The reason, for an error message, or None.
    """
    # The URL reaches `git clone`'s argv after `--`; refusing a leading "-" and blanks keeps it one plain argument.
    if not value.strip() or value.startswith("-") or any(c.isspace() for c in value):
        return "must be a clone URL: not empty, no whitespace, not starting with '-'"
    return None


def _check_name(value: str) -> str:
    if not value.strip() or len(value) > MAX_CHECK_NAME or not value.isprintable():
        raise ValueError(f"must be a check's name: printable, 1 to {MAX_CHECK_NAME} characters")
    return value


def impact_path(value: str) -> str:
    """Check `value` as a path or pattern from a repository's root, as `high_impact_paths` and a checklist's take them.

    Returns:
        `value`, unchanged.

    Raises:
        ValueError: it is not one.
    """
    # Compared with the paths git names, which are from the root, by whole components (`canopy.reviews.impact`). A part
    # may hold `*` and `?`, or be `**`. `[`, `]`, and `\` are refused, so no entry is read as a class or an escape its
    # author did not mean, or meant one this does not read.
    parts = value.removesuffix("/").split("/")
    if (
        not value.isprintable()
        or value.startswith("/")
        or any(c in value for c in "[]\\")
        or any(p in {"", ".", ".."} or ("**" in p and p != "**") for p in parts)
    ):
        raise ValueError(
            "must be a path from the repository's root, such as '.agents/' or 'docs/TRUST_MODEL.md', or a pattern, "
            "such as '**/OWNERS' or 'services/*/migrations/': no leading '/', empty part, '.', or '..'; '*' and '?' "
            "within a part, '**' only as a whole part, and no '[', ']', or '\\'",
        )
    return value


def covers(entry: str, path: str) -> bool:
    """Return whether `entry`, a path or pattern `impact_path` takes, covers `path`, from the root as git names it.

    An entry covers the paths it matches and everything under them, compared by whole components: `.agents/` and
    `.agents` both cover `.agents/x.md`, and neither `.agentsrc`. Within a component `*` matches any run of characters
    and `?` one; a component `**` matches any number of components, none included, so `**/OWNERS` covers `OWNERS` and
    `services/billing/OWNERS`, and `services/*/migrations/` covers `services/billing/migrations/0001.py`.

    Returns:
        True when it does.
    """
    components = path.split("/")
    # Walks the parts once, keeping every count of components they can have matched so far, so a pattern with many
    # wildcards costs parts times components, never the backtracking of one regular expression over the whole path.
    # Any count left at the end is a prefix the pattern matches, and an entry covers everything under what it matches.
    reached = {0}
    for part in entry.removesuffix("/").split("/"):
        if part == "**":
            reached = set(range(min(reached), len(components) + 1))
        else:
            reached = {n + 1 for n in reached if n < len(components) and fnmatch.fnmatchcase(components[n], part)}
        if not reached:
            return False
    return True


def _url(value: str) -> str:
    error = url_error(value)
    if error is not None:
        raise ValueError(error)
    return value


class _Table(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, defer_build=True)


class _WorkspaceTable(_Table):
    name: RepoName | None = None


class _CheckTable(_Table):
    role: CheckRole = CheckRole.CI
    #: Whether a PR's head has to report it before the PR passes its checks: a CI check named exactly.
    required: StrictBool = False
    #: An advisory check's failure, ended: the operator's to see to, unset, or CI's, which a worker is sent to fix.
    failure: Literal["operator", "ci"] | None = None


class _RepoTable(_Table):
    url: Annotated[StrictStr, AfterValidator(_url)]
    summary: Annotated[StrictStr, AfterValidator(_summary)] = ""
    #: A branch's page on the repository's host, with {branch} where its name goes: the web UI links branches there
    #: (DESIGN §18). Unset means the one `url` gives on GitHub, if any; empty means no link.
    branch_url: Annotated[StrictStr, link_template(BRANCH_NAME)] | None = None
    #: The role of each check named, by its exact name or a pattern, and whether a PR's head has to report it; every
    #: other check is CI (DESIGN §30).
    checks: dict[Annotated[StrictStr, AfterValidator(_check_name)], CheckRole | _CheckTable] = {}
    #: Paths whose change makes a review high impact, beside CI's workflows, which no entry removes (DESIGN §21).
    high_impact_paths: tuple[Annotated[StrictStr, AfterValidator(impact_path)], ...] = ()
    #: Paths a tool writes, whose lines a run's change counts apart from those written by hand (DESIGN §45).
    generated_paths: tuple[Annotated[StrictStr, AfterValidator(impact_path)], ...] = ()
    #: Whether its host dismisses a PR's approvals when a commit is pushed to it (DESIGN §7). Most keep them.
    push_dismisses_approval: StrictBool = False

    @field_validator("checks")
    @classmethod
    def _check_tables(cls, checks: dict[str, CheckRole | _CheckTable]) -> dict[str, CheckRole | _CheckTable]:
        for key, check in checks.items():
            if not isinstance(check, _CheckTable):
                continue
            if check.failure is not None and check.role is not CheckRole.ADVISORY:
                raise ValueError(f"{key!r} is {check.role.value!r}: only an advisory check takes a failure policy")
            if not check.required:
                continue
            if _is_check_pattern(key):
                raise ValueError(f"{key!r} is a pattern: only a check named exactly can be required")
            if check.role is not CheckRole.CI:
                raise ValueError(f"{key!r} is {check.role.value!r}: only a CI check can be required")
        return checks

    def rules(self) -> CheckRules:
        """Return the roles its `checks` give, and the checks they require."""
        return CheckRules(
            roles={key: c if isinstance(c, CheckRole) else c.role for key, c in self.checks.items()},
            required=frozenset(key for key, c in self.checks.items() if isinstance(c, _CheckTable) and c.required),
            ci_failures=frozenset(
                key for key, c in self.checks.items() if isinstance(c, _CheckTable) and c.failure == "ci"
            ),
        )

    @model_validator(mode="before")
    @classmethod
    def _no_human_checks(cls, data: object) -> object:
        # The list `checks` replaced: an error that says what to write, not "extra inputs are not permitted".
        if isinstance(data, Mapping) and "human_checks" in data:
            raise ValueError(
                'human_checks was removed: name each of its checks in `checks` instead, as "NAME" = "human" under '
                "[repos.<name>.checks]",
            )
        return data


class _Map(_Table):
    workspace: _WorkspaceTable = Field(default_factory=_WorkspaceTable)
    repos: dict[RepoName, _RepoTable] = {}


@dataclass(frozen=True)
class Repo:
    """One repository in the map: its name, primary clone, clone URL, summary, and where its branches' pages are."""

    name: str
    path: Path
    url: str | None = None
    summary: str = ""
    branch_url: str = ""
    #: The role of each check its map names, by exact name or pattern, and the checks it requires: every other check
    #: is CI (DESIGN §30).
    checks: CheckRules = field(default_factory=CheckRules)
    #: The paths or patterns from the root, each covering what it matches and everything under it, whose change makes
    #: a review of this repository `high` impact. They add to `.github/workflows/`, which covers every repository
    #: (DESIGN §21).
    high_impact_paths: Sequence[str] = ()
    #: The paths or patterns from the root, each covering what it matches and everything under it (`covers`), that a
    #: tool writes: a run's change counts their lines apart from those written by hand, as it does a file the
    #: repository's `.gitattributes` or canopy's own list names (DESIGN §45).
    generated_paths: Sequence[str] = ()
    #: Whether its host dismisses a PR's approvals when a commit is pushed to it, so feedback on an approved PR may be
    #: left for the operator as `would_reset_approval`. Elsewhere an approval stands, and a fix after it is a push like
    #: any other (DESIGN §7).
    push_dismisses_approval: bool = False

    @property
    def cloned(self) -> bool:
        """Whether the primary clone is there. A tick never clones; `canopy workspace sync` does."""
        return (self.path / ".git").exists()


@dataclass(frozen=True)
class Workspace:
    """The root canopy runs from, its workspace file, and the repositories in it."""

    root: Path
    name: str
    repos: tuple[Repo, ...]
    map_file: Path

    @property
    def state_dir(self) -> Path:
        """Where the journal, locks, logs, and `attention.md` live: `.canopy/`, private to the operator."""
        return self.root.absolute() / WORKSPACE_STATE_DIR

    @property
    def map_prose(self) -> Path | None:
        """`MAP.md`, the prose the overseer reads about the repositories, if the workspace has one."""
        path = self.root / MAP_FILE_NAME
        return path if path.is_file() else None

    def repo(self, name: str | None) -> Repo | None:
        """Return the repository named `name`, or None if the map has none by that name."""
        if name is None:
            return None
        return next((r for r in self.repos if r.name == name), None)

    def run_repo(self, name: str | None) -> str | None:
        """The repository a run whose row names `name` ran in: a workspace of one records none, and means its one.

        Returns:
            `name`, or the one repository's name when `name` is None in a workspace of one, else None.
        """
        if name is None and len(self.repos) == 1:
            return self.repos[0].name
        return name

    def check_roles(self, name: str | None) -> CheckRules:
        """Return the roles repository `name` gives its checks: none for a repository the map does not have.

        Returns:
            The roles, and the checks it requires. Read a check's as `check_roles(name).role(check)`.
        """
        repo = self.repo(name)
        return repo.checks if repo is not None else CheckRules()

    def generated_paths(self, name: str | None) -> Sequence[str]:
        """Return the paths repository `name`'s map says a tool writes: none for a repository the map does not have.

        Returns:
            Its `generated_paths`.
        """
        repo = self.repo(name)
        return repo.generated_paths if repo is not None else ()

    def treehouse_pool(self, name: str | None) -> treehouse.Pool:
        """Return where treehouse runs for repository `name`'s pool.

        A workspace's pools are under its root, whichever `treehouse.toml` its repositories have. A repository with no
        clone gets the root as its working directory: `return` still finds a slot's pool from the slot's own path, so a
        run in it can be closed, though nothing new can be leased there.
        """
        repo = self.repo(name)
        clone = repo.path if repo is not None else (self.root / REPOS_DIR / name if name else None)
        # A clone the map no longer lists still has its pool, which sync empties before it removes the clone.
        cwd = clone if clone is not None and (clone / ".git").exists() else self.root
        return treehouse.Pool(cwd=cwd, root=self.root)


def map_schema() -> dict[str, Any]:
    """Return the JSON Schema of the workspace file's map tables, `[workspace]` and `[repos.<name>]`.

    Returns:
        The schema pydantic writes for them: an object of the two tables, its models in `$defs`.
    """
    return _Map.model_json_schema()


def default_name(root: Path) -> str:
    """Name a workspace after its directory, reduced to a valid repository name, when its map names none.

    Returns:
        The directory's name reduced by `reduce_name`, or `workspace` if nothing of it is left.
    """
    return reduce_name(root.name) or "workspace"


def reduce_name(text: str) -> str:
    """Reduce `text` to a valid repository name: lowercased, other characters made hyphens. Empty if nothing is left.

    Returns:
        The name, with no leading digits or hyphens and no trailing hyphens, or an empty string.
    """
    reduced = re.sub(r"[^a-z0-9-]+", "-", text.lower()).strip("-")
    return reduced.lstrip("0123456789-")


def find_root(start: Path) -> Path | None:
    """Return the nearest directory at or above `start` holding a workspace file, or None."""
    start = start.resolve()
    for d in (start, *start.parents):
        if (d / WORKSPACE_FILE_NAME).is_file():
            return d
    return None


def find(start: Path) -> Workspace:
    """Return the workspace `start` is in: the one whose workspace file is nearest above it.

    Raises:
        ConfigError: there is none, or the workspace file does not load.
    """
    root = find_root(start)
    if root is None:
        raise ConfigError(no_workspace_message(start))
    return load(root)


def no_workspace_message(start: Path) -> str:
    """Say there is no workspace at or above `start`, and how to make one.

    Returns:
        The error message, with a hint to move an old `canopy.toml`'s keys when the checkout has one.
    """
    message = (
        f"no {WORKSPACE_FILE_NAME} here or above; canopy runs from a workspace. In an empty directory, run "
        f"`canopy init --provider <tracker> <clone URL>...` to make one."
    )
    old = old_repo_file(start)
    if old is not None:
        message += f"\n{old} is not read: move its keys to {WORKSPACE_FILE_NAME} in the workspace (D016)."
    return message


def old_repo_file(start: Path) -> Path | None:
    """The `canopy.toml` at the root of the checkout `start` is in, if there is one. It is never read (D016).

    Returns:
        The file's path, or None if `start` is in no checkout or its root has no such file.
    """
    checkout = hostgit.git_root(start)
    path = checkout / OLD_REPO_FILE_NAME if checkout is not None else None
    return path if path is not None and path.is_file() else None


def load(root: Path) -> Workspace:
    """Read the map of the workspace at `root`.

    Returns:
        The workspace, named by its map or after its directory, with each repository the map lists.

    Raises:
        ConfigError: the workspace file is missing, not TOML, or its map is invalid. The message names the file.
    """
    path = root / WORKSPACE_FILE_NAME
    try:
        with path.open("rb") as f:
            doc = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from e
    except OSError as e:
        raise ConfigError(f"{path}: {e.strerror}") from e
    try:
        parsed = _Map.model_validate({k: v for k, v in doc.items() if k in WORKSPACE_MAP_TABLES})
    except ValidationError as e:
        errors = [f"{path}: {'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in e.errors()]
        raise ConfigError("\n".join(errors)) from e
    repos = tuple(
        Repo(
            name=name,
            path=root / REPOS_DIR / name,
            url=table.url,
            summary=table.summary,
            branch_url=github_branch_url(table.url) if table.branch_url is None else table.branch_url,
            checks=table.rules(),
            high_impact_paths=table.high_impact_paths,
            generated_paths=table.generated_paths,
            push_dismisses_approval=table.push_dismisses_approval,
        )
        for name, table in sorted(parsed.repos.items())
    )
    return Workspace(root=root, name=parsed.workspace.name or default_name(root), repos=repos, map_file=path)


def github_branch_url(url: str) -> str:
    """The branch link template a GitHub clone URL implies, for a repository whose map sets no `branch_url` (D115).

    Returns:
        `https://github.com/OWNER/REPO/tree/{branch}`, or an empty string, meaning no link, for any other URL.
    """
    match = GITHUB_URL_RE.fullmatch(url)
    if match is None or match[2] in {".", ".."}:
        return ""
    return f"https://github.com/{match[1]}/{match[2]}/tree/{BRANCH_NAME}"


def github_lines_url(url: str, commit: str, path: str, first: int, last: int) -> str:
    """The GitHub page that shows lines `first` to `last` of the file at `path` in `commit`, from a clone URL (D115).

    Returns:
        The address, which stays right as the branch moves, or an empty string, meaning no link, for any other URL.
    """
    match = GITHUB_URL_RE.fullmatch(url)
    if match is None or match[2] in {".", ".."}:
        return ""
    lines = f"L{first}" if first == last else f"L{first}-L{last}"
    return f"https://github.com/{match[1]}/{match[2]}/blob/{commit}/{urllib.parse.quote(path)}#{lines}"


def ensure_state_dir(state_dir: Path) -> None:
    """Create the state directory readable only by the operator, and refuse one canopy did not make.

    A workspace's state is inside its root, which may be a checkout of a shared repository. A `.canopy/` that came from
    the checkout could hold agent definitions or a journal someone else wrote, so it must be the operator's own and
    closed to everyone else, as canopy creates it (DESIGN §18).

    Raises:
        ConfigError: the workspace's state directory is not private to the operator.
    """
    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    if logs.private_dir(state_dir):
        return
    raise ConfigError(
        f"{state_dir} is not private to you: canopy creates it as a directory only you can read, and this one is a "
        f"symlink, someone else's, or open to others. If it came from a checkout, remove it; canopy recreates it.",
    )
