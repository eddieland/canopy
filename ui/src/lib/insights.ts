// What changed, on the reports page: the last days' figures against the days before. The numbers, the tests they pass,
// and their order are the server's (`canopy.serve.insights`); this says them in words, and names the runs behind each.

import type {
    Insight,
    InsightDays,
    InsightRuns,
    InsightSide,
    InsightSpan,
    InsightsReport,
    RunReason,
} from '@/api/types'
import { costText } from '@/lib/cost-total'
import { counted } from '@/lib/descriptions'
import type { EvidenceSearch } from '@/lib/evidence'
import type { ReportWindow } from '@/lib/report-window'
import { hoursText } from '@/lib/reports'
import { THIN_BELOW } from '@/lib/samples'
import { shareText } from '@/lib/spend'

/** The windows the panel offers, those the server takes (`WINDOWS` in `canopy.serve.insights`). */
export const INSIGHT_WINDOWS: readonly (ReportWindow & { days: InsightDays })[] = [
    { days: 7 },
    { days: 14 },
    { days: 30 },
]

/** How many of the figures that moved the panel lists before it is asked for the rest. */
export const INSIGHTS_SHOWN = 6

/** The days the search names, if the panel offers them; undefined for the shortest window with enough to say. */
export function insightDays(value: unknown): InsightDays | undefined {
    return INSIGHT_WINDOWS.find(({ days }) => days === value || String(days) === value)?.days
}

/** Whether a figure moved the better way, the worse one, or one that is neither. */
export type Tone = 'better' | 'worse' | 'changed'

/** Which way `insight` moved, for its word and its color. */
export function toneOf(insight: Pick<Insight, 'good'>): Tone {
    return insight.good === null ? 'changed' : insight.good ? 'better' : 'worse'
}

/** What a resume ran for, as a sentence says it after `resumes`. */
const FOR_REASON: Record<RunReason, string> = {
    ci: 'for CI',
    review: 'for review',
    reply: 'for a reply',
    conflict: 'for a conflict',
    no_pr: 'to open a missing PR',
    retarget: 'to retarget a PR',
}

/** What a figure is of, as the table of every figure names it: `resumes for CI`, `resume runs that failed`. */
export function figureName({ metric, kind, reason }: Pick<Insight, 'metric' | 'kind' | 'reason'>): string {
    switch (metric) {
        case 'failed': {
            return `${kind ?? 'worker'} runs that failed`
        }
        case 'resumed': {
            return reason === null ? 'runs that were resumes' : `resumes ${FOR_REASON[reason]}`
        }
        case 'one_run': {
            return 'tickets landed in one run'
        }
        case 'cost_to_land': {
            return 'cost of a landed ticket'
        }
        case 'time_to_land': {
            return 'first run to merge'
        }
        case 'answer_wait': {
            return 'wait for your answer'
        }
        case 'new_failure': {
            return 'new failures'
        }
        default: {
            return metric satisfies never
        }
    }
}

/** What a figure counts and how, on its name's tip. */
export function figureHint({ metric, kind }: Pick<Insight, 'metric' | 'kind'>): string {
    switch (metric) {
        case 'failed': {
            const runs = `the ${kind ?? 'worker'} runs that started in the days and ended`
            return `The share of ${runs} which failed, as Health counts them`
        }
        case 'resumed': {
            return 'The share of the implement and resume runs that started in the days, by why each resume ran'
        }
        case 'one_run': {
            return 'The share of the tickets that landed in the days whose first implement needed no resume'
        }
        case 'cost_to_land': {
            return 'The median cost of the tickets landed in the days: their worker, plan, and review runs until then'
        }
        case 'time_to_land': {
            return (
                "The median time from a landed ticket's first worker run to its PRs' merge, or, where canopy kept no " +
                'merge time, to the tick that marked it done'
            )
        }
        case 'answer_wait': {
            return (
                "The median wait of the workers' questions you answered in the days, from the question to your next " +
                'reply on its ticket'
            )
        }
        case 'new_failure': {
            return (
                'Failures of worker and plan runs that the harness explained alike, at least 3 in the days and none ' +
                'in the days before'
            )
        }
        default: {
            return metric satisfies never
        }
    }
}

/** A side's figure in its unit: `35%`, `$1.24`, `4.0d`; undefined where it has too few samples, or counts alone. */
export function valueText(
    { metric }: Pick<Insight, 'metric'>,
    { value }: Pick<InsightSide, 'value'>,
): string | undefined {
    if (value === null) {
        return undefined
    }
    switch (metric) {
        case 'cost_to_land': {
            return costText(value)
        }
        case 'time_to_land':
        case 'answer_wait': {
            return hoursText(value)
        }
        case 'failed':
        case 'resumed':
        case 'one_run':
        case 'new_failure': {
            return shareText(value)
        }
        default: {
            return metric satisfies never
        }
    }
}

/**
 * What moved, in one sentence: which way, to what, and from what over the days before, the day counts named once.
 * `Resumes for CI rose to 35% of runs in 30 days, from 6% in the 120 before.`
 */
export function insightSentence(insight: Insight, report: Pick<InsightsReport, 'days' | 'before'>): string {
    const now = `in ${counted(report.days, 'day')}`
    const before = `in the ${spanDays(report.before)} before`
    if (insight.metric === 'new_failure') {
        return `A new failure, ${insight.after.hits ?? 0} times ${now} and never ${before}`
    }
    const to = valueText(insight, insight.after) ?? ''
    const from = valueText(insight, insight.before) ?? ''
    return `${moved(insight)} ${to} ${now}, from ${from} ${before}`
}

// What moved and which way, up to its new figure.
function moved(insight: Insight): string {
    const rose = (insight.after.value ?? 0) > (insight.before.value ?? 0)
    const to = rose ? 'rose to' : 'fell to'
    switch (insight.metric) {
        case 'cost_to_land': {
            return `The median cost of a landed ticket ${to}`
        }
        case 'time_to_land': {
            return `The median time from first run to merge ${to}`
        }
        case 'answer_wait': {
            return `The median wait for your answer to a worker ${to}`
        }
        case 'one_run': {
            return `Tickets landed in one run ${to}`
        }
        case 'resumed': {
            return `${capital(insight.reason === null ? 'resumes' : figureName(insight))}, as a share of runs, ${to}`
        }
        case 'failed':
        case 'new_failure': {
            return `${capital(figureName(insight))} ${to}`
        }
        default: {
            return insight.metric satisfies never
        }
    }
}

function capital(words: string): string {
    return words.charAt(0).toUpperCase() + words.slice(1)
}

/** The figures of one verdict, in the server's order. */
export function ofVerdict(report: Pick<InsightsReport, 'figures'>, verdict: Insight['verdict']): Insight[] {
    return report.figures.filter((figure) => figure.verdict === verdict)
}

/**
 * The panel's one line: how many figures moved, of how many read, over which days, and how many have too few samples to
 * say; where the days were not picked, why these.
 */
export function insightsLine(report: InsightsReport): string {
    const figures = report.figures.length
    const moves = ofVerdict(report, 'moved').length
    const thin = ofVerdict(report, 'thin').length
    const days = `${counted(report.days, 'day')} against the ${spanDays(report.before)} before`
    const few = thin === 0 ? '' : ` · ${thin} ${thin === 1 ? 'has' : 'have'} too few samples`
    return `${moves === 0 ? 'none' : moves} of ${counted(figures, 'figure')} moved over ${days}${few}`
}

/** What the panel says when nothing moved: that it is quiet, or that there is too little to say. */
export function quietText(report: InsightsReport): string {
    const figures = report.figures.length
    const thin = ofVerdict(report, 'thin').length
    if (thin * 2 > figures) {
        const longer = report.days < 30 ? ' A longer window may have enough.' : ''
        return `Too few to say: ${thin} of ${figures} figures have under ${THIN_BELOW} samples on one side.${longer}`
    }
    return 'Nothing moved by more than chance would move it.'
}

/** How many days a span holds, both ends included. */
export function spanDays(span: InsightSpan): number {
    return Math.round((Date.parse(span.last) - Date.parse(span.first)) / 86_400_000) + 1
}

/** What a figure's samples are, for a count of them: `ticket`, `question`, or `run`. */
export function sampleNoun({ metric }: Pick<Insight, 'metric'>): string {
    switch (metric) {
        case 'one_run':
        case 'cost_to_land':
        case 'time_to_land': {
            return 'ticket'
        }
        case 'answer_wait': {
            return 'question'
        }
        case 'failed':
        case 'resumed':
        case 'new_failure': {
            return 'run'
        }
        default: {
            return metric satisfies never
        }
    }
}

/** What a side's samples are, for the page of the runs behind them: `the runs behind cost of a landed ticket`. */
export function samplesLabel(insight: Pick<Insight, 'metric' | 'kind' | 'reason'>, page = 'Reports'): string {
    const runs = sampleNoun(insight) === 'run' ? 'the runs counted for' : 'the runs behind'
    return `${runs} ${figureName(insight)}, on ${page}`
}

/**
 * The run explorer's search for the runs behind a side's figure: the runs themselves where the server names them, else
 * its filters over the side's days. Undefined where there are none, or more than the server named: a link of some of
 * them would open other runs than the figure counted (`evidenceOfSome`).
 */
export function insightEvidence(behind: InsightRuns | null, span: InsightSpan): EvidenceSearch | undefined {
    if (behind === null || behind.total === 0) {
        return undefined
    }
    if (behind.ids !== null) {
        return behind.ids.length === behind.total ? { ids: behind.ids } : undefined
    }
    return {
        from: span.first,
        to: span.last,
        kind: behind.kinds.length === 0 ? undefined : behind.kinds,
        status: behind.statuses.length === 0 ? undefined : behind.statuses,
        reason: behind.reason ?? undefined,
    }
}

/** The latest runs behind a side's figure where there are more than a link holds; undefined where one holds all. */
export function evidenceOfSome(behind: InsightRuns | null): EvidenceSearch | undefined {
    return behind !== null && behind.ids !== null && behind.ids.length < behind.total ? { ids: behind.ids } : undefined
}

/** A report page that says more of a figure: its route and its name. */
export interface InsightPage {
    /** Its route. */
    to: '/reports/health' | '/reports/ci' | '/reports/reviews' | '/reports/spend'
    /** Its name. */
    label: string
}

/** The report with the detail behind a figure; undefined where this page, or none, has it. */
export function detailPage({ metric, reason }: Pick<Insight, 'metric' | 'reason'>): InsightPage | undefined {
    if (metric === 'failed' || metric === 'new_failure') {
        return { to: '/reports/health', label: 'Health' }
    }
    if (metric === 'cost_to_land') {
        return { to: '/reports/spend', label: 'Spend' }
    }
    if (reason === 'ci') {
        return { to: '/reports/ci', label: 'CI' }
    }
    return reason === 'review' ? { to: '/reports/reviews', label: 'Reviews' } : undefined
}
