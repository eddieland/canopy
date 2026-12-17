import { describe, expect, it } from 'vitest'

import type { SpendKind, SpendModel, SpendRouter } from '@/api/types'
import { DEFAULT_CLOCK } from '@/lib/clock'

import { mixBars, mixCellHint, mixDays, mixSeries, perSentRun, routerLine, sentGroups } from './router-page'

const CLOCK = DEFAULT_CLOCK

function day(name: string, ...sent: [model: string, runs: number, cost: number, kind?: 'workers' | 'reviews'][]) {
    return {
        day: name,
        start: `${name}T00:00:00Z`,
        sent: sent.map(([model, runs, cost, kind = 'workers']) => ({ kind, model, runs, cost_usd: cost })),
    }
}

// What a kind's runs that asked for `asked` spent on `model`, as the server lists it.
function served(kind: SpendKind, model: string, asked: string, runs: number, cost: number, failed: number): SpendModel {
    return {
        kind,
        model,
        asked,
        runs,
        replies: runs,
        cost_usd: cost,
        ended: runs,
        failed,
        unread: false,
        workspace_runs: null,
        workspace_cost_usd: null,
    }
}

// A router at two variants: at high, two runs, one sent on to two models and failed; at none, one run, and a review.
const FOUND: SpendRouter = {
    router: 'acme/auto',
    since: '2026-10-06T00:00:00Z',
    days: 3,
    hours: null,
    asked: [
        { kind: 'workers', asked: 'acme/auto@high', runs: 2, replies: 9, cost_usd: 6, ended: 2, failed: 1 },
        { kind: 'workers', asked: 'acme/auto', runs: 1, replies: 2, cost_usd: 1, ended: 1, failed: 0 },
        { kind: 'reviews', asked: 'acme/auto', runs: 1, replies: 1, cost_usd: 0.5, ended: 0, failed: 0 },
    ],
    models: [
        served('workers', 'acme/big', 'acme/auto@high', 2, 4.5, 1),
        served('workers', 'acme/small', 'acme/auto@high', 1, 1.5, 1),
        served('workers', 'acme/small', 'acme/auto', 1, 1, 0),
        served('reviews', 'acme/small', 'acme/auto', 1, 0.5, 0),
    ],
    per_day: [
        day('2026-10-06', ['acme/big', 2, 4.5], ['acme/small', 1, 1.5]),
        day('2026-10-07'),
        day('2026-10-08', ['acme/small', 1, 1], ['acme/small', 1, 0.5, 'reviews']),
    ],
}

describe('sentGroups', () => {
    it('heads the variants with all the runs, each run once, over the models summed across them', () => {
        const [all, high, none] = sentGroups(FOUND, undefined)
        expect(all?.head).toMatchObject({
            of: 'router',
            name: 'acme/auto',
            runs: 4,
            cost_usd: 7.5,
            ended: 3,
            failed: 1,
        })
        expect(all?.models.map((m) => [m.name, m.runs, m.cost_usd, m.share])).toEqual([
            ['acme/big', 2, 4.5, 0.6],
            ['acme/small', 3, 3, 0.4],
        ])
        expect(high?.head).toMatchObject({ of: 'variant', name: 'acme/auto@high', runs: 2, failed: 1 })
        // A run sent on to two models is a run under each: three under the variant's two runs.
        expect(high?.models.map((m) => [m.name, m.runs, m.failed, m.share])).toEqual([
            ['acme/big', 2, 1, 0.75],
            ['acme/small', 1, 1, 0.25],
        ])
        expect(none?.head).toMatchObject({ name: 'acme/auto', runs: 2, cost_usd: 1.5 })
        expect(perSentRun(high?.models[0] ?? { runs: 0, cost_usd: 0 })).toBe(2.25)
        expect(perSentRun({ runs: 0, cost_usd: 0 })).toBeNull()
    })

    it("keeps one kind's runs, and one variant alone is the only group", () => {
        const groups = sentGroups(FOUND, 'reviews')
        expect(groups.map((g) => [g.head.of, g.head.name, g.head.runs])).toEqual([['variant', 'acme/auto', 1]])
        expect(sentGroups(FOUND, 'chores')).toEqual([])
    })
})

describe('routerLine', () => {
    it("says what the router's runs spent and what they were sent on to, or that none asked for it", () => {
        expect(routerLine(sentGroups(FOUND, undefined), FOUND)).toBe('$7.50 over 3 days · 4 runs sent on to 2 models')
        expect(routerLine([], { hours: 24 })).toBe('no run asked for it over 24 hours')
    })
})

describe('the mix', () => {
    it('ranks the models by what the window spent on each, and stacks each day in that order', () => {
        const series = mixSeries(FOUND, undefined)
        expect(series.map((s) => [s.key, s.label, s.fill])).toEqual([
            ['model-0', 'big', 'bg-check-1'],
            ['model-1', 'small', 'bg-check-2'],
        ])
        const days = mixDays(FOUND, undefined, series)
        expect(days.map((d) => [d.day, d.total])).toEqual([
            ['2026-10-06', 6],
            ['2026-10-07', 0],
            ['2026-10-08', 1.5],
        ])
        const bars = mixBars(days, series, CLOCK)
        expect(bars[0]).toMatchObject({ label: 'Oct 6', totalText: '$6.00' })
        expect(bars[0]?.hint).toBe('Oct 6: $6.00, big $4.50 (75%), small $1.50 (25%)')
        expect(bars[1]?.hint).toBe('Oct 7: none of its runs')
        expect(bars[2]?.segments.map((s) => s.value)).toEqual([0, 1.5])
        expect(days.map((d) => mixCellHint(d, 0))).toEqual(['2 runs, 75% of its spend', undefined, undefined])
        // One kind's runs alone: the review's.
        expect(mixDays(FOUND, 'reviews', mixSeries(FOUND, 'reviews')).map((d) => d.total)).toEqual([0, 0, 0.5])
    })

    it('gives the dearest four a fill each and folds two or more past them into one neutral series', () => {
        const models = ['a', 'b', 'c', 'd', 'e', 'f'].map((m, i): [string, number, number] => [`acme/${m}`, 1, 6 - i])
        const six = { per_day: [day('2026-10-08', ...models)] }
        const series = mixSeries(six, undefined)
        expect(series.map((s) => [s.label, s.fill])).toEqual([
            ['a', 'bg-check-1'],
            ['b', 'bg-check-2'],
            ['c', 'bg-check-3'],
            ['d', 'bg-check-4'],
            ['2 others', 'bg-check-other'],
        ])
        expect(mixDays(six, undefined, series)[0]?.sent.at(-1)).toEqual({ cost_usd: 3, runs: 2 })
        // A fifth alone keeps its name.
        const five = { per_day: [day('2026-10-08', ...models.slice(0, 5))] }
        expect(mixSeries(five, undefined).map((s) => s.label)).toEqual(['a', 'b', 'c', 'd', 'e'])
    })
})
