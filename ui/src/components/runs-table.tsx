import { Link } from '@tanstack/react-router'
import { useState } from 'react'
import type { ReactNode } from 'react'

import type { ChoreRun, ReviewSummary, Run, RunRange, RunState, TaskRun, TaskSummary } from '@/api/types'
import { Age } from '@/components/age'
import { ChoreLink } from '@/components/chore-link'
import { Copyable } from '@/components/copy-button'
import { Cost } from '@/components/cost'
import { Disclosure } from '@/components/disclosure'
import { Glance } from '@/components/glance'
import { LinkedText } from '@/components/linked-text'
import { None } from '@/components/none'
import { PullRequestLink } from '@/components/pull-request-link'
import { ChoreRunGlance } from '@/components/ref-glances'
import { ReviewLink } from '@/components/review-link'
import { RichText, SUMMARY_LINES } from '@/components/rich-text'
import { ListRow, RowLine, RowList } from '@/components/rows'
import { RunCommits } from '@/components/run-commits'
import { RunDoing } from '@/components/run-doing'
import { RunLink } from '@/components/run-link'
import { RunProgressLine } from '@/components/run-progress'
import { Chip, RunDot, Word } from '@/components/status'
import { TaskRunLink } from '@/components/task-link'
import { TicketLink } from '@/components/ticket-link'
import { TicketTitle } from '@/components/ticket-title'
import { Clipped, Tip } from '@/components/tip'
import { Collapsible, CollapsibleContent } from '@/components/ui/collapsible'
import { useRouters } from '@/hooks/use-routers'
import { costText } from '@/lib/cost-total'
import { insteadMark, isUnread, modelNames, runModelIds, sameModel, UNREAD, unservedReason } from '@/lib/models'
import { shortSha, verdictText, verdictTone } from '@/lib/reviews'
import { ROW_SUBGRID, rowLineFrom } from '@/lib/rows'
import { commitsLeftOutText, diffAnchor, linesText, rangeSpan, rangeTitle } from '@/lib/run-changes'
import { inState, RUN_TEXT } from '@/lib/run-state'
import type { SubjectRuns } from '@/lib/run-state'
import { taskTitle } from '@/lib/tasks'
import { cn } from '@/lib/utils'
import { NO_TICKET, runKind } from '@/lib/words'

// A run's worktrees named in its row before `+N more`: three repositories' worth, on one line in most panels.
const WORKTREES_SHOWN = 3

// A run's head line sits on its text's baseline rather than each cell's middle: a chip wrapped under another leaves the
// title on the first line, and the small print beside the title shares its line.
const ON_BASELINE = 'items-baseline'

// A subject waiting on your answer, its whole row on a question's tint, as the rail's working runs show one.
const WAITS = 'bg-status-blocked/8'

/**
 * Runs, one row each: state, the run's id (opening its page), the ticket, the run's kind, the ticket's title, cost,
 * when, and what it said, or while it runs, its latest tool call, then the model that served it beside its session.
 * `ticket` leaves out the ticket and its title, for a ticket's own page; `ownPr` leaves out the PR whose page it is,
 * among those a run pushed to.
 */
export function RunsTable({ runs, ticket = true, ownPr }: { runs: Run[]; ticket?: boolean; ownPr?: string }) {
    const names = modelNames(runModelIds(runs))
    return (
        <RowList kind={ticket ? 'run' : 'own-run'} className="divide-y" data-testid="runs">
            {runs.map((run) => (
                <RunRow key={run.id} run={run} ticket={ticket} ownPr={ownPr} names={names} />
            ))}
        </RowList>
    )
}

/**
 * Every run on the runs page, a row per subject by its latest run (`subjectRuns`): a ticket's worker run, as
 * `RunsTable` shows it, a PR's review, a chore's run, or a task's, each in the same columns, its kind in the kind's. A
 * toggle under it opens the runs before it, so a ticket that asked twice, or a PR reviewed at each push, is one row.
 */
export function SubjectRunsTable({ groups }: { groups: SubjectRuns[] }) {
    const names = modelNames(runModelIds(groups.flatMap((g) => (g.of === 'worker' ? [g.latest, ...g.earlier] : []))))
    return (
        <RowList kind="run" className="divide-y" data-testid="runs">
            {groups.map((group) => (
                <SubjectRow key={subjectKey(group)} group={group} names={names} />
            ))}
        </RowList>
    )
}

// Unique across the four kinds: a ticket's key, a PR's URL, a chore's name, and a task's id are each their own
// namespace.
function subjectKey(group: SubjectRuns): string {
    switch (group.of) {
        case 'worker': {
            return `worker-${group.latest.ticket_key}`
        }
        case 'review': {
            return `review-${group.latest.pr_url}`
        }
        case 'chore': {
            return `chore-${group.chore}`
        }
        case 'task': {
            return `task-${group.task.id}`
        }
    }
}

// How a list names each model its runs name (`modelNames`).
type ModelNames = ReadonlyMap<string, string>

function RunRow({
    run,
    ticket,
    ownPr,
    names,
}: {
    run: Run
    ticket: boolean
    ownPr: string | undefined
    names: ModelNames
}) {
    return (
        <ListRow
            kind={ticket ? 'run' : 'own-run'}
            className={cn('group/copy', ticket && ON_BASELINE)}
            data-testid={`run-${run.id}`}
        >
            <RunBody run={run} ticket={ticket} ownPr={ownPr} names={names} />
        </ListRow>
    )
}

function SubjectRow({ group, names }: { group: SubjectRuns; names: ModelNames }) {
    // As the state filter reads it: a running run that asks you a question waits on you too.
    const className = cn('group/copy', ON_BASELINE, inState(group, 'blocked') && WAITS)
    switch (group.of) {
        case 'worker': {
            return (
                <Folding
                    className={className}
                    testId={`run-${group.latest.id}`}
                    earlierTestId={`earlier-runs-${group.latest.ticket_key}`}
                    head={<RunBody run={group.latest} ticket names={names} />}
                    earlier={group.earlier.map((run) => (
                        <EarlierRow key={run.id} run={run} names={names} />
                    ))}
                />
            )
        }
        case 'review': {
            return (
                <Folding
                    className={className}
                    testId={`review-${group.latest.id}`}
                    earlierTestId={`earlier-reviews-${group.latest.id}`}
                    head={<ReviewBody review={group.latest} />}
                    earlier={group.earlier.map((review) => (
                        <EarlierReviewRow key={review.id} review={review} />
                    ))}
                />
            )
        }
        case 'chore': {
            return (
                <Folding
                    className={className}
                    testId={`chore-run-${group.chore}-${group.latest.id}`}
                    earlierTestId={`earlier-chore-runs-${group.chore}`}
                    head={<ChoreRunBody chore={group.chore} title={group.title} run={group.latest} />}
                    earlier={group.earlier.map((run) => (
                        <EarlierChoreRow key={run.id} chore={group.chore} run={run} />
                    ))}
                />
            )
        }
        case 'task': {
            // A task lists its newest run alone: the ones before it are on the task's page.
            return (
                <ListRow kind="run" className={className} data-testid={`task-run-${group.task.id}-${group.latest.id}`}>
                    <TaskRunBody task={group.task} run={group.latest} />
                </ListRow>
            )
        }
    }
}

/** A subject's row: its latest run's cells, then a toggle that opens its earlier runs, one line each, under it. */
function Folding({
    testId,
    earlierTestId,
    head,
    earlier,
    className,
}: {
    testId: string
    earlierTestId: string
    head: ReactNode
    earlier: ReactNode[]
    className: string
}) {
    const [open, setOpen] = useState(false)
    return (
        <Collapsible asChild open={open} onOpenChange={setOpen}>
            <ListRow kind="run" className={className} data-testid={testId}>
                {head}
                {earlier.length > 0 && (
                    <>
                        <RowLine from="title">
                            <Disclosure
                                open={open}
                                what={`${earlier.length} earlier ${earlier.length === 1 ? 'run' : 'runs'}`}
                                // In line with the title above it, and no taller than a line of text.
                                className="-my-1 -ml-2"
                            />
                        </RowLine>
                        <CollapsibleContent asChild>
                            <ul
                                // Its rows share the list's columns: a subgrid of it, as their row is.
                                className={cn(ROW_SUBGRID, 'gap-y-1.5 pt-1')}
                                data-testid={earlierTestId}
                            >
                                {earlier}
                            </ul>
                        </CollapsibleContent>
                    </>
                )}
            </ListRow>
        </Collapsible>
    )
}

/**
 * One of a ticket's earlier runs, on one line in the columns of the row it sits in: its state, its id, its chips, its
 * model and the first line of what it said where the title is, cost, and when. The rest is on the run's page.
 */
function EarlierRow({ run, names }: { run: Run; names: ModelNames }) {
    const said = run.summary?.split('\n', 1)[0] ?? ''
    return (
        <ListRow kind="run" className="p-0" data-testid={`run-${run.id}`}>
            <RunStatus run={run} />
            <RunLink id={run.id} />
            <span />
            <RunChips run={run} />
            <span className="flex min-w-0 items-center gap-3">
                <RunModel run={run} names={names} className="shrink-0 font-mono text-xs" />
                <Clipped text={said} className="text-sm text-muted-foreground">
                    <LinkedText text={said} />
                </Clipped>
            </span>
            <RunReadouts run={run} />
        </ListRow>
    )
}

/**
 * A review on the runs page, in a worker run's columns: how its run went, its id, its ticket, `review`, its PR's
 * title, cost, and when, and under them the PR and the commit it read with what it found, and while it runs, `asks you`
 * when its progress asks a question you have not answered, as a worker run's progress line says. Its findings, and the
 * question, are on its page.
 */
function ReviewBody({ review }: { review: ReviewSummary }) {
    return (
        <>
            <StateCell state={review.state} status={review.status} />
            <ReviewLink id={review.id} />
            <span className="truncate">
                {review.ticket_key === null ? (
                    <None reason={NO_TICKET} brief className="font-mono text-xs" />
                ) : (
                    <TicketLink ticketKey={review.ticket_key} />
                )}
            </span>
            <span className="flex min-w-0 items-center gap-3">
                <Chip word="review" />
            </span>
            <TicketTitle title={review.title} />
            <Readouts cost={review.cost_usd} started={review.started_at} ended={review.ended_at} />
            <RowLine from="title" className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <PullRequestLink url={review.pr_url} />
                <ReviewFound review={review} />
                {review.state === 'running' && review.asks_you && (
                    <span className="shrink-0 text-xs text-status-blocked">asks you</span>
                )}
            </RowLine>
        </>
    )
}

/** One of a PR's earlier reviews, on one line in the columns of the row it sits in: the PR is the row's. */
function EarlierReviewRow({ review }: { review: ReviewSummary }) {
    return (
        <ListRow kind="run" className="p-0" data-testid={`review-${review.id}`}>
            <StateCell state={review.state} status={review.status} />
            <ReviewLink id={review.id} />
            <span />
            <span className="flex min-w-0 items-center gap-3">
                <Chip word="review" />
            </span>
            <span className="flex min-w-0 items-center gap-3">
                <ReviewFound review={review} />
            </span>
            <Readouts cost={review.cost_usd} started={review.started_at} ended={review.ended_at} />
        </ListRow>
    )
}

/** The commit a review read, and what it found in the color of its worst finding. */
function ReviewFound({ review }: { review: ReviewSummary }) {
    return (
        <>
            <Tip fact={review.sha} mono>
                <span className="shrink-0 readout text-xs text-muted-foreground">at {shortSha(review.sha)}</span>
            </Tip>
            <Clipped text={verdictText(review)} className={cn('font-mono text-xs', verdictTone(review))} />
        </>
    )
}

/**
 * A chore's run on the runs page, in a worker run's columns: how it went, its number, its chore, `chore`, the chore's
 * title, cost, and when, and under them what it said. Its findings, and its runs before these, are on its chore's page.
 */
function ChoreRunBody({ chore, title, run }: { chore: string; title: string | null; run: ChoreRun }) {
    return (
        <>
            <StateCell state={run.state} status={run.status} />
            <ChoreRunNumber chore={chore} id={run.id} />
            <ChoreLink name={chore} className="truncate" />
            <span className="flex min-w-0 items-center gap-3">
                <Chip word="chore" />
            </span>
            <TicketTitle title={title} />
            <Readouts cost={run.cost_usd} started={run.started_at} ended={run.ended_at} />
            {run.summary && <RichText text={run.summary} lines={SUMMARY_LINES} className={rowLineFrom('title')} />}
        </>
    )
}

/** A chore's run before the one its row leads with, on one line: the first line of what it said. */
function EarlierChoreRow({ chore, run }: { chore: string; run: ChoreRun }) {
    const said = run.summary?.split('\n', 1)[0] ?? ''
    return (
        <ListRow kind="run" className="p-0" data-testid={`chore-run-${chore}-${run.id}`}>
            <StateCell state={run.state} status={run.status} />
            <ChoreRunNumber chore={chore} id={run.id} />
            <span />
            <span className="flex min-w-0 items-center gap-3">
                <Chip word="chore" />
            </span>
            <Clipped text={said} className="text-sm text-muted-foreground">
                <LinkedText text={said} />
            </Clipped>
            <Readouts cost={run.cost_usd} started={run.started_at} ended={run.ended_at} />
        </ListRow>
    )
}

/**
 * A task's newest run on the runs page, in a worker run's columns: how it went, its reference (`task:6#6`, opening its
 * page), the repository it runs in, `task`, the first line of the task's text, cost, and when, and under them what it
 * said and the PRs it named. The task's conversation, and its runs before this one, are on the task's page.
 */
function TaskRunBody({ task, run }: { task: TaskSummary; run: TaskRun }) {
    return (
        <>
            <StateCell state={run.state} status={run.status} />
            <TaskRunLink task={task.id} run={run.id} />
            <Clipped text={task.repo} mono className="text-xs text-muted-foreground" />
            <span className="flex min-w-0 items-center gap-3">
                <Chip word="task" />
            </span>
            <TicketTitle title={taskTitle(task.text)} />
            <Readouts cost={run.cost_usd} started={run.started_at} ended={run.ended_at ?? null} />
            {run.summary && <RichText text={run.summary} lines={SUMMARY_LINES} className={rowLineFrom('title')} />}
            {run.prs.length > 0 && (
                <RowLine from="title" className="flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-xs">
                    {run.prs.map((pr) => (
                        <PullRequestLink key={pr} url={pr} />
                    ))}
                </RowLine>
            )}
        </>
    )
}

/**
 * A chore run's number, `#2`, opening its page: its chore is named in the next column, so the two read as its
 * reference, `chore:deps#2`, which its card leads with, on its hover or focus.
 */
function ChoreRunNumber({ chore, id }: { chore: string; id: number }) {
    return (
        <Glance card={<ChoreRunGlance name={chore} id={id} />} testId="chore-run-card" align="start" side="right">
            <Link
                to="/chores/$name/runs/$id"
                params={{ name: chore, id: String(id) }}
                className="readout text-xs text-accent underline-offset-4 hover:underline"
            >
                #{id}
            </Link>
        </Glance>
    )
}

function RunBody({
    run,
    ticket,
    ownPr,
    names,
}: {
    run: Run
    ticket: boolean
    ownPr?: string | undefined
    names: ModelNames
}) {
    // What goes under the head line starts under the ticket's title, or under the run's id on its subject's page.
    const under = ticket ? 'title' : 'facts'
    // On a PR's page, the PR is its title: its rows name only the others a run pushed to.
    const prs = run.prs.filter((pr) => pr !== ownPr)
    return (
        <>
            <RunStatus run={run} />
            {ticket ? (
                <>
                    <RunLink id={run.id} />
                    <TicketLink ticketKey={run.ticket_key} className="truncate" />
                    {/* A second chip wraps into the line under the head, empty in this column, rather than push the
                        summary down. */}
                    <RunChips run={run} className={cn(run.private && 'row-span-2')} />
                    <TicketTitle title={run.ticket_title} />
                </>
            ) : (
                // On its subject's page the id leads the free column at a fixed width, so the chips still line up.
                <span className="flex items-center gap-3">
                    <RunLink id={run.id} className="w-14 shrink-0 truncate" />
                    <RunChips run={run} />
                </span>
            )}
            <RunReadouts run={run} />
            {run.summary && <RichText text={run.summary} lines={SUMMARY_LINES} className={rowLineFrom(under)} />}
            {run.activity && (
                <RowLine from={under}>
                    <RunDoing activity={run.activity} />
                </RowLine>
            )}
            {run.card !== null && run.ended_at === null && (
                <RowLine from={under}>
                    <RunProgressLine card={run.card} />
                </RowLine>
            )}
            {(prs.length > 0 ||
                run.ranges.length > 0 ||
                run.worktrees.length > 0 ||
                run.session_id ||
                namesModel(run)) && (
                <RowLine from={under} className="flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-xs">
                    {prs.map((pr) => (
                        <PullRequestLink key={pr} url={pr} />
                    ))}
                    <RunRanges id={run.id} ranges={run.ranges} />
                    <RunWorktrees paths={run.worktrees.map((w) => w.path)} />
                    <RunModel run={run} names={names} />
                    {run.session_id && (
                        <Copyable text={run.session_id} label="session id" reveal className="text-muted-foreground">
                            <span title="its transcript is on the run's page">session {run.session_id}</span>
                        </Copyable>
                    )}
                </RowLine>
            )}
            {/* On a PR's page, the branch's history: the run's commits there, and the kick canopy pushed after it. */}
            {ownPr !== undefined &&
                run.ranges
                    .filter((range) => range.commits.length > 0 || range.kick !== null)
                    .map((range) => (
                        <RowLine key={range.repo} from={under}>
                            <RunCommits
                                commits={range.commits}
                                prUrl={ownPr}
                                onOrigin={range.unpushed_sha === null}
                                leftOut={commitsLeftOutText(range)}
                                kick={range.kick}
                            />
                        </RowLine>
                    ))}
        </>
    )
}

// Whether `RunModel` has anything to say of a run: not when canopy asked for no model and knows of none, its page
// listing it without its models or its run having no session to read.
function namesModel(run: Run): boolean {
    return run.model !== null || (run.models !== null && run.models.status !== 'no_session')
}

/**
 * The model that served a run, as its list names it (`modelNames`), and `+1` for each other it switched to, every one
 * whole in its tip with its cost. A run the model canopy asked for served none of says `asked Y ≠ X`, asked first,
 * or `asked Y → X` when what it asked for is a router, which sends a run on to another model as its job (`isRouter`);
 * one it served alongside another marks only the count of the others, `+1`, in the foreground, the rest muted: worth
 * knowing, not waiting on the operator, so no status color (`sameModel` takes `X@variant` asked and `X` served alike).
 * Until its session is read, the model canopy asked for, else `model unread`, why in its tip, and `model none` once a
 * read named none, the word in muted sans as no id; a run with no session to read names no model.
 * `headed`, in a column named for the model, leaves the word `model` to the column's head.
 */
export function RunModel({
    run,
    names,
    headed = false,
    className,
}: {
    run: Pick<Run, 'model' | 'models'>
    names: ModelNames
    headed?: boolean
    className?: string
}) {
    const routers = useRouters()
    const name = (id: string) => names.get(id) ?? id
    const word = headed ? '' : 'model '
    const asked = run.model
    const served = run.models?.status === 'found' ? run.models.models : []
    if (served.length === 0) {
        const why = run.models === null ? null : unservedReason(run.models)
        if (asked !== null) {
            return (
                <Tip fact={why === null ? `asked ${asked}` : `asked ${asked}, none served: ${why}`} mono>
                    <span className={cn('text-muted-foreground', className)} data-testid="run-model">
                        asked {name(asked)}
                    </span>
                </Tip>
            )
        }
        if (why === null || run.models?.status === 'no_session') {
            return null
        }
        // A session canopy has not read yet, or could not; else one read, or gone, that named no model.
        const unread = run.models !== null && isUnread(run.models)
        return (
            <Tip fact={`none: ${why}`} mono>
                <span className={cn('text-muted-foreground', className)} data-testid="run-model">
                    {word}
                    <span className="font-sans">{unread ? UNREAD : 'none'}</span>
                </span>
            </Tip>
        )
    }
    // The model asked for, as it served, first; the rest are others. When it served none, every one is another.
    const match = asked === null ? served[0] : served.find((m) => sameModel(asked, m.model))
    const [first, ...rest] = match === undefined ? served : [match, ...served.filter((m) => m !== match)]
    const fact = [
        ...served.map(
            (m) => `${m.model} ${costText(m.cost_usd)}, ${m.replies === 1 ? '1 reply' : `${m.replies} replies`}`,
        ),
        ...(asked === null ? [] : [`asked ${asked}`]),
    ].join('\n')
    return (
        <Tip fact={fact} mono>
            <span className={cn('text-muted-foreground', className)} data-testid="run-model">
                {match === undefined && asked !== null ? (
                    <>
                        asked {name(asked)} {insteadMark(asked, routers)}{' '}
                        <span className="text-foreground">
                            {name(first?.model ?? '')}
                            {rest.length > 0 && ` +${rest.length}`}
                        </span>
                    </>
                ) : (
                    <>
                        {word}
                        {name(first?.model ?? '')}
                        {rest.length > 0 && (
                            <span className={cn(asked !== null && 'text-foreground')}> +{rest.length}</span>
                        )}
                    </>
                )}
            </span>
        </Tip>
    )
}

/**
 * The commits a run went from and to in each repository, short, as `git log` names a range (`web 5b1e0c4..c9d24f8`),
 * then how many lines it added and removed, the reason the column is worth reading. Each opens the run's page at that
 * repository's diff (`#diff-web`). Only a ticket's runs list is sent them; a run that recorded none has none.
 */
function RunRanges({ id, ranges }: { id: number; ranges: readonly RunRange[] }) {
    return (
        <>
            {ranges.map((range) => {
                const span = rangeSpan(range)
                const lines =
                    range.lines_added === null || range.lines_removed === null
                        ? null
                        : linesText(range.lines_added, range.lines_removed)
                return (
                    span !== '' && (
                        <Link
                            key={range.repo}
                            to="/workspace/runs/$id"
                            params={{ id: String(id) }}
                            hash={diffAnchor(range.repo)}
                            title={rangeTitle(range)}
                            className="text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
                            data-testid="run-range"
                        >
                            {range.repo} {span}
                            {lines !== null && (
                                <>
                                    {' '}
                                    <span className="text-diff-add">{lines[0]}</span>{' '}
                                    <span className="text-diff-del">{lines[1]}</span>
                                </>
                            )}
                        </Link>
                    )
                )
            })}
        </>
    )
}

/**
 * The worktrees a run holds, one per repository it works in: the first three, then how many more, every one in a tip.
 * A ticket across many repositories holds a slot in each, and its run's page lists them all. One more is named rather
 * than counted, since `+1 more` would take the room its path does.
 */
function RunWorktrees({ paths }: { paths: string[] }) {
    const shown = paths.length > WORKTREES_SHOWN + 1 ? paths.slice(0, WORKTREES_SHOWN) : paths
    const more = paths.length - shown.length
    return (
        <>
            {shown.map((path) => (
                <span key={path} className="text-muted-foreground" title="the worktree it holds">
                    {path}
                </span>
            ))}
            {more > 0 && (
                <Tip fact={`the worktrees it holds:\n${paths.join('\n')}`} mono>
                    <span className="text-muted-foreground" data-testid="run-worktrees-more">
                        +{more} more {more === 1 ? 'worktree' : 'worktrees'}
                    </span>
                </Tip>
            )}
        </>
    )
}

/**
 * A run's chips: its kind, with a resume's reasons, and `private` for a private ticket's, under it where the column
 * has no room for both on one line.
 */
function RunChips({ run, className }: { run: Run; className?: string }) {
    return (
        <span className={cn('flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1.5', className)}>
            <Chip word={runKind(run)} className="min-w-0 shrink" />
            {run.private && <Chip>private</Chip>}
        </span>
    )
}

function RunStatus({ run }: { run: Run }) {
    return <StateCell state={run.state} status={run.status} />
}

/** A run's state cell: its dot in its state's color, and its status in the journal's word. */
function StateCell({ state, status }: { state: RunState; status: string }) {
    return (
        <span className={cn('flex items-center gap-1.5 font-mono text-xs', RUN_TEXT[state])}>
            <RunDot state={state} />
            <Word word={status} />
        </span>
    )
}

/** A run's cost and when, a cell each, in the row's `cost` and `age` columns. */
function RunReadouts({ run }: { run: Run }) {
    return <Readouts cost={run.cost_usd} started={run.started_at} ended={run.ended_at} />
}

/** Any run's cost and when, a cell each, in the row's `cost` and `age` columns. */
function Readouts({ cost, started, ended }: { cost: number | null; started: string; ended: string | null }) {
    return (
        <>
            <span className="text-right text-xs text-muted-foreground" data-testid="run-cost">
                <Cost usd={cost} />
            </span>
            <Age variant="span" started={started} ended={ended} className="text-right" />
        </>
    )
}
