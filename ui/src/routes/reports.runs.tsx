import { useQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { ChevronLeft, ChevronRight, X } from 'lucide-react'
import type { ReactNode } from 'react'

import { reportRunsQuery } from '@/api/queries'
import type { ReportRun, ReportRuns } from '@/api/types'
import { Age } from '@/components/age'
import { Cost } from '@/components/cost'
import { Empty, PageHeader, Panel, PanelHeader, PanelLoading } from '@/components/panel'
import { ReadoutTiles } from '@/components/readout-tiles'
import type { ReadoutTile } from '@/components/readout-tiles'
import { ReportTable } from '@/components/report-table'
import type { ReportColumn } from '@/components/report-table'
import { RunLink } from '@/components/run-link'
import { RunModel } from '@/components/runs-table'
import { Chip, RunDot, Word } from '@/components/status'
import { Thin } from '@/components/thin'
import { TicketLink } from '@/components/ticket-link'
import { TicketTitle } from '@/components/ticket-title'
import { Button } from '@/components/ui/button'
import {
    EVIDENCE_PAGE,
    evidenceLine,
    evidenceOf,
    filterWords,
    pageOf,
    refined,
    runsQuery,
    runsSearch,
} from '@/lib/evidence'
import type { EvidenceSearch, RunsSearch } from '@/lib/evidence'
import { minutesText } from '@/lib/health'
import { modelNames, runModelIds } from '@/lib/models'
import { isThin } from '@/lib/samples'
import { shareText } from '@/lib/spend'

// What the page shows on every visit, on its title's hover: its description is what these runs are.
const HELP =
    "The very runs a report's figure counted: a figure that opens lands here with the filters it was counted by, so " +
    'the count is the same. Worker and plan runs, newest first. Remove a filter to widen the set, or press a status ' +
    "or a kind to narrow it. With no days named, it reads the last 30. A tick's, a chore's, a review's, and a task's " +
    'runs are not among them'

const RUNS_HINT = 'Every worker and plan run that passes the filters, on every page'
const FAILED_HINT =
    'Of those, the ones that ended failed, unknown, unpushed, crashed, or timeout, as Health counts them'
const RATE_HINT = "The failed runs' share of the ended ones"
const SPENT_HINT = 'What they cost, as the runtime reported it'
const TOOK_HINT = 'From its start to its end; a dash while it runs'
const REPOSITORY_HINT = 'The repositories it leased a worktree in; a dash when the journal names none'
const MODEL_HINT =
    'What served it, as its session says, or, until that is read, the model it asked for; a dash for none'

/**
 * The run explorer: the runs behind a report's figure, by the filters the figure was counted by, which its link puts
 * in the address. One sentence says which runs, then their totals, how they split by status and kind, and each run,
 * `EVIDENCE_PAGE` to a page. It is not in the nav: a figure opens it (`Evidence`).
 */
export const Route = createFileRoute('/reports/runs')({
    // Typed search params: a value that is none of its filter's is dropped, and its chip with it.
    validateSearch: (raw: Record<string, unknown>): RunsSearch => {
        const page = pageOf(raw)
        return { ...runsSearch(evidenceOf(raw)), page: page === 1 ? undefined : page }
    },
    component: RunsPage,
})

function RunsPage() {
    const raw = Route.useSearch()
    const search = evidenceOf({ ...raw })
    const page = pageOf({ ...raw })
    const query = useQuery(reportRunsQuery(runsQuery(search, page)))
    const { data } = query
    // A read that failed with nothing on screen says so once, in the panel, with Read again.
    const failed = data === undefined && query.error !== null
    return (
        <>
            <PageHeader
                title="Run explorer"
                help={HELP}
                links={!failed && <ReadoutTiles tiles={runsTiles(search, data)} testId="evidence" />}
            >
                {data === undefined
                    ? query.isPending
                        ? 'reading the runs behind the figure'
                        : null
                    : evidenceLine(search, data)}
            </PageHeader>
            <Filters search={search} found={data} />
            <Panel data-testid="evidence-runs">
                <PanelHeader label="Runs">
                    {data !== undefined && data.total > 0 && <Pages search={search} found={data} page={page} />}
                </PanelHeader>
                {data === undefined ? (
                    <PanelLoading query={query} className="min-h-72" />
                ) : (
                    <Runs found={data} search={search} />
                )}
            </Panel>
        </>
    )
}

/**
 * The match's headline figures, each held in its place while it is read. Runs filtered by how they ended have no
 * failure rate: it would be the filter's, 100% of the failed ones and 0% of the done.
 */
function runsTiles(search: EvidenceSearch, found: ReportRuns | undefined): ReadoutTile[] {
    const failed = found?.by_kind.reduce((sum, kind) => sum + kind.failed, 0)
    const running = found?.by_status.find((status) => status.status === 'running')?.runs ?? 0
    const ended = found === undefined ? 0 : found.total - running
    const tiles: (ReadoutTile | false)[] = [
        { key: 'total', label: 'runs', hint: RUNS_HINT, value: found?.total },
        { key: 'failed', label: 'failed', hint: FAILED_HINT, value: failed },
        search.status === undefined && {
            key: 'rate',
            label: 'failure rate',
            hint: RATE_HINT,
            value: failed === undefined ? undefined : isThin(ended) ? <Thin n={ended} /> : shareText(failed / ended),
        },
        {
            key: 'cost',
            label: 'spent',
            hint:
                found === undefined || found.priced === found.total
                    ? SPENT_HINT
                    : `${SPENT_HINT}: ${found.priced} of ${found.total} reported a cost`,
            value: found === undefined ? undefined : <Cost usd={found.cost_usd} />,
        },
    ]
    return tiles.filter((tile) => tile !== false)
}

/**
 * What the runs are filtered by, each filter a chip its X removes, then how the whole match splits by status and by
 * kind, each part a chip that narrows the page to it. A filter removed or added is another set than the figure
 * counted, so the figure's words leave the sentence with it.
 */
function Filters({ search, found }: { search: EvidenceSearch; found: ReportRuns | undefined }) {
    const filters = filterWords(search)
    return (
        <Panel data-testid="evidence-filters">
            <PanelHeader label="Which runs" />
            <dl className="grid grid-cols-[auto_1fr] items-center gap-x-4 gap-y-2 p-3">
                <Split name="filtered by">
                    {filters.length === 0 && (
                        <span className="text-xs text-muted-foreground">nothing but the days</span>
                    )}
                    {filters.map((filter) => (
                        <Chip key={filter.name} className="h-6 max-w-full pr-0.5">
                            <span className="text-muted-foreground">{filter.name}</span>
                            <span className="truncate text-foreground">{filter.value}</span>
                            <Button asChild variant="ghost" size="icon-xs" className="size-5">
                                <Link
                                    to="/reports/runs"
                                    search={runsSearch(
                                        refined(search, Object.fromEntries(filter.keys.map((k) => [k, undefined]))),
                                    )}
                                    // Never the current page: its search holds the filter this one leaves out.
                                    activeOptions={{ explicitUndefined: true }}
                                    aria-label={`Remove the ${filter.name} filter`}
                                >
                                    <X aria-hidden />
                                </Link>
                            </Button>
                        </Chip>
                    ))}
                </Split>
                <Split name="by status">
                    {found?.by_status.map((part) => (
                        <Part
                            key={part.status}
                            to={refined(search, { status: [part.status] })}
                            whole={found.by_status.length === 1}
                            name={`status ${part.status}`}
                        >
                            <Chip tone={part.failed ? 'failed' : 'plain'} className="gap-1.5">
                                <Word word={part.status} />
                                <span className="readout">{part.runs}</span>
                            </Chip>
                        </Part>
                    ))}
                </Split>
                <Split name="by kind">
                    {found?.by_kind.map((part) => (
                        <Part
                            key={part.kind}
                            to={refined(search, { kind: [part.kind] })}
                            whole={found.by_kind.length === 1}
                            name={`kind ${part.kind}`}
                        >
                            <Chip className="gap-1.5">
                                <Word word={part.kind} />
                                <span className="readout">{part.runs}</span>
                            </Chip>
                        </Part>
                    ))}
                </Split>
            </dl>
        </Panel>
    )
}

/** One line of the filters panel: its name, then its chips, its height held while they are read. */
function Split({ name, children }: { name: string; children: ReactNode }) {
    return (
        <>
            <dt className="panel-label">{name}</dt>
            <dd className="flex min-h-6 min-w-0 flex-wrap items-center gap-1.5">{children}</dd>
        </>
    )
}

/** A part of the match, opening it alone; the only part is the page as it is, so it opens nothing. */
function Part({
    to,
    whole,
    name,
    children,
}: {
    to: EvidenceSearch
    whole: boolean
    name: string
    children: ReactNode
}) {
    return whole ? (
        children
    ) : (
        <Link
            to="/reports/runs"
            search={runsSearch(to)}
            activeOptions={{ explicitUndefined: true }}
            title={`Only ${name}`}
            className="rounded-sm hover:brightness-125"
        >
            {children}
        </Link>
    )
}

/** Which of the runs the page lists, and the pages either side: `1–200 of 1234`. */
function Pages({ search, found, page }: { search: EvidenceSearch; found: ReportRuns; page: number }) {
    if (found.runs.length === found.total) {
        return <span className="readout text-xs text-muted-foreground">{found.total}</span>
    }
    const last = Math.ceil(found.total / EVIDENCE_PAGE)
    return (
        <nav aria-label="Pages of runs" className="flex items-center gap-1">
            <Step search={search} to={page > 1 ? Math.min(page - 1, last) : null} label="Newer runs">
                <ChevronLeft aria-hidden />
            </Step>
            <span className="readout text-xs text-muted-foreground" data-testid="evidence-range">
                {found.runs.length === 0
                    ? `none of ${found.total}`
                    : `${found.offset + 1}–${found.offset + found.runs.length} of ${found.total}`}
            </span>
            <Step search={search} to={page < last ? page + 1 : null} label="Older runs">
                <ChevronRight aria-hidden />
            </Step>
        </nav>
    )
}

/** A step to another page of the same runs, or, with none that way, its button disabled in its place. */
function Step({
    search,
    to,
    label,
    children,
}: {
    search: EvidenceSearch
    to: number | null
    label: string
    children: ReactNode
}) {
    if (to === null) {
        return (
            <Button variant="ghost" size="icon-xs" disabled aria-label={label}>
                {children}
            </Button>
        )
    }
    return (
        <Button asChild variant="ghost" size="icon-xs">
            <Link
                to="/reports/runs"
                search={{ ...runsSearch(search), page: to === 1 ? undefined : to }}
                activeOptions={{ explicitUndefined: true }}
                aria-label={label}
            >
                {children}
            </Link>
        </Button>
    )
}

/** The page's runs, newest first, each opening its own page and its ticket's. */
function Runs({ found, search }: { found: ReportRuns; search: EvidenceSearch }) {
    if (found.total === 0) {
        const { from, to } = search
        return (
            <Empty size="panel">
                {from !== undefined && to !== undefined && to < from
                    ? 'no run: the days end before they start'
                    : 'no worker or plan run passes these filters'}
            </Empty>
        )
    }
    if (found.runs.length === 0) {
        return <Empty size="panel">no run on this page: the newer ones hold every run there is</Empty>
    }
    return (
        <ReportTable
            rows={found.runs}
            columns={runColumns(modelNames(runModelIds(found.runs)))}
            rowKey={(run) => String(run.id)}
            label="Runs"
            className="px-3 pb-3"
            testId="evidence-table"
            rowTestId={(run) => `evidence-run-${run.id}`}
        />
    )
}

/** The runs table's columns, each model named as `names` does. */
function runColumns(names: ReadonlyMap<string, string>): ReportColumn<ReportRun>[] {
    return [
        { key: 'run', kind: 'word', label: 'run', cell: (run) => <RunLink id={run.id} /> },
        {
            key: 'status',
            kind: 'word',
            label: 'status',
            cell: (run) => (
                <span className="inline-flex items-center gap-1.5 font-mono text-xs">
                    <RunDot state={run.state} />
                    <Word word={run.status} />
                </span>
            ),
            tone: (run) => run.state === 'failed' && 'text-status-failed',
        },
        {
            key: 'kind',
            kind: 'word',
            label: 'kind',
            cell: (run) => (
                <span className="flex gap-1">
                    <Chip word={run.kind} />
                    {run.reasons.map((reason) => (
                        <Chip key={reason} word={reason} />
                    ))}
                </span>
            ),
        },
        { key: 'ticket', kind: 'word', label: 'ticket', cell: (run) => <TicketLink ticketKey={run.ticket_key} /> },
        { key: 'title', kind: 'free', label: 'title', cell: (run) => <TicketTitle title={run.ticket_title} /> },
        {
            key: 'repository',
            kind: 'word',
            label: 'repository',
            hint: REPOSITORY_HINT,
            cell: (run) => (run.repos.length === 0 ? '–' : run.repos.join(', ')),
            muted: true,
        },
        {
            key: 'model',
            kind: 'word',
            label: 'model',
            hint: MODEL_HINT,
            cell: (run) =>
                run.model === null && run.models.status === 'no_session' ? (
                    '–'
                ) : (
                    <RunModel run={run} names={names} headed className="font-mono text-xs" />
                ),
            muted: true,
        },
        {
            key: 'took',
            kind: 'figure',
            label: 'took',
            hint: TOOK_HINT,
            cell: (run) => (run.minutes === null ? '–' : minutesText(run.minutes)),
        },
        { key: 'cost', kind: 'figure', label: 'cost', cell: (run) => <Cost usd={run.cost_usd} />, muted: true },
        { key: 'started', kind: 'age', label: 'started', cell: (run) => <Age at={run.started_at} variant="ago" /> },
    ]
}
