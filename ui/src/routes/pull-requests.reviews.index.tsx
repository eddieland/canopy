import { useQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { CheckCheck } from 'lucide-react'

import { reviewRequestsQuery, reviewsQuery } from '@/api/queries'
import { ChoiceFilter } from '@/components/choice-filter'
import { Code } from '@/components/code'
import { Notice } from '@/components/notice'
import { OrderToggle } from '@/components/order-toggle'
import { Empty, PageHeader, Panel, PanelHeader, PanelSkeleton } from '@/components/panel'
import { PullRequestFilterBar } from '@/components/pull-request-filter'
import { ReviewQueuePanel } from '@/components/review-queue'
import { ReviewRequestForm } from '@/components/review-request'
import { ReviewsTable } from '@/components/reviews-table'
import { Button } from '@/components/ui/button'
import { ordered, useListOrder } from '@/lib/list-order'
import {
    authorOf,
    authorsOf,
    countText,
    filterWords,
    prQueryOf,
    reposOf,
    requestShown,
    reviewShown,
} from '@/lib/pull-request-filter'
import type { ReviewFilter } from '@/lib/pull-request-filter'
import { repoListOf } from '@/lib/repo-filter'
import { unseenOf, useMarkSeen } from '@/lib/seen-reviews'

/**
 * canopy's latest review runs, newest first: the shadow PR reviews it keeps, each on a PR the loop does not own also a
 * draft the operator may publish. A PR the operator asked to have reviewed is a row from the moment they ask, waiting
 * on a tick, until its review starts. `?repo=` keeps the reviews of PRs in its repositories, `?author=` those of PRs
 * its author opened, as canopy last read them, and `?q=` those whose PR, ticket, commit, or author holds every word. A
 * result new to the operator is marked so, as the nav counts it, until its page shows it or the header's button marks
 * every one seen. With `[review.watch]` set, the review queue heads the page: the PRs it returned, ranked from facts,
 * each with **Review** to ask for one (`ReviewQueuePanel`).
 */
export const Route = createFileRoute('/pull-requests/reviews/')({
    // Typed search params, as the tickets page's: every key returned, undefined when the page does not offer it.
    validateSearch: (search: Record<string, unknown>): ReviewFilter => ({
        repo: repoListOf(search['repo']),
        author: authorOf(search['author']),
        q: prQueryOf(search['q']),
    }),
    component: ReviewsPage,
})

function ReviewsPage() {
    const filter = Route.useSearch()
    const navigate = Route.useNavigate()
    const { data: runs } = useQuery(reviewsQuery)
    const { data: requested } = useQuery(reviewRequestsQuery)
    const order = useListOrder('reviews')
    const unseen = unseenOf(runs)
    const seen = useMarkSeen()
    // Both lists, or none: a request alone in the list would jump down once the runs arrived under it.
    const data = runs === undefined || requested === undefined ? undefined : { runs, requested }
    const count = data === undefined ? 0 : data.runs.length + data.requested.length
    const shownRuns = data?.runs.filter((review) => reviewShown(review, filter))
    const shownRequested = data?.requested.filter((request) => requestShown(request, filter))
    const shown =
        shownRuns === undefined || shownRequested === undefined
            ? undefined
            : { runs: shownRuns, requested: shownRequested }
    const shownCount = shown === undefined ? undefined : shown.runs.length + shown.requested.length
    const filtered = filter.repo !== undefined || filter.author !== undefined || filter.q !== undefined
    // Every author the list names, a request's too, and the one chosen, which may be no row's.
    const authors = data === undefined ? [] : authorsOf([...data.runs, ...data.requested], filter.author)
    return (
        <>
            <PageHeader title="Reviews">
                canopy&apos;s own adversarial reviews, newest first. They stay in the journal: this page,{' '}
                <Code>canopy review show</Code>, and the workers sent to fix their findings are the only places they
                are. A review of a PR the loop does not own is also a draft you may publish, word for word, as your own.
            </PageHeader>
            <ReviewQueuePanel />
            <Panel>
                <PanelHeader label="Review a PR" />
                <ReviewRequestForm />
            </Panel>
            <Panel>
                <PanelHeader label="Reviews">
                    <span className="flex items-center gap-2">
                        {unseen.length > 0 && (
                            <Button
                                variant="ghost"
                                size="xs"
                                title="Mark every new review seen"
                                disabled={seen.pending}
                                onClick={() => seen.mark(unseen.map((review) => review.id))}
                            >
                                <CheckCheck />
                                {`mark ${unseen.length} seen`}
                            </Button>
                        )}
                        {shownCount !== undefined && shownCount > 1 && <OrderToggle list="reviews" />}
                        <span className="readout text-xs text-muted-foreground" data-testid="reviews-count">
                            {countText(shownCount, data === undefined ? undefined : count, filtered)}
                        </span>
                    </span>
                </PanelHeader>
                <Notice error={seen.error} className="px-3 pt-2" />
                <PullRequestFilterBar
                    to="/pull-requests/reviews"
                    filter={filter}
                    repos={reposOf(data?.runs ?? [], filter.repo)}
                    label="Filter reviews by PR, ticket, commit, or author"
                    placeholder="Filter by PR, ticket, commit, or author"
                >
                    {/* Shown while it could narrow the list, as the repository picker is. */}
                    {(authors.length > 1 || filter.author !== undefined) && (
                        <ChoiceFilter
                            noun="author"
                            find="Find an author"
                            label="Authors"
                            choices={authors}
                            chosen={filter.author}
                            onChoose={(author) => void navigate({ search: { ...filter, author }, replace: true })}
                        />
                    )}
                </PullRequestFilterBar>
                {data === undefined || shown === undefined ? (
                    <PanelSkeleton className="min-h-72" />
                ) : count === 0 ? (
                    <Empty size="panel">
                        no reviews yet: ask for one above, or set <Code>review.agent_prs</Code> or{' '}
                        <Code>review.query</Code>, with <Code>capacity.max_reviews</Code> above 0
                    </Empty>
                ) : shownCount === 0 ? (
                    <Empty size="panel">{`no reviews${filterWords(filter)}`}</Empty>
                ) : (
                    <ReviewsTable
                        reviews={ordered('reviews', order, shown.runs)}
                        requested={ordered('reviews', order, shown.requested)}
                        requestedLast={order === 'oldest'}
                    />
                )}
            </Panel>
        </>
    )
}
