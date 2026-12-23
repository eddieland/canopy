import { describe, expect, it } from 'vitest'

import { evidenceLine, evidenceOf, filterWords, linkable, pageOf, refined, runsQuery, runsSearch } from './evidence'
import type { EvidenceSearch } from './evidence'

// What an address holds of `search`, its keys with nothing left out.
function held(search: EvidenceSearch): Record<string, unknown> {
    return Object.fromEntries(Object.entries(runsSearch(search)).filter(([, value]) => value !== undefined))
}

const WEEK = { from: '2026-10-02', to: '2026-10-08' }

describe('evidence', () => {
    it('comes back from an address as it went in', () => {
        const search: EvidenceSearch = {
            ...WEEK,
            ids: [3, 1],
            tickets: ['PROJ-1', 'PROJ-2'],
            kind: ['implement', 'resume'],
            status: ['failed'],
            repo: 'web',
            model: 'anthropic/claude-sonnet-4-5',
            reason: 'ci',
            effort: 'small',
            label: 'How runs ended',
        }
        expect(held(search)).toMatchObject({ ids: '3,1', tickets: 'PROJ-1,PROJ-2', kind: 'implement,resume' })
        expect(evidenceOf(held(search))).toEqual(search)
    })

    it('holds one id as a number, which the router reads it back as', () => {
        expect(held({ ids: [39] })).toEqual({ ids: 39 })
        expect(evidenceOf({ ids: 39 }).ids).toEqual([39])
        expect(runsQuery({ ids: [39] }, 1).ids).toBe('39')
    })

    it('leaves out of a hand-written address what is no value of its filter', () => {
        const found = evidenceOf({
            ids: 'x,4,4,-1',
            kind: 'implement,toString,review',
            status: 'ok',
            from: '2026-02-31',
            to: 20_261_008,
            reason: 'mood',
            effort: ['small'],
            repo: '',
        })
        expect(Object.fromEntries(Object.entries(found).filter(([, value]) => value !== undefined))).toEqual({
            ids: [4],
            kind: ['implement'],
        })
    })

    it('is no link when it would open other runs than were counted: a list of none, or one too long', () => {
        expect(linkable({ kind: ['implement'] })).toBe(true)
        expect(linkable({ ids: [] })).toBe(false)
        expect(linkable({ ...WEEK, status: [] })).toBe(false)
        expect(linkable({ ids: Array.from({ length: 500 }, (_, i) => i) })).toBe(true)
        expect(linkable({ ids: Array.from({ length: 501 }, (_, i) => i) })).toBe(false)
        expect(linkable({ tickets: Array.from({ length: 101 }, (_, i) => `P-${i}`) })).toBe(false)
    })

    it('says which runs in one sentence, over the days the server read', () => {
        const found = { total: 3, first: '2026-10-02', last: '2026-10-08' }
        expect(evidenceLine({ ...WEEK, kind: ['implement'], status: ['done'], label: 'How runs ended' }, found)).toBe(
            'How runs ended: 3 implement runs, done, started from Oct 2, 2026 to Oct 8, 2026',
        )
        expect(evidenceLine({ kind: ['implement', 'resume'] }, { ...found, total: 0 })).toBe(
            'no implement or resume runs, started from Oct 2, 2026 to Oct 8, 2026',
        )
        expect(
            evidenceLine(
                { ids: [1, 2], tickets: ['A-1', 'A-2', 'A-3', 'A-4'], repo: 'web', reason: 'ci', effort: 'small' },
                { total: 1, first: null, last: null },
            ),
        ).toBe('1 run, of the 2 named, on 4 tickets, in web, resumed for ci, of a small plan')
    })

    it('names each filter once, the two days as one', () => {
        expect(filterWords({ ...WEEK, status: ['failed', 'timeout'] })).toEqual([
            { keys: ['from', 'to'], name: 'started', value: 'from Oct 2, 2026 to Oct 8, 2026' },
            { keys: ['status'], name: 'status', value: 'failed or timeout' },
        ])
    })

    it("drops the figure's words with a filter changed, since the runs are no longer the figure's", () => {
        const search: EvidenceSearch = { ...WEEK, kind: ['plan'], label: 'How runs ended' }
        expect(held(refined(search, { kind: undefined }))).toEqual(WEEK)
        expect(held(refined(search, { status: ['done'] }))).toEqual({ ...WEEK, kind: 'plan', status: 'done' })
    })

    it('reads a page past the first, and anything else as the first', () => {
        expect([{ page: 3 }, { page: 0 }, { page: 1.5 }, { page: '2' }, {}].map((raw) => pageOf(raw))).toEqual([
            3, 1, 1, 1, 1,
        ])
        expect(runsQuery({}, 3)).toMatchObject({ limit: 200, offset: 400 })
    })
})
