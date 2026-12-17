import { useQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'

import { trialsReportQuery } from '@/api/queries'
import type { TrialLine, TrialNamed, TrialsReport, TrialTicket } from '@/api/types'
import { Age } from '@/components/age'
import { Cost } from '@/components/cost'
import { Empty, PageHeader, Panel, PanelHeader, PanelLoading, PanelSkeleton } from '@/components/panel'
import { ReportTable } from '@/components/report-table'
import type { ReportColumn } from '@/components/report-table'
import { TicketLink } from '@/components/ticket-link'
import { Hinted } from '@/components/tip'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { counted } from '@/lib/descriptions'
import {
    armName,
    bySize,
    configText,
    failedText,
    perTicket,
    perTicketCost,
    rateText,
    ticketFailedText,
    trialsCounts,
    trialsLine,
    trialUntil,
    uncostedText,
} from '@/lib/trial-report'

interface TrialsSearch {
    until?: string | undefined
}

// What the page shows on every visit, on its title's hover: its description is the trial's state.
const HELP = [
    "A workers' model trial, [runtime.trials.worker] in your private config: the tickets it drew at random into its",
    'arms and its control, and what their worker runs came to. Each arm is read against the control of its own plan',
    'size, with runs and resumes per ticket, the share of runs that failed, and the cost per ticket. The same figures',
    'as canopy trial report worker. Read it before you change runtime.models.',
].join(' ')

// What the control is, on its name's hover.
const CONTROL_HINT = 'The tickets the draw left alone: their workers ran on the model they would have without the trial'

// What a failed run is, as the report counts one.
const FAILED_HINT = 'ended failed, crashed, timed out, unpushed, or unknown: they pushed nothing a reviewer could read'

/**
 * A workers' model trial (DESIGN §13), as `canopy trial report worker` reads it: each arm against the control within
 * each plan size, then each ticket it drew. The trial is `?until=`, its last day; the one that drew most recently
 * needs no search, and a toggle picks among them once there are several.
 */
export const Route = createFileRoute('/reports/trials')({
    // Typed search params: a day misspelled is dropped, which reads as the newest trial.
    validateSearch: (search: Record<string, unknown>): TrialsSearch => ({ until: trialUntil(search) }),
    component: TrialsPage,
})

function TrialsPage() {
    const search = Route.useSearch()
    const navigate = Route.useNavigate()
    const query = useQuery(trialsReportQuery(search.until))
    const { data } = query
    // A read that failed with nothing on screen says so once, in the first panel, with Read again.
    const failed = data === undefined && query.error !== null
    return (
        <>
            <PageHeader
                title="Trials"
                help={HELP}
                controls={
                    data !== undefined &&
                    data.trials.length > 1 && (
                        <TrialToggle
                            trials={data.trials}
                            shown={data.until}
                            onPick={(until) => {
                                // The newest trial is the page with no search, so its link is the nav's.
                                void navigate({
                                    search: { until: until === data.trials[0]?.until ? undefined : until },
                                })
                            }}
                        />
                    )
                }
            >
                {data === undefined ? (query.isPending ? 'reading the trial' : null) : trialsLine(trialsCounts(data))}
            </PageHeader>
            <Panel data-testid="trials-arms">
                <PanelHeader label="Arms against the control" />
                {data === undefined ? <PanelLoading query={query} className="min-h-48" /> : <Arms found={data} />}
            </Panel>
            {!failed && (
                <Panel data-testid="trials-tickets">
                    <PanelHeader label="Each ticket" />
                    {data === undefined ? (
                        <PanelSkeleton rows={4} className="min-h-32" />
                    ) : (
                        <Tickets tickets={data.tickets} />
                    )}
                </Panel>
            )}
        </>
    )
}

/** The trials that drew a ticket, each by its last day, the newest first: the one shown is on. */
function TrialToggle({
    trials,
    shown,
    onPick,
}: {
    trials: readonly TrialNamed[]
    shown: string | null
    onPick: (until: string) => void
}) {
    return (
        <ToggleGroup
            type="single"
            value={shown ?? ''}
            aria-label="Trial, by its last day"
            onValueChange={(value) => {
                // Pressing the trial shown turns it off, which reads as no value: keep it.
                if (value !== '') {
                    onPick(value)
                }
            }}
        >
            {trials.map((trial) => (
                <ToggleGroupItem
                    key={trial.until}
                    value={trial.until}
                    title={`${counted(trial.tickets, 'ticket')} drawn`}
                    data-testid={`trials-trial-${trial.until}`}
                >
                    {trial.until}
                </ToggleGroupItem>
            ))}
        </ToggleGroup>
    )
}

/**
 * The trial's lines, a group for each plan size: its control, then its arms, each with its tickets, its runs and
 * resumes per ticket, the share of its runs that failed, and its cost per ticket. Then what the config says of the
 * trial now, and how to read a line with too few tickets.
 */
function Arms({ found }: { found: TrialsReport }) {
    if (found.until === null) {
        return (
            <Empty size="panel">
                {found.configured === null
                    ? 'no model trial has drawn a ticket yet: set [runtime.trials.worker] in your private config'
                    : `no ticket drawn yet: the trial until ${found.configured.until} draws at a first implement`}
            </Empty>
        )
    }
    if (found.lines.length === 0) {
        return <Empty size="panel">no ticket was drawn into a trial ending {found.until}</Empty>
    }
    return (
        <div className="flex flex-col gap-3 px-3 pb-3">
            <ReportTable
                groups={bySize(found.lines).map((size) => ({
                    key: size.size,
                    head: <span className="font-mono">{size.size}</span>,
                    rows: size.lines,
                    testId: `trials-size-${size.size}`,
                }))}
                columns={LINE_COLUMNS}
                rowKey={(line) => `${line.size}:${line.arm ?? ''}`}
                label="Arms against the control"
                className="max-h-96"
                testId="trials-line-table"
                rowTestId="trials-line"
            />
            <p className="text-sm text-muted-foreground" data-testid="trials-config">
                {configText(found.until, found.configured)}
            </p>
            <p className="text-xs text-muted-foreground" data-testid="trials-limits">
                Read each arm against the control of its own size: the draw is balanced within a size, never across
                them. Under {found.too_few_under} tickets, a line&apos;s rates are too few to read.
            </p>
        </div>
    )
}

// A line's columns: its arm, its tickets, and its rates, as the command prints them, then whether they are too few.
const LINE_COLUMNS: ReportColumn<TrialLine>[] = [
    { key: 'arm', kind: 'name', label: 'arm', cell: (line) => <Arm arm={line.arm} /> },
    { key: 'tickets', kind: 'figure', label: 'tickets', cell: (line) => line.tickets },
    {
        key: 'runs',
        kind: 'figure',
        label: 'runs/ticket',
        hint: 'Worker runs, implements and resumes, per ticket',
        cell: (line) => rateText(perTicket(line.runs, line.tickets), 1),
        tip: (line) => `${counted(line.runs, 'run')} on ${counted(line.tickets, 'ticket')}`,
    },
    {
        key: 'resumes',
        kind: 'figure',
        label: 'resumes/ticket',
        hint: 'Of those, the resumes: each one is a PR that needed more work',
        cell: (line) => rateText(perTicket(line.resumes, line.tickets), 1),
        tip: (line) => `${counted(line.resumes, 'resume')} on ${counted(line.tickets, 'ticket')}`,
    },
    {
        key: 'failed',
        kind: 'figure',
        label: 'failed',
        hint: `The share of its runs that ${FAILED_HINT}`,
        cell: failedText,
        tip: (line) => `${line.failed} of ${counted(line.runs, 'run')}`,
        tone: (line) => line.failed > 0 && 'text-status-blocked',
    },
    {
        key: 'cost',
        kind: 'figure',
        label: '$/ticket',
        hint: 'What its runs cost, per ticket',
        cell: perTicketCost,
        tip: uncostedText,
    },
    {
        key: 'too-few',
        kind: 'word',
        label: null,
        cell: (line) => (line.too_few ? 'too few' : ''),
        muted: true,
    },
]

/** An arm by its model, or the control, which says on hover what it is. */
function Arm({ arm }: { arm: string | null }) {
    return arm === null ? (
        <Hinted hint={CONTROL_HINT}>{armName(arm)}</Hinted>
    ) : (
        <span className="font-mono">{armName(arm)}</span>
    )
}

/** Each ticket the trial drew, the newest draw first, with what its worker runs came to. */
function Tickets({ tickets }: { tickets: TrialTicket[] }) {
    if (tickets.length === 0) {
        return <Empty size="panel">no ticket drawn</Empty>
    }
    return (
        <ReportTable
            rows={tickets}
            columns={TICKET_COLUMNS}
            rowKey={(t) => t.ticket_key}
            label="Each ticket"
            testId="trials-ticket-table"
            rowTestId={(t) => `trials-ticket-${t.ticket_key}`}
        />
    )
}

// A ticket's columns: the ticket, the size and the arm it was drawn into, its worker runs, and when it was drawn.
const TICKET_COLUMNS: ReportColumn<TrialTicket>[] = [
    { key: 'ticket', kind: 'name', label: 'ticket', cell: (t) => <TicketLink ticketKey={t.ticket_key} /> },
    {
        key: 'size',
        kind: 'word',
        label: 'size',
        hint: "Its approved plan's size, the planner's effort, which the draw was balanced within",
        cell: (t) => <span className="font-mono">{t.size}</span>,
        muted: true,
    },
    { key: 'arm', kind: 'word', label: 'arm', cell: (t) => <Arm arm={t.arm} /> },
    {
        key: 'runs',
        kind: 'figure',
        label: 'runs',
        hint: 'Its worker runs, implements and resumes',
        cell: (t) => t.runs,
    },
    {
        key: 'resumes',
        kind: 'figure',
        label: 'resumes',
        cell: (t) => t.resumes,
        muted: true,
    },
    {
        key: 'failed',
        kind: 'figure',
        label: 'failed',
        hint: `Its runs that ${FAILED_HINT}`,
        cell: ticketFailedText,
        tone: (t) => t.failed > 0 && 'text-status-blocked',
    },
    {
        key: 'cost',
        kind: 'figure',
        label: 'cost',
        cell: (t) => <Cost usd={t.runs === 0 ? null : t.cost_usd} />,
        tip: (t) => (t.uncosted ? 'Leaves out a run whose cost is unknown' : undefined),
    },
    { key: 'drawn', kind: 'age', label: 'drawn', cell: (t) => <Age at={t.drawn_at} variant="ago" /> },
]
