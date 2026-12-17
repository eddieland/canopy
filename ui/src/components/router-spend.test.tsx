import { cleanup, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import type { RouterGroup, RouterRow } from '@/lib/router-spend'
import { renderRouted } from '@/test-utils'

import { RouterSpend } from './router-spend'

afterEach(cleanup)

function row(name: string, runs: number, cost: number, more: Partial<RouterRow> = {}): RouterRow {
    return {
        key: name,
        name,
        variant: null,
        member: false,
        runs,
        cost_usd: cost,
        ended: runs,
        failed: 0,
        served: [
            { model: 'acme/big', cost_usd: cost * 0.75, share: 0.75 },
            { model: 'acme/small', cost_usd: cost * 0.25, share: 0.25 },
        ],
        tickets: 2,
        ticketed: { runs, cost_usd: cost },
        implement: { runs: 1, cost_usd: cost / 2 },
        resume: { runs: 2, cost_usd: cost / 4 },
        ...more,
    }
}

const FUSION: RouterGroup = {
    router: 'acme/fusion',
    total: row('acme/fusion', 8, 12, { failed: 1 }),
    variants: [
        row('acme/fusion@high', 3, 9, { variant: 'high', member: true, failed: 1 }),
        row('acme/fusion', 5, 3, { key: 'acme/fusion default', member: true }),
    ],
}
const AUTO: RouterGroup = { router: 'copilot/auto', total: row('copilot/auto', 2, 4), variants: [] }

describe('RouterSpend', () => {
    it("heads each router's rows with its own, and names those under it by the variant asked for", async () => {
        await renderRouted(<RouterSpend groups={[FUSION, AUTO]} kind={undefined} range={{ days: 7 }} />)
        const table = screen.getByRole('table')
        const heads = within(table).getAllByRole('rowheader')
        expect(heads.map((head) => head.textContent)).toEqual(['acme/fusion', '@high', 'default', 'copilot/auto'])
        const high = within(table).getByRole('row', { name: /@high/u })
        // Its runs, what they spent, per run, how many failed, and what it sent them on to.
        expect(
            within(high)
                .getAllByRole('cell')
                .map((cell) => cell.textContent),
        ).toEqual(expect.arrayContaining(['3', '$9.00', '$3.00', '1', 'big 75% · small 25%']))
        const total = within(table).getByRole('row', { name: /^acme\/fusion/u })
        expect(
            within(total)
                .getAllByRole('cell')
                .map((cell) => cell.textContent),
        ).toEqual(expect.arrayContaining(['8', '$12.00', '$1.50', '1']))
    })

    it("sets an implement's cost apart from a resume's when it shows the workers' runs alone", async () => {
        await renderRouted(<RouterSpend groups={[AUTO]} kind="workers" range={{ days: 7 }} />)
        const heads = screen.getAllByRole('columnheader').map((head) => head.textContent)
        expect(heads).toEqual(expect.arrayContaining(['implement', 'resume', 'per ticket']))
        expect(heads).not.toContain('per run')
        const cells = within(screen.getByRole('row', { name: /copilot\/auto/u })).getAllByRole('cell')
        // An implement at $2.00 a run, a resume at $0.50, and each of its two tickets $2.00.
        expect(cells.map((cell) => cell.textContent)).toEqual(expect.arrayContaining(['$2.00', '$0.50']))
    })

    it("links a router's name to its page over the window and the kind shown, a variant's row to nothing", async () => {
        const { router } = await renderRouted(<RouterSpend groups={[FUSION]} kind="workers" range={{ days: 30 }} />)
        expect(within(screen.getByRole('row', { name: /@high/u })).queryByRole('link')).toBeNull()
        const link = screen.getByRole('link', { name: 'acme/fusion' })
        expect(router.buildLocation({ to: link.getAttribute('href') ?? '' }).href).toBe(
            '/reports/spend/router?router=acme%2Ffusion&days=30&kind=workers',
        )
    })
})
