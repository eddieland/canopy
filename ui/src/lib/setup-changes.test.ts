import { describe, expect, it } from 'vitest'

import type { ComparisonReport, Insight, InsightSide, SetupChange } from '@/api/types'

import {
    changeText,
    comparisonLine,
    differenceText,
    quietComparison,
    settingsTip,
    settingText,
    sideOf,
} from './setup-changes'

function side(value: number | null): InsightSide {
    return { n: 20, value, hits: null, counted: null, of: null }
}

function change(over: Partial<SetupChange>): SetupChange {
    return {
        kind: 'settings',
        at: '2026-10-08T11:00:00Z',
        day: '2026-10-08',
        tick_id: 2,
        settings: [],
        before: null,
        after: null,
        ...over,
    }
}

function report(over: Partial<ComparisonReport>, verdicts: Insight['verdict'][]): ComparisonReport {
    return {
        at: '2026-08-28',
        picked: true,
        days: 30,
        days_after: 30,
        before: { first: '2026-07-29', last: '2026-08-27' },
        after: { first: '2026-08-28', last: '2026-09-26' },
        figures: verdicts.map((verdict) => ({
            metric: 'failed',
            verdict,
            kind: null,
            reason: null,
            status: null,
            note: null,
            good: null,
            score: 0,
            before: side(0.1),
            after: side(0.2),
        })),
        total: 0,
        changes: [],
        ...over,
    }
}

describe('comparisonLine', () => {
    it('says how many figures moved, over which days, and how many are too thin', () => {
        expect(comparisonLine(report({}, ['moved', 'steady', 'thin', 'thin']))).toBe(
            '1 of 4 figures moved in the 30 days from Aug 28, 2026, against the 30 before · 2 have too few samples',
        )
    })

    it('says how many days there are so far where they have not all come', () => {
        expect(comparisonLine(report({ days_after: 1 }, ['steady', 'thin']))).toBe(
            'none of 2 figures moved in the 1 day so far from Aug 28, 2026, against the 30 before · ' +
                '1 has too few samples',
        )
    })
})

describe('differenceText', () => {
    it('says a share in points and a median in its unit and as a percent', () => {
        expect(differenceText({ metric: 'failed', before: side(0.35), after: side(0.06) })).toBe('−29 pts')
        expect(differenceText({ metric: 'cost_to_land', before: side(3), after: side(1.2) })).toBe('−$1.80, −60%')
        expect(differenceText({ metric: 'answer_wait', before: side(2), after: side(5) })).toBe('+3.0h, +150%')
        // In the unit both sides are told in, 4.0d and 3.0d, not the difference's own.
        expect(differenceText({ metric: 'time_to_land', before: side(96), after: side(72) })).toBe('−1.0d, −25%')
    })

    it('says no percent of nothing, and that the same is the same', () => {
        expect(differenceText({ metric: 'answer_wait', before: side(0), after: side(5) })).toBe('+5.0h')
        expect(differenceText({ metric: 'cost_to_land', before: side(3), after: side(3) })).toBe('same')
    })

    it('says nothing where a side has too few samples to read a figure from', () => {
        expect(differenceText({ metric: 'failed', before: side(null), after: side(0.5) })).toBeUndefined()
        expect(differenceText({ metric: 'failed', before: side(0.5), after: side(null) })).toBeUndefined()
    })
})

describe('changeText', () => {
    it('names each setting with what it was and is, and counts those past three', () => {
        const settings = ['a', 'b', 'c', 'd', 'e'].map((key) => ({ key, before: '1', after: '2' }))
        expect(changeText(change({ settings: settings.slice(0, 1) }))).toBe('a went from 1 to 2')
        expect(changeText(change({ settings }))).toBe(
            'a went from 1 to 2; b went from 1 to 2; c went from 1 to 2; and 2 more settings',
        )
        expect(settingsTip({ settings })?.split('\n')).toHaveLength(5)
        expect(settingsTip({ settings: settings.slice(0, 3) })).toBeUndefined()
    })

    it('says a setting one side did not record is new, or gone', () => {
        expect(settingText({ key: 'a', before: null, after: '2' })).toBe('a is new, 2')
        expect(settingText({ key: 'a', before: 'off', after: null })).toBe('a is gone, was off')
    })

    it('says what the overseer loaded or asked for, and what it had', () => {
        expect(changeText(change({ kind: 'definitions', before: '5b0f6d1e77aa2c90', after: 'a81d2c4e9f306b17' }))).toBe(
            'The overseer loaded another definitions snapshot, a81d2c4e, after 5b0f6d1e',
        )
        expect(changeText(change({ kind: 'models', before: 'a/b', after: 'a/c' }))).toBe(
            'The overseer asked for a/c, after a/b',
        )
    })
})

describe('quietComparison', () => {
    it('says how many figures there was enough to compare', () => {
        expect(quietComparison(report({}, ['steady', 'thin', 'thin']))).toBe(
            '1 of 3 figures could be compared, and it did not move by more than chance would move it.',
        )
        expect(quietComparison(report({}, ['steady', 'steady']))).toBe(
            '2 of 2 figures could be compared, and none moved by more than chance would move it.',
        )
        expect(quietComparison(report({}, ['thin']))).toBe(
            'Too few to say: none of 1 figure has enough samples on both sides.',
        )
    })
})

it('says which side of the day a change falls on', () => {
    expect(['2026-08-27', '2026-08-28', '2026-08-29'].map((day) => sideOf({ day }, { at: '2026-08-28' }))).toEqual([
        'before',
        'that day',
        'after',
    ])
})
