import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import type { RouterGroup, RouterRow } from '@/lib/router-spend'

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
    it("heads each router's rows with its own, and names those under it by the variant asked for", () => {
        render(<RouterSpend groups={[FUSION, AUTO]} />)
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
})
