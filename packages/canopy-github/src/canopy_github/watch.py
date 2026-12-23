"""Reading a watch's PRs as facts only, many to a query (DESIGN §21, ROADMAP M77).

A watch is a search the operator names; canopy ranks its PRs from what this reads of each, and no model reads them. So
each PR's line holds facts and no text its author wrote beyond names: who opened it, its head and state, whether it is
a draft, who was asked to review it and who has, its size, the paths it changes up to `MAX_PATHS`, and how many of the
checks at its head passed, failed, or are still running. Never its title, its description, a review's or a comment's
text, or its diff.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final

from canopy_github import Client, GitHubError, Ref, Reply, error_types, items, login, more, number, obj, refusal, text

#: PRs one query reads: each asks for a page of paths, reviews, requests, and checks, some 400 nodes.
BATCH: Final = 50
#: The most paths a PR's line names; one that changes more is marked so, its first `MAX_PATHS` named.
MAX_PATHS: Final = 100
#: The longest path a line names whole: a longer one is cut there, and the line marked as one whose paths are not all
#: named, so no PR's paths make a line too long to read.
MAX_PATH: Final = 500
#: The most review requests and reviewers a PR's line names; a PR with more is not read whole.
MAX_PEOPLE: Final = 100
#: How a completed check ends red, as canopy reads one (DESIGN §30): the rest pass, but one GitHub left `stale`.
FAILED: Final = frozenset({"failure", "error", "cancelled", "timed_out", "action_required", "startup_failure"})
#: A commit status's state, as a check's: completed or not, and how.
_STATUS_STATES: Final[Mapping[str, tuple[bool, str | None]]] = {
    "EXPECTED": (False, None),
    "PENDING": (False, None),
    "SUCCESS": (True, "success"),
    "FAILURE": (True, "failure"),
    "ERROR": (True, "error"),
}

_CONTEXTS: Final = """
fragment WatchedContexts on StatusCheckRollupContextConnection {
  pageInfo { hasNextPage endCursor }
  nodes {
    __typename
    ... on CheckRun { status conclusion }
    ... on StatusContext { state }
  }
}
"""

_WATCHED: Final = (
    """
fragment Watched on PullRequest {
  state isDraft headRefOid createdAt reviewDecision additions deletions changedFiles
  author { __typename login }
  files(first: 100) { pageInfo { hasNextPage } nodes { path } }
  reviewRequests(first: 100) {
    pageInfo { hasNextPage }
    nodes {
      requestedReviewer {
        __typename
        ... on User { login }
        ... on Bot { login }
        ... on Mannequin { login }
        ... on Team { combinedSlug }
      }
    }
  }
  latestReviews(first: 100) {
    pageInfo { hasNextPage }
    nodes { state author { __typename login } commit { oid } }
  }
  timelineItems(itemTypes: [READY_FOR_REVIEW_EVENT], last: 1) { nodes { ... on ReadyForReviewEvent { createdAt } } }
  commits(last: 1) { nodes { commit { id statusCheckRollup { contexts(first: 100) { ...WatchedContexts } } } } }
}
"""
    + _CONTEXTS
)

_MORE_CONTEXTS: Final = (
    """
query WatchedContexts($id: ID!, $after: String) {
  node(id: $id) { ... on Commit { statusCheckRollup { contexts(first: 100, after: $after) { ...WatchedContexts } } } }
}
"""
    + _CONTEXTS
)


def watched(client: Client, refs: Sequence[Ref]) -> dict[str, Mapping[str, object] | GitHubError]:
    """Read each of `refs`, all on `client`'s host, as a `watched` line, `BATCH` to a query.

    Returns:
        Each PR's line, or why it could not be read, by its URL.
    """
    found: dict[str, Mapping[str, object] | GitHubError] = {}
    for start in range(0, len(refs), BATCH):
        chunk = refs[start : start + BATCH]
        try:
            reply = client.ask(_batch(len(chunk)), _variables(chunk))
        except GitHubError as e:
            found.update((ref.url, e) for ref in chunk)
            continue
        for i, ref in enumerate(chunk):
            try:
                found[ref.url] = _line(client, ref, _aliased(reply, f"w{i}", ref))
            except GitHubError as e:
                found[ref.url] = e
    return found


def _aliased(reply: Reply, alias: str, ref: Ref) -> Mapping[str, object]:
    """The PR under `alias` in a batch's reply.

    Returns:
        The PR's node.

    Raises:
        GitHubError: An error the reply carries is about it, or about no one PR, or GitHub returned no such PR.
    """
    errors = [e for e in reply.errors if _about(e, alias)]
    if errors:
        raise GitHubError(refusal(errors), certain=True, types=error_types(errors))
    repository = obj(reply.data.get(alias), f"repository {ref.owner}/{ref.name}")
    return obj(repository.get("pullRequest"), f"pull request {ref.url}")


def _batch(count: int) -> str:
    params = ", ".join(f"$o{i}: String!, $n{i}: String!, $k{i}: Int!" for i in range(count))
    fields = "\n".join(
        f"  w{i}: repository(owner: $o{i}, name: $n{i}) {{ pullRequest(number: $k{i}) {{ ...Watched }} }}"
        for i in range(count)
    )
    return f"query Watched({params}) {{\n{fields}\n}}\n{_WATCHED}"


def _variables(refs: Sequence[Ref]) -> dict[str, object]:
    found: dict[str, object] = {}
    for i, ref in enumerate(refs):
        found |= {f"o{i}": ref.owner, f"n{i}": ref.name, f"k{i}": ref.number}
    return found


def _about(error: Mapping[str, object], alias: str) -> bool:
    # An error with no path is about the whole query, so about every PR in it.
    path = error.get("path")
    return not isinstance(path, list) or not path or path[0] == alias


def _line(client: Client, ref: Ref, pr: Mapping[str, object]) -> Mapping[str, object]:
    """The PR's `watched` line.

    Returns:
        The line.

    Raises:
        GitHubError: It has more review requests or reviewers than a line names, or a page of its checks failed.
    """
    requests = obj(pr.get("reviewRequests"), "reviewRequests")
    reviews = obj(pr.get("latestReviews"), "latestReviews")
    for what, connection in (("review requests", requests), ("reviewers", reviews)):
        if obj(connection.get("pageInfo"), "pageInfo").get("hasNextPage") is True:
            raise GitHubError(f"it has more than {MAX_PEOPLE} {what}", certain=True)
    files = obj(pr.get("files"), "files")
    paths = [path for node in items(files.get("nodes")) if (path := text(node.get("path"))) is not None]
    state, decision = text(pr.get("state")), text(pr.get("reviewDecision"))
    draft = pr.get("isDraft") is True
    return {
        "kind": "watched",
        "url": ref.url,
        "repository": f"{ref.owner}/{ref.name}",
        "number": ref.number,
        "author": login(pr.get("author")),
        "head_sha": text(pr.get("headRefOid")),
        "state": state.lower() if state else None,
        "draft": draft,
        "created_at": text(pr.get("createdAt")),
        "ready_at": None if draft else _ready(pr),
        "review_decision": decision.lower() if decision else None,
        "requested": [who for node in items(requests.get("nodes")) if (who := _requested(node)) is not None],
        "reviews": [_review(node) for node in items(reviews.get("nodes"))],
        "additions": _count(pr.get("additions")),
        "deletions": _count(pr.get("deletions")),
        "files": _count(pr.get("changedFiles")),
        "paths": [path[:MAX_PATH] for path in paths[:MAX_PATHS]],
        "paths_complete": obj(files.get("pageInfo"), "pageInfo").get("hasNextPage") is not True
        and all(len(path) <= MAX_PATH for path in paths),
        "checks": _checks(client, pr),
    }


def _ready(pr: Mapping[str, object]) -> str | None:
    # A PR opened ready has no ready event: it was ready when it was opened.
    events = items(obj(pr.get("timelineItems"), "timelineItems").get("nodes"))
    return next((at for event in events if (at := text(event.get("createdAt"))) is not None), None) or text(
        pr.get("createdAt"),
    )


def _requested(node: Mapping[str, object]) -> str | None:
    """Who a review request asks: a person's login, or a team as `ORG/SLUG`.

    Returns:
        The name; None for a request whose reviewer GitHub does not show.
    """
    reviewer = node.get("requestedReviewer")
    if not isinstance(reviewer, dict):
        return None
    fields = obj(reviewer, "requestedReviewer")
    if fields.get("__typename") == "Team":
        return text(fields.get("combinedSlug"))
    return login(fields)


def _review(node: Mapping[str, object]) -> Mapping[str, object]:
    state = text(node.get("state"))
    commit = node.get("commit")
    return {
        "author": login(node.get("author")),
        "state": state.lower() if state else None,
        "commit": text(obj(commit, "commit").get("oid")) if isinstance(commit, dict) else None,
    }


def _count(value: object) -> int:
    # GitHub counts nothing as 0, which `number` reads as no number.
    return number(value) or 0


def _checks(client: Client, pr: Mapping[str, object]) -> Mapping[str, int]:
    """How many of the contexts at the PR's head passed, failed, or have not finished, every page of them.

    Returns:
        The three counts; all 0 for a head nothing has written a check or a status on.
    """
    commits = items(obj(pr.get("commits"), "commits").get("nodes"))
    commit: Mapping[str, object] = obj(commits[-1].get("commit"), "commit") if commits else {}
    rollup = commit.get("statusCheckRollup")
    counts = {"passed": 0, "failed": 0, "pending": 0}
    if not isinstance(rollup, dict):
        return counts
    first = obj(obj(rollup, "statusCheckRollup").get("contexts"), "contexts")
    commit_id = text(commit.get("id")) or ""

    def after(cursor: str) -> Mapping[str, object]:
        found = obj(client.query(_MORE_CONTEXTS, {"id": commit_id, "after": cursor}).get("node"), "commit")
        return obj(obj(found.get("statusCheckRollup"), "statusCheckRollup").get("contexts"), "contexts")

    for node in more(first, after):
        if node.get("__typename") == "StatusContext":
            completed, conclusion = _STATUS_STATES.get(text(node.get("state")) or "", (False, None))
        else:
            completed = text(node.get("status")) == "COMPLETED"
            found = text(node.get("conclusion"))
            conclusion = found.lower() if found else None
        if not completed:
            counts["pending"] += 1
        elif conclusion in FAILED:
            counts["failed"] += 1
        elif conclusion != "stale":
            counts["passed"] += 1
    return counts
