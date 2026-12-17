import { Link } from '@tanstack/react-router'

import type { SpendBreakdownRange } from '@/api/queries'
import type { SpendKind } from '@/api/types'
import { Cost } from '@/components/cost'
import { ReportTable } from '@/components/report-table'
import type { ReportColumn } from '@/components/report-table'
import { Clipped } from '@/components/tip'
import { barPercent } from '@/lib/chart'
import { costText } from '@/lib/cost-total'
import { modelNames, withoutVariant } from '@/lib/models'
import { perRouterRun, perRouterTicket, routerRows, routerTicketHint } from '@/lib/router-spend'
import type { RouterGroup, RouterRow } from '@/lib/router-spend'
import { DEFAULT_WINDOW, modelFailedHint, modelFailedText, shareText } from '@/lib/spend'

const RUNS_HINT = 'The runs that asked for it and were sent on to another model, each counted once'
const PER_RUN_HINT = 'What its runs spent over how many they are: how one variant of a router reads against another'
const FAILED_HINT =
    'Of its runs that ended, those that failed, as the Health page counts them. Tickets differ, so a variant tried ' +
    'on a few hard ones reads worse than it is. Hover a figure for the share'
const TICKET_HINT =
    'What each ticket its runs name cost at it, over however many runs that took: a cheap run that needs three ' +
    'resumes is not cheap. Hover a figure for the tickets and the runs each took'
const IMPLEMENT_HINT = "What a run that started a ticket's work cost: an implement"
const RESUME_HINT = "What a run that carried a ticket's work on cost: a resume"
const SENT_HINT = 'The models that served its runs, each with its share of what they spent, the dearest first'

// What a run cost: one figure, or, for the workers' runs, an implement's and a resume's apart.
const RUN_COLUMNS: ReportColumn<RouterRow>[] = [
    {
        key: 'per-run',
        kind: 'figure',
        label: 'per run',
        hint: PER_RUN_HINT,
        cell: (row) => <Cost usd={perRouterRun(row)} />,
    },
]
const WORKER_RUN_COLUMNS: ReportColumn<RouterRow>[] = [
    {
        key: 'implement',
        kind: 'figure',
        label: 'implement',
        hint: IMPLEMENT_HINT,
        cell: (row) => <Cost usd={perRouterRun(row.implement)} />,
    },
    {
        key: 'resume',
        kind: 'figure',
        label: 'resume',
        hint: RESUME_HINT,
        cell: (row) => <Cost usd={perRouterRun(row.resume)} />,
    },
]

/**
 * What the runs that asked for a router spent, by router (`routerGroups`), the most costly first: its runs, each
 * counted once whatever it was sent on to, what they spent with a bar of the dearest's, per run, how many of its
 * ended runs failed, and the models it sent them on to, each with its share of the spend. A router asked for at more
 * than one variant has a row for each under its own, named by the variant, so one variant reads against another.
 * Beside a run's cost, a ticket's: what each ticket the runs name cost, however many runs it took. Showing the
 * workers' runs alone (`kind`), a run's cost is two, an implement's and a resume's, since a first run costs more than
 * one that carries on. A router's name opens its page, over the window shown (`range`) and the same kind. The page
 * shows it only when it has a router to show.
 */
export function RouterSpend({
    groups,
    kind,
    range,
}: {
    groups: readonly RouterGroup[]
    kind: SpendKind | undefined
    range: SpendBreakdownRange
}) {
    return (
        <ReportTable
            groups={groups.map((group) => ({ key: group.router, headRow: group.total, rows: group.variants }))}
            columns={routerColumns(routerRows(groups), kind, range)}
            rowKey={(row) => row.key}
            label="Spend by router"
            testId="spend-router-table"
            rowTestId="spend-router-variant"
        />
    )
}

function routerColumns(
    rows: readonly RouterRow[],
    kind: SpendKind | undefined,
    range: SpendBreakdownRange,
): ReportColumn<RouterRow>[] {
    const perRun = kind === 'workers' ? WORKER_RUN_COLUMNS : RUN_COLUMNS
    const spent = rows.map((row) => row.cost_usd)
    const names = modelNames(rows.flatMap((row) => row.served.map((s) => s.model)))
    return [
        {
            key: 'router',
            kind: 'free',
            label: 'router',
            cell: (row) => <RouterName row={row} kind={kind} range={range} />,
        },
        { key: 'runs', kind: 'figure', label: 'runs', hint: RUNS_HINT, cell: (row) => row.runs },
        {
            key: 'spent',
            kind: 'bar',
            label: 'spent',
            cell: (row) => <Cost usd={row.cost_usd} />,
            bar: (row) => barPercent(row.cost_usd, spent),
        },
        ...perRun,
        {
            key: 'per-ticket',
            kind: 'figure',
            label: 'per ticket',
            hint: TICKET_HINT,
            cell: (row) => <Cost usd={perRouterTicket(row)} />,
            tip: routerTicketHint,
        },
        {
            key: 'failed',
            kind: 'figure',
            label: 'failed',
            hint: FAILED_HINT,
            cell: modelFailedText,
            tip: modelFailedHint,
        },
        {
            key: 'sent',
            kind: 'free',
            label: 'sent on to',
            hint: SENT_HINT,
            cell: (row) => sentText(row, names),
            tip: sentFact,
            muted: true,
        },
    ]
}

/**
 * A row's name: the router, or what its runs asked for whole, in mono as every page sets a model's id, a link to the
 * router's page over the same window and kind; under a router's own row, the variant alone, `@high`, or `default` for
 * the runs that asked for the router at none.
 */
function RouterName({ row, kind, range }: { row: RouterRow; kind: SpendKind | undefined; range: SpendBreakdownRange }) {
    if (!row.member) {
        return (
            <Link
                to="/reports/spend/router"
                search={{
                    router: withoutVariant(row.name),
                    // The week, the page's default, needs no search.
                    days: range.days === DEFAULT_WINDOW.days ? undefined : range.days,
                    hours: range.hours,
                    kind,
                }}
                className="block text-accent hover:underline"
                data-testid="spend-router-link"
            >
                <Clipped text={row.name} className="block readout" />
            </Link>
        )
    }
    if (row.variant === null) {
        return <span className="text-muted-foreground">default</span>
    }
    return <span className="readout">@{row.variant}</span>
}

// The models a row's runs were sent on to, each by its short name with its share: `gpt-5 70% · claude-sonnet 30%`.
function sentText(row: RouterRow, names: ReadonlyMap<string, string>): string {
    return row.served.map((s) => `${names.get(s.model) ?? s.model} ${shareText(s.share)}`).join(' · ')
}

// The same whole, on hover: each model's id and what the runs spent on it.
function sentFact(row: RouterRow): string | undefined {
    return row.served.length === 0 ? undefined : row.served.map((s) => `${s.model} ${costText(s.cost_usd)}`).join(', ')
}
