import { useQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useState } from 'react'

import { reportChangesQuery, reportComparisonQuery } from '@/api/queries'
import type { ChangesReport, ComparisonReport, Insight, InsightDays, SetupChange } from '@/api/types'
import { DateField } from '@/components/input'
import { Empty, PageHeader, Panel, PanelHeader, PanelLoading, PanelSkeleton } from '@/components/panel'
import { ReportTable } from '@/components/report-table'
import type { ReportColumn } from '@/components/report-table'
import { TickLink } from '@/components/tick-link'
import { Tipped } from '@/components/tip'
import { FigureName, Samples } from '@/components/what-changed'
import { WindowToggle } from '@/components/window-toggle'
import { counted } from '@/lib/descriptions'
import { figureKey, INSIGHT_WINDOWS, insightDays, insightSentence, ofVerdict, toneOf } from '@/lib/insights'
import { dayOf, dayText } from '@/lib/sessions'
import {
    changeKey,
    changeText,
    comparisonLine,
    DEFAULT_COMPARE_DAYS,
    differenceText,
    quietComparison,
    settingsTip,
    sideOf,
} from '@/lib/setup-changes'

interface ChangesSearch {
    at?: string | undefined
    days?: InsightDays | undefined
}

// What the page shows on every visit, on its title's hover: its description is the comparison's one line.
const HELP = [
    "What changed of the workspace: its settings, the models its agents ask for, and the overseer's definitions, as",
    'the tick that first ran under each recorded it. And the figures of the days before a day against as many from it',
    'on, with the runs behind each. Pick any day, or press one in the log.',
].join(' ')

const VERDICTS: Record<Insight['verdict'], string> = {
    moved: 'yes',
    steady: 'no',
    thin: 'too few to say',
}

/**
 * Changes: the figures of the days before a day against as many from it on (`?at=`, `?days=`, 7, 14, or 30 a side),
 * what else changed in those days, and the log of what changed over the last year, each day a press from its own
 * comparison. With no `?at=`, the newest change with that many days since; 14, the default, needs no search.
 */
export const Route = createFileRoute('/reports/changes')({
    validateSearch: (search: Record<string, unknown>): ChangesSearch => {
        const days = insightDays(search['days'])
        return { at: dayOf(search['at']), days: days === DEFAULT_COMPARE_DAYS ? undefined : days }
    },
    component: ChangesPage,
})

function ChangesPage() {
    const search = Route.useSearch()
    const navigate = Route.useNavigate()
    const days = search.days ?? DEFAULT_COMPARE_DAYS
    const compared = useQuery(reportComparisonQuery(search.at, days))
    const logged = useQuery(reportChangesQuery)
    const { data } = compared
    return (
        <>
            <PageHeader
                title="Changes"
                help={HELP}
                controls={
                    <span className="flex flex-wrap items-center gap-3">
                        <DayPicker
                            shown={search.at ?? data?.at}
                            last={logged.data?.window.last}
                            onDay={(at) => {
                                void navigate({ search: (prev) => ({ ...prev, at }) })
                            }}
                        />
                        <WindowToggle
                            windows={INSIGHT_WINDOWS}
                            shown={{ days }}
                            testId="changes"
                            onPick={(picked) => {
                                // The day stays: with none picked, another window would open on another change.
                                void navigate({
                                    search: { at: search.at ?? data?.at, days: insightDays(picked.days) },
                                })
                            }}
                        />
                    </span>
                }
            >
                {data === undefined ? (compared.isPending ? 'comparing the days' : null) : comparisonLine(data)}
            </PageHeader>
            <Panel data-testid="changes-compared">
                <PanelHeader label="Before and after">
                    <span className="readout text-xs text-muted-foreground">
                        {data === undefined ? '' : `around ${dayText(data.at)}`}
                    </span>
                </PanelHeader>
                {data === undefined ? (
                    <PanelLoading query={compared} rows={8} className="min-h-80" />
                ) : (
                    <Compared report={data} />
                )}
            </Panel>
            {!(data === undefined && compared.error !== null) && (
                <Panel data-testid="changes-within">
                    <PanelHeader label="What changed in these days" />
                    {data === undefined ? (
                        <PanelSkeleton rows={3} className="min-h-24" />
                    ) : (
                        <Within report={data} days={days} />
                    )}
                </Panel>
            )}
            <Panel data-testid="changes-log">
                <PanelHeader label="Changes on record">
                    <span className="readout text-xs text-muted-foreground">
                        {logged.data === undefined ? '' : `since ${dayText(logged.data.window.first)}`}
                    </span>
                </PanelHeader>
                {logged.data === undefined ? (
                    <PanelLoading query={logged} rows={6} className="min-h-40" />
                ) : (
                    <Logged report={logged.data} days={days} />
                )}
            </Panel>
        </>
    )
}

/**
 * The day compared around, `shown`, in a date field, up to `last`. It holds what is typed until that is a whole day,
 * and only then calls `onDay`; emptied, it calls it with none, for the day the server picks.
 */
function DayPicker({
    shown,
    last,
    onDay,
}: {
    shown: string | undefined
    last: string | undefined
    onDay: (day: string | undefined) => void
}) {
    const [typed, setTyped] = useState(shown ?? '')
    const [seen, setSeen] = useState(shown)
    // A day picked outside the field, in the log or by the server, shows in it.
    if (shown !== seen) {
        setSeen(shown)
        setTyped(shown ?? '')
    }
    return (
        <DateField
            aria-label="The day to compare around"
            value={typed}
            max={last}
            invalid={last !== undefined && typed > last}
            onDay={(day) => {
                setTyped(day)
                const whole = dayOf(day)
                if (whole !== undefined) {
                    onDay(whole)
                }
            }}
            onClear={() => {
                setTyped('')
                onDay(undefined)
            }}
            clearLabel="Compare around the newest change"
            className="w-40"
        />
    )
}

/** What moved, in sentences, or that nothing did; then every figure on both sides, and what the page cannot say. */
function Compared({ report }: { report: ComparisonReport }) {
    const moved = ofVerdict(report, 'moved')
    return (
        <div className="flex flex-col gap-3 p-3">
            {moved.length === 0 ? (
                <p className="text-sm text-muted-foreground">{quietComparison(report)}</p>
            ) : (
                <ul className="flex flex-col gap-1 text-sm text-foreground" data-testid="changes-moved">
                    {moved.map((figure) => (
                        <li key={figureKey(figure)}>
                            {insightSentence(figure, { days: report.days_after, before: report.before })}
                        </li>
                    ))}
                </ul>
            )}
            <ReportTable
                rows={report.figures}
                columns={figureColumns(report)}
                rowKey={figureKey}
                label="Every figure before and after"
                className="max-h-[32rem]"
                testId="changes-figures"
                rowTestId="changes-figure"
            />
            <div className="flex max-w-prose flex-col gap-1 text-xs text-muted-foreground">
                <p>
                    This is a comparison, not proof of cause: it says what is different after {dayText(report.at)},
                    never why. That day is wholly after, the hours before the change included, and a ticket that landed
                    after it may have been worked before it.
                </p>
                <p>
                    A figure moved when the difference passes a test that holds all of these together to 1 chance in 20
                    of a false alarm, and is at least 3 points of a share, a fifth of a median, or twice as many of a
                    failure the harness explained, one seen on one side alone included.
                </p>
            </div>
        </div>
    )
}

function figureColumns(report: ComparisonReport): ReportColumn<Insight>[] {
    const after = report.days_after < report.days ? `${counted(report.days_after, 'day')} after` : 'after'
    const sides = [
        { key: 'before' as const, label: 'before', span: report.before },
        { key: 'after' as const, label: after, span: report.after },
    ]
    return [
        {
            key: 'name',
            kind: 'name',
            label: 'figure',
            cell: (figure) => <FigureName insight={figure} />,
        },
        ...sides.map(({ key, label, span }): ReportColumn<Insight> => ({
            key,
            kind: 'figure',
            label,
            hint: `What it was read from, ${span.first} to ${span.last}. Click a count for the runs behind it`,
            muted: key === 'before',
            cell: (figure) => <Samples insight={figure} side={key} span={span} valued page="Changes" />,
        })),
        {
            key: 'difference',
            kind: 'figure',
            label: 'difference',
            hint: 'After against before: a share in points, a median in its unit and as a percent of what it was',
            cell: (figure) => differenceText(figure) ?? '–',
            // As on What changed: only a move the server is sure of, and for the worse, has a color.
            tone: (figure) =>
                figure.verdict === 'moved'
                    ? toneOf(figure) === 'worse' && 'text-status-failed'
                    : 'text-muted-foreground',
        },
        {
            key: 'verdict',
            kind: 'word',
            label: 'moved',
            hint: 'Whether the difference is more than chance would make it, and enough to matter',
            cell: (figure) => VERDICTS[figure.verdict],
            tone: (figure) => figure.verdict !== 'moved' && 'text-muted-foreground',
        },
    ]
}

/** Each change on record in either window: any of them may be behind what moved. */
function Within({ report, days }: { report: ComparisonReport; days: InsightDays }) {
    if (report.changes.length === 0) {
        return (
            <div className="flex flex-col gap-2 p-3">
                <Empty size="panel">
                    no change on record from {dayText(report.before.first)} to {dayText(report.after.last)}
                </Empty>
                <Unrecorded />
            </div>
        )
    }
    return (
        <div className="flex flex-col gap-2 p-3">
            <ReportTable
                rows={report.changes}
                columns={[
                    ...changeColumns(days),
                    {
                        key: 'side',
                        kind: 'word',
                        label: 'side',
                        hint: 'Whether it came before the day compared around, on it, or after',
                        cell: (change) => sideOf(change, report),
                    },
                ]}
                rowKey={changeKey}
                label="What changed in these days"
                className="max-h-96"
                testId="changes-within-table"
                rowTestId="changes-within-change"
            />
            <Left total={report.total} shown={report.changes.length} />
            <Unrecorded />
        </div>
    )
}

/** The log: each change of the last year, its day a link to the days on each side of it. */
function Logged({ report, days }: { report: ChangesReport; days: InsightDays }) {
    if (report.changes.length === 0) {
        return (
            <Empty size="panel">
                no change on record since {dayText(report.window.first)}: pick a day to compare around it all the same
            </Empty>
        )
    }
    return (
        <div className="flex flex-col gap-2 p-3">
            <ReportTable
                rows={report.changes}
                columns={changeColumns(days)}
                rowKey={changeKey}
                label="Changes on record"
                className="max-h-[28rem]"
                testId="changes-log-table"
                rowTestId="changes-log-change"
            />
            <Left total={report.total} shown={report.changes.length} />
        </div>
    )
}

/** What may have changed with no line here, so an empty list is not read as nothing having changed. */
function Unrecorded() {
    return (
        <p className="max-w-prose text-xs text-muted-foreground">
            Not on record here: a worker&apos;s own prompt, a ticket&apos;s own model, model rules, trials,
            canopy&apos;s version, and any text, command, or path of the config.
        </p>
    )
}

// How many changes the server left out of a list, if any.
function Left({ total, shown }: { total: number; shown: number }) {
    return total > shown ? (
        <p className="text-xs text-muted-foreground">
            the newest {shown} of {total}
        </p>
    ) : null
}

function changeColumns(days: InsightDays): ReportColumn<SetupChange>[] {
    return [
        {
            key: 'day',
            kind: 'name',
            label: 'day',
            hint: 'The day the first tick with it started. Click one to compare the days around it',
            cell: ({ day }) => (
                <Link
                    to="/reports/changes"
                    search={{ at: day, days: days === DEFAULT_COMPARE_DAYS ? undefined : days }}
                    className="readout text-accent underline-offset-4 hover:underline"
                >
                    {dayText(day)}
                </Link>
            ),
        },
        {
            key: 'kind',
            kind: 'word',
            label: 'of',
            hint:
                'Settings a tick ran under; models, those a role or a chore asks for; or definitions, the snapshot ' +
                'of prompts and agents the overseer loaded. Each is against the last tick before that recorded one',
            cell: ({ kind }) => kind,
        },
        {
            key: 'what',
            kind: 'free',
            label: 'what changed',
            cell: (change) => (
                <Tipped fact={settingsTip(change)}>
                    <span className="wrap-break-word whitespace-normal">{changeText(change)}</span>
                </Tipped>
            ),
        },
        {
            key: 'by',
            kind: 'word',
            label: 'first in',
            hint: 'The first tick that ran under it',
            cell: ({ tick_id: tick }) => <TickLink id={tick} />,
        },
    ]
}
