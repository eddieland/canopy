import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ScanSearch } from 'lucide-react'

import { refreshReviewRequests, requestReview } from '@/api/mutations'
import { personasQuery, reviewQueueQuery } from '@/api/queries'
import type { QueuedPr, ReviewQueue } from '@/api/types'
import { Age } from '@/components/age'
import { LinkOutIcon } from '@/components/link-out-icon'
import { Notice } from '@/components/notice'
import { Empty, Panel, PanelHeader, PanelLoading } from '@/components/panel'
import { PullRequestLink } from '@/components/pull-request-link'
import { ReviewLink } from '@/components/review-link'
import { Chip } from '@/components/status'
import { Tip } from '@/components/tip'
import { Button } from '@/components/ui/button'
import { pullRequestLabel } from '@/lib/pull-request-label'
import { usablePersonas, useReviewPersonas } from '@/lib/review-personas'
import { cn } from '@/lib/utils'

/**
 * The review queue (DESIGN §21, ROADMAP M77): the PRs `[review.watch]` returned, ranked by the harness from facts, a
 * row each, highest first. A row names the PR, its author, and how long it has waited, then the facts behind its
 * place in the CLI's words (`canopy review queue`): whose review it is, what a miss would cost, what a review now
 * would buy. canopy's review of its head, when it has one, links to it; a PR without one has **Review**, which asks
 * for a review of its head as the Review a PR form does, in the personas the operator prefers and config's model. The
 * queue reviews nothing by itself. Under the rows, the PRs it leaves out, counted by why. With no watch set the panel
 * is not shown at all, so the page reads as it did.
 */
export function ReviewQueuePanel() {
    const read = useQuery(reviewQueueQuery)
    const { data } = read
    if (data?.watching === false) {
        return null
    }
    return (
        <Panel>
            <PanelHeader label="Review queue">
                {data?.observed_at !== null && data?.observed_at !== undefined && (
                    <span className="text-xs text-muted-foreground">
                        read <Age at={data.observed_at} variant="ago" />
                    </span>
                )}
            </PanelHeader>
            {data === undefined ? <PanelLoading query={read} className="min-h-24" /> : <QueueRows queue={data} />}
        </Panel>
    )
}

function QueueRows({ queue }: { queue: ReviewQueue }) {
    const leftOut = queue.left_out.map((left) => `${left.count} ${left.why}`).join(', ')
    return (
        <>
            {queue.entries.length === 0 ? (
                <Empty size="panel">nothing in the queue: the watch returned no PR that waits on you</Empty>
            ) : (
                <ol className="divide-y" aria-label="Review queue" data-testid="review-queue">
                    {queue.entries.map((entry, i) => (
                        <QueueRow key={entry.url} entry={entry} rank={i + 1} />
                    ))}
                </ol>
            )}
            {leftOut !== '' && (
                <p className="border-t px-3 py-2 text-xs text-muted-foreground" data-testid="review-queue-left-out">
                    left out: {leftOut}
                </p>
            )}
        </>
    )
}

function QueueRow({ entry, rank }: { entry: QueuedPr; rank: number }) {
    return (
        <li className="flex flex-col gap-1 px-3 py-2.5 text-sm" data-testid={`queued-${entry.url}`}>
            {/* In a narrow window what canopy has of the PR takes a line of its own, under the PR's. */}
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="flex max-w-full min-w-0 items-center gap-3">
                    <span className="w-5 shrink-0 readout text-xs text-muted-foreground">{rank}</span>
                    <QueuedLink entry={entry} />
                    {entry.author !== null && (
                        <Tip fact="The PR's author, as canopy last read the PR">
                            <span className="truncate font-mono text-xs text-muted-foreground">{entry.author}</span>
                        </Tip>
                    )}
                    {entry.draft && <Chip word="draft" />}
                </span>
                <span className="ml-auto flex flex-wrap items-center justify-end gap-x-3 gap-y-1">
                    {entry.waiting_since !== null && (
                        <span className="text-xs text-muted-foreground">
                            waiting <Age at={entry.waiting_since} />
                        </span>
                    )}
                    <Reviewed entry={entry} />
                </span>
            </div>
            <p className="pl-8 text-xs wrap-anywhere text-muted-foreground" data-testid="queued-reasons">
                {entry.reasons.join('; ')}
            </p>
        </li>
    )
}

/**
 * The PR's name: into its page in canopy once canopy has reviewed its head or was asked to, and out to the PR before
 * that, since canopy keeps no page for a PR it only watches.
 */
function QueuedLink({ entry }: { entry: QueuedPr }) {
    if (entry.review_id !== null || entry.requested) {
        return <PullRequestLink url={entry.url} />
    }
    return (
        <a
            href={entry.url}
            target="_blank"
            rel="noreferrer noopener"
            className={cn(
                'inline-flex min-w-0 items-center gap-1 font-mono text-xs text-accent',
                'underline-offset-4 hover:underline',
            )}
        >
            <span className="truncate">{pullRequestLabel(entry.url)}</span>
            <LinkOutIcon href={entry.url} />
        </a>
    )
}

/**
 * canopy's review of the PR's head, the request waiting on a tick, or **Review**, which asks for one. A review that
 * ended without a result keeps its link beside **Review**, so the queue can ask again.
 */
function Reviewed({ entry }: { entry: QueuedPr }) {
    if (entry.review_id !== null) {
        const ended = entry.review_status !== 'running' && entry.review_status !== 'done'
        return (
            <span className="flex flex-wrap items-center justify-end gap-1.5 text-xs text-muted-foreground">
                <ReviewLink id={entry.review_id} />
                {reviewSaid(entry)}
                {ended && (entry.requested ? <Asked /> : <AskReview url={entry.url} />)}
            </span>
        )
    }
    if (entry.requested) {
        return <Asked />
    }
    return <AskReview url={entry.url} />
}

function Asked() {
    return (
        <Tip fact="Waiting on the next tick to start its review">
            <span className="text-xs text-muted-foreground">review asked</span>
        </Tip>
    )
}

/** How canopy's review of the head stands: `reviewing`, its verdict and impact, or how it ended without one. */
function reviewSaid(entry: QueuedPr): string {
    if (entry.review_status === 'running') {
        return 'reviewing'
    }
    if (entry.verdict === null) {
        return entry.review_status ?? 'reviewed'
    }
    return `${entry.verdict}, ${entry.impact ?? 'normal'} impact`
}

function AskReview({ url }: { url: string }) {
    const client = useQueryClient()
    const { data: personas } = useQuery(personasQuery)
    const preferred = useReviewPersonas()
    const ask = useMutation({
        mutationFn: () => requestReview(url, '', usablePersonas(preferred, personas), null),
        onSuccess: () => refreshReviewRequests(client),
    })
    return (
        <span className="flex items-center gap-2">
            <Notice error={ask.error} />
            <Button
                variant="outline"
                size="xs"
                title="Ask canopy to review its head, as canopy start URL --review does; the next tick starts it"
                disabled={ask.isPending}
                onClick={() => ask.mutate()}
            >
                <ScanSearch />
                Review
            </Button>
        </span>
    )
}
