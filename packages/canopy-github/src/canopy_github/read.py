"""Reading PRs whole, many to a query, each page of each.

Each PR's state, labels, and times, the checks at its head, its reviews, its review threads with every comment, and
the comments on its conversation.
`canopy-connect-github` prints what this reads; `canopy-post-github` reads the threads to find the one each reply
answers.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from canopy_github import (
    Client,
    GitHubError,
    Ref,
    Reply,
    ServerError,
    backward,
    cut,
    error_types,
    items,
    login,
    more,
    number,
    obj,
    pages,
    parse_time,
    refusal,
    text,
)


@dataclass(frozen=True)
class Pages:
    """How many of a PR's heaviest nodes one query asks for: its review threads, their comments, and its reviews."""

    #: Review threads a page, each with its first page of comments.
    threads: int
    #: Comments in a thread's first page, and reviews and conversation comments in the PR's.
    comments: int

    def variables(self) -> dict[str, object]:
        """The variables of a query that asks for these pages.

        Returns:
            The variables, by name.
        """
        return {"threads": self.threads, "comments": self.comments}


#: The pages a PR is read in.
PAGES: Final = Pages(threads=50, comments=100)
#: The pages a PR is read in once GitHub could not answer a query of it alone in `PAGES`, as it cannot one too heavy to
#: run within its time limit: some 240 comments and reviews a query rather than 5,200. Later pages bring the rest, so
#: the PR is read as whole.
SMALL_PAGES: Final = Pages(threads=10, comments=20)
#: PRs one query reads: GitHub refuses a query that could return more than 500,000 nodes, and each PR asks for some
#: 5,500 (`PAGES`' 50 threads of 100 comments, and a page each of reviews, conversation comments, labels, checks, and
#: timeline events).
BATCH: Final = 20
#: The most labels a PR's line carries: canopy refuses a line with more, so a PR with more is not read whole.
MAX_LABELS: Final = 100
#: The longest link a `check` line carries: canopy refuses a line with a longer one.
MAX_URL: Final = 2000
#: A check's description is cut to this, so its writer cannot make the line too long to read; canopy cuts it shorter.
MAX_DESCRIPTION: Final = 1000

_REVIEW: Final = """
fragment Review on PullRequestReview {
  id fullDatabaseId state submittedAt createdAt body url author { __typename login }
}
"""

_COMMENT: Final = """
fragment ThreadComment on PullRequestReviewComment {
  id fullDatabaseId body createdAt url author { __typename login } pullRequestReview { fullDatabaseId }
}
"""

_PR_COMMENT: Final = """
fragment PrComment on IssueComment {
  id fullDatabaseId body createdAt url author { __typename login }
}
"""

_THREAD: Final = (
    """
fragment Thread on PullRequestReviewThread {
  id path line diffSide isOutdated isResolved
  comments(first: $comments) { pageInfo { hasNextPage endCursor } nodes { ...ThreadComment } }
}
"""
    + _COMMENT
)

#: Every named context, a check run or a commit status: never the combined status, which stops at 30 (DESIGN §30).
_CONTEXTS: Final = """
fragment Contexts on StatusCheckRollupContextConnection {
  pageInfo { hasNextPage endCursor }
  nodes {
    __typename
    ... on CheckRun { name status conclusion databaseId detailsUrl url title }
    ... on StatusContext { context state targetUrl description }
  }
}
"""

#: The timeline events a PR's ready and review-requested times are read from, read from the newest, as the latest ready
#: event matters and nothing before it does.
_EVENTS: Final = "itemTypes: [READY_FOR_REVIEW_EVENT, REVIEW_REQUESTED_EVENT], last: 100"
_TIMELINE: Final = """
fragment Timeline on PullRequestTimelineItemsConnection {
  pageInfo { hasPreviousPage startCursor }
  nodes { __typename ... on ReadyForReviewEvent { createdAt } ... on ReviewRequestedEvent { createdAt } }
}
"""

_PULL: Final = (
    f"""
fragment Pull on PullRequest {{
  id url number title state isDraft headRefOid baseRefName mergeable mergeStateStatus createdAt mergedAt closedAt
  author {{ __typename login }}
  labels(first: 100) {{ pageInfo {{ hasNextPage endCursor }} nodes {{ name }} }}
  reviews(first: $comments) {{ pageInfo {{ hasNextPage endCursor }} nodes {{ ...Review }} }}
  reviewThreads(first: $threads) {{ pageInfo {{ hasNextPage endCursor }} nodes {{ ...Thread }} }}
  comments(first: $comments) {{ pageInfo {{ hasNextPage endCursor }} nodes {{ ...PrComment }} }}
  commits(last: 1) {{ nodes {{ commit {{ id oid statusCheckRollup {{ contexts(first: 100) {{ ...Contexts }} }} }} }} }}
  timelineItems({_EVENTS}) {{ ...Timeline }}
}}
"""
    + _REVIEW
    + _THREAD
    + _PR_COMMENT
    + _CONTEXTS
    + _TIMELINE
)

_REVIEWS: Final = (
    """
query Reviews($id: ID!, $after: String) {
  node(id: $id) {
    ... on PullRequest { reviews(first: 100, after: $after) { pageInfo { hasNextPage endCursor } nodes { ...Review } } }
  }
}
"""
    + _REVIEW
)

_PR_COMMENTS: Final = (
    """
query PrComments($id: ID!, $after: String) {
  node(id: $id) {
    ... on PullRequest {
      comments(first: 100, after: $after) { pageInfo { hasNextPage endCursor } nodes { ...PrComment } }
    }
  }
}
"""
    + _PR_COMMENT
)

_THREADS: Final = (
    """
query Threads($owner: String!, $name: String!, $number: Int!, $after: String, $threads: Int!, $comments: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviewThreads(first: $threads, after: $after) { pageInfo { hasNextPage endCursor } nodes { ...Thread } }
    }
  }
}
"""
    + _THREAD
)

_THREAD_COMMENTS: Final = (
    """
query ThreadComments($id: ID!, $after: String) {
  node(id: $id) {
    ... on PullRequestReviewThread {
      comments(first: 100, after: $after) { pageInfo { hasNextPage endCursor } nodes { ...ThreadComment } }
    }
  }
}
"""
    + _COMMENT
)

_MORE_CONTEXTS: Final = (
    """
query Contexts($id: ID!, $after: String) {
  node(id: $id) { ... on Commit { statusCheckRollup { contexts(first: 100, after: $after) { ...Contexts } } } }
}
"""
    + _CONTEXTS
)

_MORE_TIMELINE: Final = (
    f"""
query Timeline($id: ID!, $before: String) {{
  node(id: $id) {{ ... on PullRequest {{ timelineItems({_EVENTS}, before: $before) {{ ...Timeline }} }} }}
}}
"""
    + _TIMELINE
)

#: A commit status's state, as a check's status and conclusion: one expected is one no context has written yet.
_STATUS_STATES: Final[Mapping[str, tuple[str, str | None]]] = {
    "EXPECTED": ("pending", None),
    "PENDING": ("pending", None),
    "SUCCESS": ("completed", "success"),
    "FAILURE": ("completed", "failure"),
    "ERROR": ("completed", "error"),
}


@dataclass(frozen=True)
class Thread:
    """A review thread: its node id, where it is, and its comments' lines, oldest first."""

    id: str
    comments: tuple[Mapping[str, object], ...]


@dataclass(frozen=True)
class Pulled:
    """One PR as read: its lines, the `pr` line first, or why it was not read whole."""

    lines: Sequence[Mapping[str, object]] = ()
    error: GitHubError | None = None


def pull_requests(client: Client, refs: Sequence[Ref]) -> dict[str, Pulled]:
    """Read each of `refs`, all on `client`'s host, whole: `BATCH` to a query, then any page past each one's first.

    The lines are DESIGN §30's: ids, states, times, and bodies cut at `MAX_BODY`, never a diff or a log. A PR GitHub
    does not return, or one a later page of fails, is not read whole, and the rest still are. A query GitHub answers
    with a server error is not sent again as it was, as one too heavy to answer in time would fail each time: a query
    of many PRs is read again in halves, and one of a lone PR in `SMALL_PAGES`, which alone is sent again.

    Returns:
        Each PR's read, by its URL.
    """
    found: dict[str, Pulled] = {}
    for start in range(0, len(refs), BATCH):
        chunk = refs[start : start + BATCH]
        found |= _read(client, chunk, _ask(client, chunk, PAGES))
    return found


def threads(client: Client, ref: Ref) -> list[Thread]:
    """Every review thread of `ref`, each with every comment.

    Returns:
        The threads, in GitHub's order.

    Raises:
        GitHubError: GitHub refused a page, could not be reached, or has no such PR.
    """
    return list(_threads(client, ref, None, PAGES))


def _ask(client: Client, refs: Sequence[Ref], sizes: Pages) -> Reply | GitHubError:
    # A batch's halves, or a lone PR's smaller pages, are its new tries: sending it again as it was would spend the
    # connector's time on what may fail each time.
    try:
        return client.ask(_batch(len(refs)), _variables(refs) | sizes.variables(), retry=sizes == SMALL_PAGES)
    except GitHubError as e:
        return e


def _read(
    client: Client,
    refs: Sequence[Ref],
    reply: Reply | GitHubError,
    *,
    sizes: Pages = PAGES,
    split: bool = True,
) -> dict[str, Pulled]:
    """Each of `refs` from the reply to the query that read them in `sizes`, or, for a server error, read again.

    A server error to a query in `PAGES` reads its PRs again, in halves, or, for a lone PR, in `SMALL_PAGES`, unless
    `split` is false.

    Returns:
        Each PR's read, by its URL.
    """
    if split and isinstance(reply, ServerError) and sizes == PAGES:
        if len(refs) > 1:
            return _halves(client, refs)
        return _read(client, refs, _ask(client, refs, SMALL_PAGES), sizes=SMALL_PAGES)
    if isinstance(reply, GitHubError):
        return {ref.url: Pulled(error=reply) for ref in refs}
    found: dict[str, Pulled] = {}
    for alias, ref in zip(_aliases(len(refs)), refs, strict=True):
        try:
            found[ref.url] = Pulled(_pull(client, ref, _aliased(reply, alias, ref), sizes))
        except GitHubError as e:
            found[ref.url] = Pulled(error=e)
    return found


def _halves(client: Client, refs: Sequence[Ref]) -> dict[str, Pulled]:
    """Read `refs`, whose query GitHub answered with a server error, in two halves, a half that fails split again.

    When both halves fail, GitHub is failing whatever it is asked rather than one PR too heavy for a query, and neither
    is split again, nor read in smaller pages: a GitHub that is down is sent three queries a batch.

    Returns:
        Each PR's read, by its URL.
    """
    middle = len(refs) // 2
    halves = (refs[:middle], refs[middle:])
    replies = [_ask(client, half, PAGES) for half in halves]
    split = not all(isinstance(reply, GitHubError) for reply in replies)
    found: dict[str, Pulled] = {}
    for half, reply in zip(halves, replies, strict=True):
        found |= _read(client, half, reply, split=split)
    return found


def _batch(count: int) -> str:
    """The query that reads `count` PRs, each under its alias, with its owner, name, and number as variables.

    Its pages are variables too, `Pages.variables`.

    Returns:
        The query.
    """
    params = ", ".join(
        ["$threads: Int!, $comments: Int!"] + [f"$o{i}: String!, $n{i}: String!, $k{i}: Int!" for i in range(count)],
    )
    fields = "\n".join(
        f"  {alias}: repository(owner: $o{i}, name: $n{i}) {{ pullRequest(number: $k{i}) {{ ...Pull }} }}"
        for i, alias in enumerate(_aliases(count))
    )
    return f"query PullRequests({params}) {{\n{fields}\n}}\n{_PULL}"


def _aliases(count: int) -> list[str]:
    return [f"p{i}" for i in range(count)]


def _variables(refs: Sequence[Ref]) -> dict[str, object]:
    found: dict[str, object] = {}
    for i, ref in enumerate(refs):
        found |= {f"o{i}": ref.owner, f"n{i}": ref.name, f"k{i}": ref.number}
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


def _about(error: Mapping[str, object], alias: str) -> bool:
    # An error with no path is about the whole query, so about every PR in it.
    path = error.get("path")
    return not isinstance(path, list) or not path or path[0] == alias


def _pull(client: Client, ref: Ref, pr: Mapping[str, object], sizes: Pages) -> list[Mapping[str, object]]:
    """Read the rest of one PR from its first page: its `pr` line, checks, reviews, review comments, and PR comments.

    Its later pages of threads are read in `sizes`, as its first was.

    Returns:
        The lines, the `pr` line first.

    Raises:
        GitHubError: A later page could not be read, or the PR has more labels than its line may carry.
    """
    labels = obj(pr.get("labels"), "labels")
    if obj(labels.get("pageInfo"), "pageInfo").get("hasNextPage") is True:
        raise GitHubError(f"it has more than {MAX_LABELS} labels", certain=True)
    node = text(pr.get("id")) or ""

    def reviews_after(after: str) -> Mapping[str, object]:
        found = obj(client.query(_REVIEWS, {"id": node, "after": after}).get("node"), "pull request")
        return obj(found.get("reviews"), "reviews")

    def comments_after(after: str) -> Mapping[str, object]:
        found = obj(client.query(_PR_COMMENTS, {"id": node, "after": after}).get("node"), "pull request")
        return obj(found.get("comments"), "comments")

    lines: list[Mapping[str, object]] = [_pr_line(ref, pr, items(labels.get("nodes")), _ready(client, pr))]
    lines.extend(_checks(client, ref, pr))
    lines.extend(_review(ref, review) for review in more(obj(pr.get("reviews"), "reviews"), reviews_after))
    first = obj(pr.get("reviewThreads"), "reviewThreads")
    lines.extend(comment for thread in _threads(client, ref, first, sizes) for comment in thread.comments)
    lines.extend(_pr_comment(ref, c) for c in more(obj(pr.get("comments"), "comments"), comments_after))
    return lines


def _threads(client: Client, ref: Ref, first: Mapping[str, object] | None, sizes: Pages) -> Iterator[Thread]:
    """Each review thread of `ref`, from its first page when in hand, each with every comment, a page in `sizes`.

    Yields:
        Each thread, in GitHub's order.
    """

    def fetch(after: str | None) -> Mapping[str, object]:
        if after is None and first is not None:
            return first
        variables = {"owner": ref.owner, "name": ref.name, "number": ref.number, "after": after} | sizes.variables()
        repository = obj(client.query(_THREADS, variables).get("repository"), f"repository {ref.owner}/{ref.name}")
        pr = obj(repository.get("pullRequest"), f"pull request {ref.url}")
        return obj(pr.get("reviewThreads"), "reviewThreads")

    for node in pages(fetch):
        yield _thread(client, ref, node)


def _pr_line(
    ref: Ref,
    pr: Mapping[str, object],
    labels: Sequence[Mapping[str, object]],
    ready: tuple[str | None, str | None],
) -> Mapping[str, object]:
    state = text(pr.get("state"))
    mergeable = text(pr.get("mergeable"))
    merge_state = text(pr.get("mergeStateStatus"))
    return {
        "kind": "pr",
        "url": ref.url,
        "node": text(pr.get("id")),
        "repository": f"{ref.owner}/{ref.name}",
        "number": ref.number,
        "head_sha": text(pr.get("headRefOid")),
        "base_ref": text(pr.get("baseRefName")),
        "state": state.lower() if state else None,
        "draft": pr.get("isDraft") is True,
        "mergeable": mergeable.lower() if mergeable else None,
        "mergeable_state": merge_state.lower() if merge_state else None,
        "author": login(pr.get("author")),
        # The author's text, which canopy cuts and marks; for display only.
        "title": text(pr.get("title")),
        "labels": [name for label in labels if (name := text(label.get("name"))) is not None],
        "created_at": text(pr.get("createdAt")),
        "ready_at": ready[0],
        "review_requested_at": ready[1],
        "merged_at": text(pr.get("mergedAt")),
        "closed_at": text(pr.get("closedAt")),
    }


def _ready(client: Client, pr: Mapping[str, object]) -> tuple[str | None, str | None]:
    """When the PR last became ready for review, and when a review of it was first asked for at or after that.

    Its timeline is read from the newest event back to the latest ready event, every page of it when it has none. A PR
    opened ready has no ready event, so its creation is its ready time; a draft is not ready, and has neither time.

    Returns:
        The two times as GitHub wrote them, each None where there is none.

    Raises:
        GitHubError: An earlier page of the timeline could not be read.
    """
    if pr.get("isDraft") is True:
        return None, None
    node = text(pr.get("id")) or ""

    def before(cursor: str) -> Mapping[str, object]:
        found = obj(client.query(_MORE_TIMELINE, {"id": node, "before": cursor}).get("node"), "pull request")
        return obj(found.get("timelineItems"), "timelineItems")

    ready: tuple[datetime, str] | None = None
    asked: list[tuple[datetime, str]] = []
    for page in backward(obj(pr.get("timelineItems"), "timelineItems"), before):
        for event in page:
            at = text(event.get("createdAt"))
            moment = parse_time(at)
            if at is None or moment is None:
                continue
            if event.get("__typename") == "ReadyForReviewEvent" and (ready is None or ready[0] < moment):
                ready = (moment, at)
            elif event.get("__typename") == "ReviewRequestedEvent":
                asked.append((moment, at))
        # The latest ready event is on the newest page that holds one; every earlier page came before it.
        if ready is not None:
            break
    created = text(pr.get("createdAt"))
    opened = parse_time(created)
    if ready is None and created is not None and opened is not None:
        ready = (opened, created)
    after = [a for a in asked if ready is None or a[0] >= ready[0]]
    return (None if ready is None else ready[1]), (min(after)[1] if after else None)


def _checks(client: Client, ref: Ref, pr: Mapping[str, object]) -> list[Mapping[str, object]]:
    """A `check` line for each context at the PR's head, every page of them; one per name, the newest run of it.

    A name can come back more than once, as when a workflow ran for two events; canopy keeps one row a name, so the
    line is the check run GitHub made last, which is the one its page shows.

    Returns:
        The lines, in GitHub's order.
    """
    commits = items(obj(pr.get("commits"), "commits").get("nodes"))
    commit: Mapping[str, object] = obj(commits[-1].get("commit"), "commit") if commits else {}
    sha = text(commit.get("oid"))
    rollup = commit.get("statusCheckRollup")
    if sha is None or not isinstance(rollup, dict):
        # Nothing has written a check or a status at the head yet.
        return []
    first = obj(obj(rollup, "statusCheckRollup").get("contexts"), "contexts")
    commit_id = text(commit.get("id")) or ""

    def after(cursor: str) -> Mapping[str, object]:
        found = obj(client.query(_MORE_CONTEXTS, {"id": commit_id, "after": cursor}).get("node"), "commit")
        return obj(obj(found.get("statusCheckRollup"), "statusCheckRollup").get("contexts"), "contexts")

    newest: dict[str, tuple[int, Mapping[str, object]]] = {}
    for node in more(first, after):
        found = _context(ref, sha, node)
        if found is None:
            continue
        rank, line = found
        name = str(line["name"])
        if name not in newest or rank >= newest[name][0]:
            newest[name] = (rank, line)
    return [line for _, line in newest.values()]


def _context(ref: Ref, sha: str, node: Mapping[str, object]) -> tuple[int, Mapping[str, object]] | None:
    """A context's `check` line, and its rank among contexts of its name: a check run's id, a status's 0.

    Returns:
        The rank and the line, or None for a context with no name.
    """
    line: dict[str, object] = {"kind": "check", "pr": ref.url, "head_sha": sha}
    if node.get("__typename") == "StatusContext":
        name, state = text(node.get("context")), text(node.get("state")) or ""
        status, conclusion = _STATUS_STATES.get(state, (state.lower(), None))
        line |= {"name": name, "status": status, "conclusion": conclusion, "run_id": None}
        line["url"] = _url(node.get("targetUrl"))
        # Its writer's text, which canopy cuts to one line; for display only, as a merge queue's or a sign-off's state.
        line["description"] = _description(node.get("description"))
        rank = 0
    else:
        name, status, conclusion = text(node.get("name")), text(node.get("status")), text(node.get("conclusion"))
        run_id = number(node.get("databaseId"))
        line |= {
            "name": name,
            "status": status.lower() if status else None,
            "conclusion": conclusion.lower() if conclusion else None,
            "run_id": run_id,
            "url": _url(node.get("detailsUrl")) or _url(node.get("url")),
            # Its output's title, its writer's text, which canopy cuts to one line; for display only.
            "description": _description(node.get("title")),
        }
        rank = run_id or 0
    return None if name is None else (rank, line)


def _url(value: object) -> str | None:
    # A context's link is whatever its writer set; one canopy would refuse is left out rather than refuse the PR.
    found = text(value)
    if found is None or not found.startswith("https://") or len(found) > MAX_URL or any(c.isspace() for c in found):
        return None
    return found


def _description(value: object) -> str | None:
    found = text(value)
    return None if found is None else found[:MAX_DESCRIPTION]


def _review(ref: Ref, node: Mapping[str, object]) -> Mapping[str, object]:
    state = text(node.get("state"))
    return {
        "kind": "review",
        "item": "review",
        "pr": ref.url,
        "id": number(node.get("fullDatabaseId")),
        "node": text(node.get("id")),
        "author": login(node.get("author")),
        "bot": _bot(node.get("author")),
        "state": state.lower() if state else None,
        # A pending review has not been submitted.
        "time": text(node.get("submittedAt")) or text(node.get("createdAt")),
        "body": cut(node.get("body")),
        "url": text(node.get("url")),
    }


def _thread(client: Client, ref: Ref, node: Mapping[str, object]) -> Thread:
    thread_id = text(node.get("id")) or ""
    side = text(node.get("diffSide"))
    where: Mapping[str, object] = {
        "id": thread_id,
        "path": text(node.get("path")),
        "line": number(node.get("line")),
        "side": side.lower() if side else None,
        "outdated": node.get("isOutdated") is True,
        "resolved": node.get("isResolved") is True,
    }

    def after(cursor: str) -> Mapping[str, object]:
        found = obj(client.query(_THREAD_COMMENTS, {"id": thread_id, "after": cursor}).get("node"), "thread")
        return obj(found.get("comments"), "comments")

    comments = tuple(_comment(ref, where, comment) for comment in more(obj(node.get("comments"), "comments"), after))
    return Thread(id=thread_id, comments=comments)


def _comment(ref: Ref, where: Mapping[str, object], node: Mapping[str, object]) -> Mapping[str, object]:
    review = node.get("pullRequestReview")
    return {
        "kind": "review",
        "item": "comment",
        "pr": ref.url,
        "id": number(node.get("fullDatabaseId")),
        "node": text(node.get("id")),
        "author": login(node.get("author")),
        "bot": _bot(node.get("author")),
        "time": text(node.get("createdAt")),
        "body": cut(node.get("body")),
        "url": text(node.get("url")),
        "review": number(obj(review, "review").get("fullDatabaseId")) if isinstance(review, dict) else None,
        "thread": dict(where),
    }


def _pr_comment(ref: Ref, node: Mapping[str, object]) -> Mapping[str, object]:
    # A comment on the PR's conversation, on no line of its diff: GitHub keeps it as the PR's issue's comment.
    return {
        "kind": "review",
        "item": "pr_comment",
        "pr": ref.url,
        "id": number(node.get("fullDatabaseId")),
        "node": text(node.get("id")),
        "author": login(node.get("author")),
        "bot": _bot(node.get("author")),
        "time": text(node.get("createdAt")),
        "body": cut(node.get("body")),
        "url": text(node.get("url")),
    }


def _bot(author: object) -> bool:
    return isinstance(author, dict) and obj(author, "author").get("__typename") == "Bot"
