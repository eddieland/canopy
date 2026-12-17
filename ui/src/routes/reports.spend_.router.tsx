import { useQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import type { ReactNode } from 'react'

import { spendRouterQuery } from '@/api/queries'
import type { SpendBreakdownRange } from '@/api/queries'
import { SPEND_KINDS } from '@/api/types'
import type { SpendKind, SpendRouter } from '@/api/types'
import { ChartTable } from '@/components/chart-table'
import { Cost } from '@/components/cost'
import { DayChart, DayChartLegend } from '@/components/day-chart'
import { Empty, PageHeader, Panel, PanelHeader, PanelLoading } from '@/components/panel'
import { ReadoutTiles } from '@/components/readout-tiles'
import type { ReadoutTile } from '@/components/readout-tiles'
import { ReportTable } from '@/components/report-table'
import type { ReportColumn } from '@/components/report-table'
import { Clipped } from '@/components/tip'
import { WindowToggle } from '@/components/window-toggle'
import { barPercent } from '@/lib/chart'
import { useClock } from '@/lib/clock'
import { costText } from '@/lib/cost-total'
import { counted } from '@/lib/descriptions'
import { withoutVariant } from '@/lib/models'
import { windowName } from '@/lib/report-window'
import { mixBars, mixCellHint, mixDays, mixSeries, perSentRun, routerLine, sentGroups } from '@/lib/router-page'
import type { MixDay, MixSeries, SentGroup, SentRow } from '@/lib/router-page'
import {
    DEFAULT_WINDOW,
    dayName,
    kindsOffered,
    modelFailedHint,
    modelFailedText,
    shareText,
    SPEND_WINDOWS,
    spendWindow,
} from '@/lib/spend'
import { cn } from '@/lib/utils'

interface RouterSearch {
    router?: string | undefined
    days?: number | undefined
    hours?: number | undefined
    kind?: SpendKind | undefined
}

// What the page shows on every visit, on its title's hover: its description is the window's state.
const HELP =
    'What one router did with the runs that asked for it: a router is a name a provider serves by picking one of its ' +
    'models, so what a run cost depends on where it was sent. The runs at each variant asked for, over the models ' +
    'that served them, each with its runs, what they spent on it, per run, and how many failed; then what the ' +
    'router sent its runs on to by day, or by hour of the last 24, so a change in what it picks shows as a change ' +
    'of color. A run sent on to two models is one run of the router and a run under each model. The window and ' +
    "the kind are the Spend page's."

const RUNS_HINT =
    'For the router or a variant, the runs that asked for it, each counted once. For a model, the runs it wrote a ' +
    'reply of: a run sent on to two models counts under each'
const SPENT_HINT = "For a model, what the runs spent on it alone, and its share of its group's spend on hover"
const PER_RUN_HINT = 'What they spent over the runs: for a model, what a run it served spent on it'
const FAILED_HINT =
    'Of the runs that ended, those that failed, as the Health page counts them. A run that failed after two models ' +
    'served it is a failure under each, and the router picks by the work, so a model given the hard runs reads ' +
    'worse than it is. Hover a figure for the share'

/**
 * One router's runs over the Spend page's window (`?router=`, as `provider/model`): what it sent them on to. Its
 * figures, then the runs at each variant asked for over the models that served them, then the mix by day, or by hour
 * for `?hours=24`. `?kind=` keeps one kind's runs, as By router's filter does; the window is `?days=` or `?hours=`.
 */
export const Route = createFileRoute('/reports/spend_/router')({
    // Typed search params: a window the Spend page does not offer reads as the week, and a kind it does not count
    // as every kind.
    validateSearch: (search: Record<string, unknown>): RouterSearch => {
        const picked = spendWindow(search)
        return {
            router: typeof search['router'] === 'string' && search['router'] !== '' ? search['router'] : undefined,
            days: picked?.days,
            hours: picked?.hours,
            kind: SPEND_KINDS.find((k) => k === search['kind']),
        }
    },
    component: RouterPage,
})

function RouterPage() {
    const search = Route.useSearch()
    const navigate = Route.useNavigate()
    const shown = rangeOf(search)
    const crumb = (
        <Link to="/reports/spend" search={{ days: search.days, hours: search.hours }} activeOptions={{ exact: true }}>
            Spend
        </Link>
    )
    if (search.router === undefined) {
        return (
            <>
                <PageHeader parents={crumb} title="Router" help={HELP} />
                <Panel>
                    <Empty size="panel">
                        No router named. The Spend page&apos;s By router table links each one here.
                    </Empty>
                </Panel>
            </>
        )
    }
    return (
        <Found
            router={withoutVariant(search.router)}
            shown={shown}
            kind={search.kind}
            crumb={crumb}
            controls={
                <WindowToggle
                    windows={SPEND_WINDOWS}
                    shown={shown}
                    testId="router"
                    onPick={(picked) => {
                        // The week, the default, needs no search; the router and the kind stay as they are.
                        const week = picked === DEFAULT_WINDOW
                        void navigate({
                            search: (prev) => ({
                                ...prev,
                                days: week ? undefined : picked.days,
                                hours: week ? undefined : picked.hours,
                            }),
                        })
                    }}
                />
            }
        />
    )
}

// The window the search names, the week when it names none.
function rangeOf(search: RouterSearch): SpendBreakdownRange {
    if (search.hours !== undefined) {
        return { hours: search.hours }
    }
    return search.days === undefined ? DEFAULT_WINDOW : { days: search.days }
}

/** The page for a router named: its header, and its panels once its runs are read. */
function Found({
    router,
    shown,
    kind,
    crumb,
    controls,
}: {
    router: string
    shown: SpendBreakdownRange
    kind: SpendKind | undefined
    crumb: ReactNode
    controls: ReactNode
}) {
    const query = useQuery(spendRouterQuery(router, shown))
    const { data } = query
    const groups = data === undefined ? [] : sentGroups(data, kind)
    const pitch = shown.hours === undefined ? 'day' : 'hour'
    return (
        <>
            <PageHeader parents={crumb} title="router" subject={router} help={HELP} controls={controls}>
                {data === undefined ? (query.isPending ? 'reading its runs' : null) : routerLine(groups, shown)}
            </PageHeader>
            {data === undefined ? (
                <Panel>
                    <PanelLoading query={query} className="min-h-40" />
                </Panel>
            ) : (
                <>
                    <Panel data-testid="router-sent">
                        <PanelHeader label="Sent on to">
                            <KindFilter kinds={kindsOffered(data.asked, kind)} chosen={kind} />
                        </PanelHeader>
                        {groups.length === 0 ? (
                            <Empty size="panel">
                                No run asked for {router} and was sent on in these {windowName(shown)}. A longer window
                                may hold some.
                            </Empty>
                        ) : (
                            <>
                                <Figures groups={groups} />
                                <SentTable groups={groups} />
                            </>
                        )}
                    </Panel>
                    {groups.length > 0 && (
                        <Panel data-testid="router-mix">
                            <PanelHeader label={`Mix by ${pitch}`} />
                            <Mix found={data} kind={kind} pitch={pitch} />
                        </Panel>
                    )}
                </>
            )}
        </>
    )
}

/** The kind filter, the Spend page's look: `all`, then each kind the router has runs of in the window. */
function KindFilter({ kinds, chosen }: { kinds: SpendKind[]; chosen: SpendKind | undefined }) {
    return (
        <nav aria-label="Filter by kind" className="flex flex-wrap items-center gap-1" data-testid="router-kind">
            <span className="mr-1 font-mono text-xs text-muted-foreground">kind</span>
            {[undefined, ...kinds].map((k) => (
                <Link
                    key={k ?? 'all'}
                    to="/reports/spend/router"
                    search={(prev) => ({ ...prev, kind: k })}
                    resetScroll={false}
                    data-selected={chosen === k}
                    className={cn(
                        'flex h-6 min-w-0 items-center gap-1.5 rounded-sm px-2 font-mono text-xs',
                        'text-muted-foreground hover:bg-surface-raised hover:text-foreground',
                        'data-[selected=true]:bg-accent/16 data-[selected=true]:text-foreground',
                    )}
                >
                    {k ?? 'all'}
                </Link>
            ))}
        </nav>
    )
}

/** The router's headline figures: all its runs, what they spent, per run, how many failed, and the models used. */
function Figures({ groups }: { groups: readonly SentGroup[] }) {
    const [all] = groups
    if (all === undefined) {
        return null
    }
    const tiles: ReadoutTile[] = [
        { key: 'spent', label: 'spent', value: <Cost usd={all.head.cost_usd} /> },
        { key: 'runs', label: 'runs', hint: 'The runs that asked for it, each counted once', value: all.head.runs },
        { key: 'per-run', label: 'per run', value: <Cost usd={perSentRun(all.head)} /> },
        { key: 'failed', label: 'failed', hint: modelFailedHint(all.head), value: modelFailedText(all.head) },
        { key: 'models', label: 'models', hint: 'The models it sent those runs on to', value: all.models.length },
    ]
    return <ReadoutTiles tiles={tiles} testId="router-total" className="flex flex-wrap gap-x-8 gap-y-3 p-3" />
}

const SENT_COLUMNS = (spent: readonly number[]): ReportColumn<SentRow>[] => [
    { key: 'name', kind: 'free', label: 'asked for, and served by', cell: (row) => <SentName row={row} /> },
    { key: 'runs', kind: 'figure', label: 'runs', hint: RUNS_HINT, cell: (row) => row.runs },
    {
        key: 'spent',
        kind: 'bar',
        label: 'spent',
        hint: SPENT_HINT,
        cell: (row) => <Cost usd={row.cost_usd} />,
        tip: (row) => (row.share === null ? undefined : `${shareText(row.share)} of what these runs spent`),
        bar: (row) => barPercent(row.cost_usd, spent),
    },
    {
        key: 'share',
        kind: 'figure',
        label: 'share',
        hint: "A model's part of what its group's runs spent",
        cell: (row) => (row.of === 'model' ? shareText(row.share) : ''),
        muted: true,
    },
    {
        key: 'per-run',
        kind: 'figure',
        label: 'per run',
        hint: PER_RUN_HINT,
        cell: (row) => <Cost usd={perSentRun(row)} />,
    },
    {
        key: 'failed',
        kind: 'figure',
        label: 'failed',
        hint: FAILED_HINT,
        cell: modelFailedText,
        tip: modelFailedHint,
    },
]

/** The runs at each variant asked for, a group each, its head the runs counted once, over the models that served. */
function SentTable({ groups }: { groups: readonly SentGroup[] }) {
    const spent = groups.flatMap((g) => [g.head, ...g.models]).map((row) => row.cost_usd)
    return (
        <ReportTable
            groups={groups.map((g) => ({ key: g.key, headRow: g.head, rows: g.models }))}
            columns={SENT_COLUMNS(spent)}
            rowKey={(row) => row.key}
            label="What the router sent its runs on to"
            testId="router-sent-table"
            rowTestId={(row) => `router-sent-${row.of}`}
        />
    )
}

/** A row's name, in mono as every page sets a model's id: the router, what its runs asked for, or a model. */
function SentName({ row }: { row: SentRow }) {
    if (row.of === 'router') {
        return (
            <span className="flex items-baseline gap-2">
                <Clipped text={row.name} className="block readout" />
                <span className="text-xs text-muted-foreground">every variant</span>
            </span>
        )
    }
    return <Clipped text={row.name} className="block readout" />
}

// What a cell of the mix table says: the dollars, or a dash for a day none of the runs started on.
function spentText(usd: number): string {
    return usd === 0 ? '–' : costText(usd)
}

/**
 * What the router's runs spent on each model by day, or hour, as stacked bars in the models' fills by rank, with the
 * legend under it, then the same numbers as a table, since the chart is for the eye.
 */
function Mix({ found, kind, pitch }: { found: SpendRouter; kind: SpendKind | undefined; pitch: 'day' | 'hour' }) {
    const clock = useClock()
    const series = mixSeries(found, kind)
    const days = mixDays(found, kind, series)
    const bars = mixBars(days, series, clock)
    const columns: ReportColumn<MixDay>[] = [
        { key: 'day', kind: 'name', label: pitch, cell: (day) => dayName(day, clock) },
        {
            key: 'spent',
            kind: 'figure',
            label: 'spent',
            cell: (day) => spentText(day.total),
        },
        ...series.map((s: MixSeries, i): ReportColumn<MixDay> => ({
            key: s.key,
            kind: 'figure',
            label: s.label,
            cell: (day) => spentText(day.sent[i]?.cost_usd ?? 0),
            tip: (day) => mixCellHint(day, i),
        })),
    ]
    return (
        <div className="flex flex-col gap-4 p-3">
            {/* Measured afresh for each window: another count of bars is another pitch. */}
            <DayChart key={bars.length} bars={bars} testId="router-mix" />
            <DayChartLegend series={series} testId="router-mix" />
            <ChartTable
                what={counted(days.length, pitch)}
                label={`What it sent its runs on to by ${pitch}`}
                className="max-h-60 overflow-x-auto"
                testId="router-mix-table-scroll"
            >
                <ReportTable
                    rows={days.toReversed()}
                    columns={columns}
                    rowKey={(day) => day.day}
                    label={`What it sent its runs on to by ${pitch}`}
                    scroll={false}
                    testId="router-mix-table"
                    rowTestId={(day) => `router-mix-day-${day.day}`}
                />
            </ChartTable>
        </div>
    )
}
