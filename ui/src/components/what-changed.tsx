import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { ArrowDown, ArrowUp, CircleAlert } from 'lucide-react'
import { useState } from 'react'

import { reportInsightsQuery } from '@/api/queries'
import type { Insight, InsightRuns, InsightSpan, InsightsReport } from '@/api/types'
import { Disclosure } from '@/components/disclosure'
import { Evidence } from '@/components/evidence'
import { Panel, PanelHeader, PanelLoading } from '@/components/panel'
import { ReportTable } from '@/components/report-table'
import type { ReportColumn } from '@/components/report-table'
import { Clipped, Hinted } from '@/components/tip'
import { Collapsible, CollapsibleContent } from '@/components/ui/collapsible'
import { WindowToggle } from '@/components/window-toggle'
import { counted } from '@/lib/descriptions'
import {
    detailPage,
    evidenceOfSome,
    figureHint,
    figureName,
    INSIGHT_WINDOWS,
    insightDays,
    insightEvidence,
    INSIGHTS_SHOWN,
    insightSentence,
    insightsLine,
    ofVerdict,
    quietText,
    sampleNoun,
    samplesLabel,
    spanDays,
    toneOf,
    valueText,
} from '@/lib/insights'
import type { Tone } from '@/lib/insights'
import { cn } from '@/lib/utils'

// A move for the worse is in the failed state's color, as a headline figure's is; no other is colored.
const TONE_TEXT: Record<Tone, string> = {
    worse: 'text-status-failed',
    better: 'text-foreground',
    changed: 'text-muted-foreground',
}

/**
 * What changed (ui/DESIGN.md, "What changed"): the figures of the last `days` that moved against the days before them,
 * each a sentence with the runs behind both sides, or that none did, or that there is too little to say. With no
 * `days` picked, the server's: the shortest window with enough samples. Every figure it read is folded under it.
 */
export function WhatChanged({ days, onPick }: { days: number | undefined; onPick: (days: number) => void }) {
    const query = useQuery(reportInsightsQuery(insightDays(days)))
    const { data } = query
    return (
        <Panel data-testid="reports-changed">
            <PanelHeader label="What changed">
                <span className="flex items-center gap-3">
                    <span className="readout text-xs text-muted-foreground" data-testid="reports-changed-line">
                        {data === undefined ? '' : insightsLine(data)}
                    </span>
                    <WindowToggle
                        windows={INSIGHT_WINDOWS}
                        shown={{ days: days ?? data?.days ?? 7 }}
                        testId="reports-changed"
                        onPick={(picked) => {
                            if (picked.days !== undefined) {
                                onPick(picked.days)
                            }
                        }}
                    />
                </span>
            </PanelHeader>
            {data === undefined ? (
                <PanelLoading query={query} rows={5} className="min-h-40" />
            ) : (
                <Changes key={data.days} report={data} />
            )}
        </Panel>
    )
}

function Changes({ report }: { report: InsightsReport }) {
    const [all, setAll] = useState(false)
    const [checked, setChecked] = useState(false)
    const moved = ofVerdict(report, 'moved')
    const rest = moved.length - INSIGHTS_SHOWN
    return (
        <div className="flex flex-col gap-2 pb-3">
            {moved.length === 0 ? (
                <p className="px-3 pt-3 text-sm text-muted-foreground">{quietText(report)}</p>
            ) : (
                <ReportTable
                    rows={all ? moved : moved.slice(0, INSIGHTS_SHOWN)}
                    columns={movedColumns(report)}
                    rowKey={figureKey}
                    label="What changed"
                    className="px-3"
                    testId="reports-changed-table"
                    rowTestId="reports-changed-finding"
                />
            )}
            {rest > 0 && (
                <button
                    type="button"
                    aria-expanded={all}
                    onClick={() => {
                        setAll(!all)
                    }}
                    className={cn(
                        'self-start rounded-sm px-3 font-mono text-xs text-accent underline-offset-4 outline-none',
                        'hover:underline focus-visible:ring-3 focus-visible:ring-ring/50',
                    )}
                >
                    {all ? 'show fewer' : `show all ${moved.length}`}
                </button>
            )}
            <Collapsible open={checked} onOpenChange={setChecked} className="flex flex-col gap-2 px-3">
                <Disclosure
                    open={checked}
                    what={`${counted(report.figures.length, 'figure')} checked`}
                    className="-ml-2 self-start"
                    data-testid="reports-changed-checked"
                />
                <CollapsibleContent className="flex flex-col gap-3">
                    <ReportTable
                        rows={report.figures}
                        columns={checkedColumns(report)}
                        rowKey={figureKey}
                        label="Every figure checked"
                        className="max-h-[28rem]"
                        testId="reports-changed-figures"
                        rowTestId="reports-changed-figure"
                    />
                    <p className="max-w-prose text-xs text-muted-foreground">
                        A figure moved when the difference passes a test that holds all of these together to 1 chance in
                        20 of a false alarm, and is at least 3 points of a share, a fifth of a median, or twice as many
                        of a failure seen before. A new failure is counted, not tested, so it is outside that 1 in 20:
                        it came on at least 3 tickets, and never in at least as many runs before. It says what is
                        different, not why.
                    </p>
                </CollapsibleContent>
            </Collapsible>
        </div>
    )
}

/** What tells one figure from the rest: what it is of, and for a failure, what it said. */
export function figureKey({ metric, kind, reason, status, note }: Insight): string {
    return [metric, kind, reason, status, note].join('|')
}

/** What a figure is of, with how it counts on its tip; of a failure, what the harness said of it below. */
export function FigureName({ insight }: { insight: Insight }) {
    return (
        <>
            <Hinted hint={figureHint(insight)}>{figureName(insight)}</Hinted>
            {insight.note !== null && (
                <Clipped
                    text={`${insight.status}: ${insight.note}`}
                    mono
                    className="block max-w-80 font-mono text-xs text-muted-foreground"
                />
            )}
        </>
    )
}

function movedColumns(report: InsightsReport): ReportColumn<Insight>[] {
    return [
        {
            key: 'which',
            kind: 'word',
            label: 'move',
            hint: 'Whether it moved the better way or the worse one; changed where that is yours to say, as cost is',
            cell: (insight) => <Move insight={insight} />,
        },
        {
            key: 'what',
            kind: 'free',
            label: 'what',
            cell: (insight) => (
                <span className="flex min-w-0 flex-col whitespace-normal">
                    <span className="text-foreground">{insightSentence(insight, report)}</span>
                    {insight.note !== null && (
                        <span className="font-mono text-xs wrap-break-word text-muted-foreground">
                            {insight.status}: {insight.note}
                        </span>
                    )}
                </span>
            ),
        },
        ...sideColumns(report, false),
        {
            key: 'detail',
            kind: 'word',
            label: 'more on',
            cell: (insight) => <Detail insight={insight} days={report.days} />,
        },
    ]
}

function checkedColumns(report: InsightsReport): ReportColumn<Insight>[] {
    return [
        {
            key: 'name',
            kind: 'name',
            label: 'figure',
            cell: (insight) => <FigureName insight={insight} />,
        },
        ...sideColumns(report, true),
        {
            key: 'verdict',
            kind: 'word',
            label: 'moved',
            hint: 'Whether the difference is more than chance would make it, and enough to matter',
            cell: (insight) => VERDICTS[insight.verdict],
            tone: (insight) => insight.verdict !== 'moved' && 'text-muted-foreground',
        },
    ]
}

const VERDICTS: Record<Insight['verdict'], string> = {
    moved: 'yes',
    steady: 'no',
    thin: 'too few to say',
}

// The two sides' columns, the days before first, as they came; `valued` with each one's figure before its count.
function sideColumns(report: InsightsReport, valued: boolean): ReportColumn<Insight>[] {
    const sides: ['before' | 'after', string, InsightSpan][] = [
        ['before', `${spanDays(report.before)} days before`, report.before],
        ['after', `last ${counted(report.days, 'day')}`, report.after],
    ]
    return sides.map(([key, label, span]) => ({
        key,
        kind: 'figure',
        label,
        hint: `What it was read from, ${span.first} to ${span.last}. Click a count for the runs behind it`,
        muted: key === 'before',
        cell: (insight) => <Samples insight={insight} side={key} span={span} valued={valued} />,
    }))
}

/** Which way a figure moved: an arrow, and in a word whether that is better, worse, or neither. */
function Move({ insight }: { insight: Insight }) {
    const tone = toneOf(insight)
    return (
        <span className={cn('flex items-center gap-1.5', TONE_TEXT[tone])}>
            <MoveIcon insight={insight} />
            {insight.metric === 'new_failure' ? 'new' : tone}
        </span>
    )
}

function MoveIcon({ insight: { metric, before, after } }: { insight: Insight }) {
    const drawn = { 'aria-hidden': true, className: 'size-3.5 shrink-0' }
    if (metric === 'new_failure') {
        return <CircleAlert {...drawn} />
    }
    return (after.value ?? 0) > (before.value ?? 0) ? <ArrowUp {...drawn} /> : <ArrowDown {...drawn} />
}

/**
 * One side's samples, each count a link to the runs behind it: `21 of 60 runs`, or `19 tickets` for a median's, after
 * the figure itself when `valued`. `page` is the report the link says it came from.
 */
export function Samples({
    insight,
    side: key,
    span,
    valued,
    page = 'Reports',
}: {
    insight: Insight
    side: 'before' | 'after'
    span: InsightSpan
    valued: boolean
    page?: string
}) {
    const noun = sampleNoun(insight)
    const side = key === 'before' ? insight.before : insight.after
    const value = valueText(insight, key)
    return (
        <span className="inline-flex items-baseline justify-end gap-2">
            {valued && value !== undefined && <span className="text-foreground">{value}</span>}
            <span>
                {side.hits !== null && (
                    <>
                        <Behind runs={side.counted} span={span} label={`${figureName(insight)}, on ${page}`}>
                            {side.hits}
                        </Behind>
                        {' of '}
                    </>
                )}
                <Behind runs={side.of} span={span} label={samplesLabel(insight, page)}>
                    {side.n}
                </Behind>
                {` ${side.n === 1 ? noun : `${noun}s`}`}
            </span>
        </span>
    )
}

/** A count, a link to the runs behind it; of more than a link holds, plain, with a link to the latest beside it. */
function Behind({
    runs,
    span,
    label,
    children,
}: {
    runs: InsightRuns | null
    span: InsightSpan
    label: string
    children: number
}) {
    const some = evidenceOfSome(runs)
    return (
        <>
            <Evidence of={insightEvidence(runs, span)} label={label}>
                {children}
            </Evidence>
            {some !== undefined && (
                <>
                    {' ('}
                    <Evidence of={some} label={`${label}, the latest`}>
                        latest {some.ids?.length}
                    </Evidence>
                    )
                </>
            )}
        </>
    )
}

/** The report with the detail behind a figure, over the window nearest this one that it offers. */
function Detail({ insight, days }: { insight: Insight; days: number }) {
    const page = detailPage(insight)
    return page === undefined ? null : (
        <Link
            to={page.to}
            search={{ days: days === 7 ? undefined : 30 }}
            className="text-accent underline-offset-4 hover:underline"
        >
            {page.label}
        </Link>
    )
}
