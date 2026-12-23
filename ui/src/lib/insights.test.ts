import { describe, expect, it } from 'vitest'

import type { Insight, InsightSide, InsightsReport } from '@/api/types'

import {
    detailPage,
    evidenceOfSome,
    figureName,
    insightDays,
    insightEvidence,
    insightSentence,
    insightsLine,
    quietText,
    samplesLabel,
    toneOf,
    valueText,
} from './insights'

const NONE: InsightSide = { n: 0, value: null, hits: null, counted: null, of: null }

function insight(over: Partial<Insight> & Pick<Insight, 'metric'>, before: Partial<InsightSide> = {}, after = before) {
    return {
        verdict: 'moved',
        kind: null,
        reason: null,
        status: null,
        note: null,
        good: null,
        score: 1,
        before: { ...NONE, ...before },
        after: { ...NONE, ...after },
        ...over,
    } satisfies Insight
}

function report(figures: Insight[], days = 7): InsightsReport {
    return {
        days,
        picked: true,
        before: { first: '2026-10-01', last: '2026-10-28' },
        after: { first: '2026-10-29', last: '2026-11-04' },
        figures,
    }
}

function said(one: Insight): string {
    return insightSentence(one, report([]))
}

function spans(before: number | null, after: number | null): (string | undefined)[] {
    const wait = insight({ metric: 'answer_wait' }, { value: before }, { value: after })
    return [valueText(wait, 'before'), valueText(wait, 'after')]
}

function page(one: Insight): string | undefined {
    return detailPage(one)?.label
}

describe('the days', () => {
    it('are one of the windows offered, or the ones the server picks', () => {
        expect([7, '14', 30, 8, 'week', undefined].map((days) => insightDays(days))).toEqual([
            7,
            14,
            30,
            undefined,
            undefined,
            undefined,
        ])
    })
})

describe('a sentence', () => {
    it('says what moved, which way, to what, and from what', () => {
        expect(said(insight({ metric: 'resumed_for', reason: 'ci' }, { value: 0.125 }, { value: 0.29 }))).toBe(
            'Tickets resumed for CI rose to 29% in 7 days, from 13% in the 28 before',
        )
        expect(said(insight({ metric: 'resumed' }, { value: 0.5 }, { value: 0.4 }))).toBe(
            'Resumes, as a share of runs, fell to 40% in 7 days, from 50% in the 28 before',
        )
        expect(said(insight({ metric: 'failed' }, { value: 0.2 }, { value: 0 }))).toBe(
            'Worker runs that failed fell to 0% in 7 days, from 20% in the 28 before',
        )
        expect(said(insight({ metric: 'cost_to_land' }, { value: 3.02 }, { value: 1.24 }))).toBe(
            'The median cost of a landed ticket fell to $1.24 in 7 days, from $3.02 in the 28 before',
        )
        expect(said(insight({ metric: 'time_to_land' }, { value: 35 }, { value: 96 }))).toBe(
            'The median time from first run to merge rose to 4.0d in 7 days, from 1.5d in the 28 before',
        )
        expect(said(insight({ metric: 'answer_wait' }, { value: 8 }, { value: 0.375 }))).toBe(
            'The median wait for your answer to a worker fell to 0.4h in 7 days, from 8.0h in the 28 before',
        )
        expect(said(insight({ metric: 'one_run' }, { value: 0.3 }, { value: 0.6 }))).toBe(
            'Tickets landed in one run rose to 60% in 7 days, from 30% in the 28 before',
        )
        expect(said(insight({ metric: 'new_failure' }, { n: 60, hits: 0 }, { n: 12, hits: 3 }))).toBe(
            'A new failure, 3 times in 7 days and never in the 28 before',
        )
        expect(said(insight({ metric: 'known_failure' }, { n: 4000, hits: 60 }, { n: 150, hits: 14 }))).toBe(
            'A failure seen before ended 14 of 150 runs in 7 days, from 60 of 4,000 in the 28 before',
        )
        expect(said(insight({ metric: 'known_failure' }, { n: 60, hits: 30 }, { n: 12, hits: 0 }))).toBe(
            'A failure seen before ended 0 of 12 runs in 7 days, from 30 of 60 in the 28 before',
        )
    })

    it('names a figure by its kind or its reason', () => {
        expect(figureName(insight({ metric: 'failed', kind: 'feedback-plan' }))).toBe('feedback-plan runs that failed')
        expect(figureName(insight({ metric: 'resumed' }))).toBe('runs that were resumes')
        expect(figureName(insight({ metric: 'resumed_for', reason: 'no_pr' }))).toBe(
            'tickets resumed to open a missing PR',
        )
        expect(samplesLabel(insight({ metric: 'one_run' }))).toBe(
            'the runs behind tickets landed in one run, on Reports',
        )
    })

    it('is better, worse, or neither, as the server says', () => {
        expect([true, false, null].map((good) => toneOf({ good }))).toEqual(['better', 'worse', 'changed'])
    })

    it('has no figure where a side has too few samples', () => {
        expect(valueText(insight({ metric: 'failed' }), 'after')).toBeUndefined()
    })

    it('tells both sides of a span in one unit, a smaller one where the shorter would read as nothing', () => {
        expect(spans(35, 96)).toEqual(['1.5d', '4.0d'])
        expect(spans(8, 0.02)).toEqual(['480m', '1m'])
        expect(spans(72, 0.5)).toEqual(['72.0h', '0.5h'])
        expect(spans(0.5, 0.25)).toEqual(['30m', '15m'])
        expect(spans(8, 0)).toEqual(['8.0h', '0.0h'])
        expect(spans(null, 36)).toEqual([undefined, '36.0h'])
    })
})

describe('the line and the quiet', () => {
    const moved = insight({ metric: 'failed' })
    const steady = insight({ metric: 'resumed', verdict: 'steady' })
    const thin = insight({ metric: 'one_run', verdict: 'thin' })

    it('counts what moved, of what was read, and what has too few samples', () => {
        expect(insightsLine(report([moved, steady, thin]))).toBe(
            '1 of 3 figures moved over 7 days against the 28 before · 1 has too few samples',
        )
        expect(insightsLine(report([steady]))).toBe('none of 1 figure moved over 7 days against the 28 before')
    })

    it('says nothing moved only where enough of it could be told', () => {
        expect(quietText(report([steady, thin]))).toBe('Nothing moved by more than chance would move it.')
        expect(quietText(report([steady, thin, thin]))).toBe(
            'Too few to say: 2 of 3 figures have too few samples to compare. A longer window may have enough.',
        )
        expect(quietText(report([thin], 30))).toBe('Too few to say: 1 of 1 figures have too few samples to compare.')
    })
})

describe('the runs behind a side', () => {
    const span = { first: '2026-10-29', last: '2026-11-04' }
    const by = { total: 2, ids: null, kinds: [], statuses: [] }

    it('are the filters it was counted by, over its own days', () => {
        expect(insightEvidence({ ...by, kinds: ['resume'], statuses: ['failed'] }, span)).toEqual({
            from: '2026-10-29',
            to: '2026-11-04',
            kind: ['resume'],
            status: ['failed'],
        })
    })

    it('are the runs themselves where the server names them, and never some of them as if they were all', () => {
        expect(insightEvidence({ ...by, ids: [4, 9] }, span)).toEqual({ ids: [4, 9] })
        expect(evidenceOfSome({ ...by, ids: [4, 9] })).toBeUndefined()
        const capped = { ...by, total: 700, ids: [4, 9] }
        expect(insightEvidence(capped, span)).toBeUndefined()
        expect(evidenceOfSome(capped)).toEqual({ ids: [4, 9] })
        expect(insightEvidence(null, span)).toBeUndefined()
        expect(insightEvidence({ ...by, total: 0 }, span)).toBeUndefined()
    })

    it('have a report with more on them, for those that have one', () => {
        expect(page(insight({ metric: 'failed' }))).toBe('Health')
        expect(page(insight({ metric: 'cost_to_land' }))).toBe('Spend')
        expect(page(insight({ metric: 'resumed_for', reason: 'ci' }))).toBe('CI')
        expect(page(insight({ metric: 'resumed_for', reason: 'review' }))).toBe('Reviews')
        expect(page(insight({ metric: 'answer_wait' }))).toBeUndefined()
    })
})
