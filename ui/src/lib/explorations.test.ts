import { describe, expect, it } from 'vitest'

import { mockExplorations } from '@/api/mocks'
import type { ExplorationSummary } from '@/api/types'

import { EXPLORATION_LOOK, briefOnPage, budgetText } from './explorations'

function exploration(fields: Partial<ExplorationSummary>): ExplorationSummary {
    const [first] = mockExplorations.explorations
    if (first === undefined) {
        throw new Error('no mock exploration')
    }
    return { ...first, ...fields }
}

describe('budgetText', () => {
    it('says the rounds alone while no round reported a cost and no dollars bound it', () => {
        expect(budgetText(exploration({ rounds: 4, max_rounds: 12, cost_usd: 0, max_cost_usd: null }))).toBe(
            '4 of 12 rounds',
        )
    })

    it('says what its rounds cost once one reported a cost', () => {
        expect(budgetText(exploration({ rounds: 4, max_rounds: 12, cost_usd: 0.5, max_cost_usd: null }))).toBe(
            '4 of 12 rounds, $0.50',
        )
    })

    it('says the dollars against their bound when one bounds it', () => {
        expect(budgetText(exploration({ rounds: 3, max_rounds: 20, cost_usd: 1.25, max_cost_usd: 5 }))).toBe(
            '3 of 20 rounds, $1.25 of $5.00',
        )
    })
})

describe('EXPLORATION_LOOK', () => {
    it('wears the blocked color where the exploration waits on the operator', () => {
        expect(EXPLORATION_LOOK.stuck).toEqual({ state: 'blocked', word: 'stuck' })
        expect(EXPLORATION_LOOK.spent).toEqual({ state: 'blocked', word: 'budget spent' })
        expect(EXPLORATION_LOOK.stopped.state).toBe('stopped')
    })
})

describe('briefOnPage', () => {
    it("raises each of canopy's headings a level, and leaves every other line as written", () => {
        const brief = '## Candidates\n\n### Declined cards (`retries`)\n\n> ## quoted\n\n- #1 is \\## not one\n'
        expect(briefOnPage(brief)).toBe(
            '# Candidates\n\n## Declined cards (`retries`)\n\n> ## quoted\n\n- #1 is \\## not one\n',
        )
    })
})
