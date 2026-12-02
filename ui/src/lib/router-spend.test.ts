import { describe, expect, it } from 'vitest'

import type { SpendAsked, SpendModel } from '@/api/types'

import { perRouterRun, routerGroups, routerRows } from './router-spend'

const ROUTERS = ['acme/fusion']

function asked(kind: SpendAsked['kind'], model: string, runs: number, cost: number, failed = 0): SpendAsked {
    return { kind, asked: model, runs, replies: runs, cost_usd: cost, ended: runs, failed }
}

function served(kind: SpendModel['kind'], model: string, by: string | null, runs: number, cost: number): SpendModel {
    return {
        kind,
        model,
        asked: by,
        runs,
        replies: runs,
        cost_usd: cost,
        ended: runs,
        failed: 0,
        unread: false,
        workspace_runs: null,
        workspace_cost_usd: null,
    }
}

const ASKED = [
    asked('workers', 'acme/fusion@high', 3, 9, 1),
    asked('workers', 'acme/fusion@low', 4, 2),
    asked('reviews', 'acme/fusion@low', 1, 1),
    asked('workers', 'copilot/auto', 2, 13),
    // No router: a model that did not serve.
    asked('workers', 'acme/gone', 1, 50),
]
const MODELS = [
    served('workers', 'acme/big', 'acme/fusion@high', 3, 6),
    served('workers', 'acme/small', 'acme/fusion@high', 2, 3),
    served('workers', 'acme/small', 'acme/fusion@low', 4, 2),
    served('reviews', 'acme/big', 'acme/fusion@low', 1, 1),
    served('workers', 'acme/big', 'copilot/auto', 2, 13),
    served('workers', 'acme/big', 'acme/gone', 1, 50),
    served('workers', 'acme/big', null, 7, 70),
]

describe('routerGroups', () => {
    it('sums a router over its variants, each run once, with a row for each variant under it', () => {
        const [auto, fusion, ...rest] = routerGroups(ASKED, MODELS, undefined, ROUTERS)
        expect(rest).toEqual([])
        // The dearest router first; one asked for one way alone is its own row, named as asked.
        expect(auto).toMatchObject({ router: 'copilot/auto', total: { name: 'copilot/auto', runs: 2 }, variants: [] })
        expect(fusion?.total).toMatchObject({
            name: 'acme/fusion',
            member: false,
            runs: 8,
            cost_usd: 12,
            ended: 8,
            failed: 1,
        })
        expect(fusion?.total.served).toEqual([
            { model: 'acme/big', cost_usd: 7, share: 7 / 12 },
            { model: 'acme/small', cost_usd: 5, share: 5 / 12 },
        ])
        // Every kind's runs summed, the dearest variant first.
        expect(fusion?.variants.map((v) => [v.name, v.variant, v.member, v.runs, v.cost_usd])).toEqual([
            ['acme/fusion@high', 'high', true, 3, 9],
            ['acme/fusion@low', 'low', true, 5, 3],
        ])
        expect(fusion?.variants[1]?.served.map((s) => [s.model, s.cost_usd])).toEqual([
            ['acme/small', 2],
            ['acme/big', 1],
        ])
    })

    it("keeps one kind's runs", () => {
        const [fusion, ...rest] = routerGroups(ASKED, MODELS, 'reviews', ROUTERS)
        expect(rest).toEqual([])
        expect(fusion?.total).toMatchObject({ name: 'acme/fusion@low', runs: 1, cost_usd: 1, member: false })
        expect(fusion?.variants).toEqual([])
    })

    it('takes a model for a router by its name alone when config names none', () => {
        expect(routerGroups(ASKED, MODELS, undefined, []).map((g) => g.router)).toEqual(['copilot/auto'])
        expect(routerGroups([], MODELS, undefined, ROUTERS)).toEqual([])
    })
})

describe('routerRows and perRouterRun', () => {
    it("lists a router's own row, then its variants', each with what a run cost", () => {
        const rows = routerRows(routerGroups(ASKED, MODELS, 'workers', ROUTERS))
        expect(rows.map((r) => [r.name, perRouterRun(r)])).toEqual([
            ['copilot/auto', 6.5],
            ['acme/fusion', 11 / 7],
            ['acme/fusion@high', 3],
            ['acme/fusion@low', 0.5],
        ])
        expect(perRouterRun({ runs: 0, cost_usd: 0 })).toBeNull()
    })
})
