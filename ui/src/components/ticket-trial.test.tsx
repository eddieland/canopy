import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import type { AgentModel } from '@/api/types'
import { tipOf } from '@/test-utils'

import { TrialChip } from './ticket-trial'

afterEach(cleanup)

const UNTIL = '2026-12-31'

function worker(source: AgentModel['source'], arm: string | null, drawn = true): AgentModel {
    return {
        agent: 'worker',
        model: arm ?? 'acme/default',
        source,
        variant: null,
        dropped_variant: null,
        rule: source === 'trial' ? `until=${UNTIL}` : null,
        last_served: null,
        trial: drawn ? { arm, until: UNTIL } : null,
    }
}

const PLANNER: AgentModel = { ...worker('config', null, false), agent: 'planner' }

describe('TrialChip', () => {
    it('says in its tip what an arm means: the trial by its last day, the model the ticket keeps for its life', () => {
        render(<TrialChip models={[worker('trial', 'acme/strong@high'), PLANNER]} />)
        const chip = screen.getByText('trial arm')
        const tip = tipOf(chip)
        expect(tip).toContain(`Drawn at random into an arm of the workers' model trial ending ${UNTIL}`)
        expect(tip).toContain("its worker runs are on acme/strong@high for the ticket's life")
        expect(tip).toContain(`\ncanopy trial report worker --until ${UNTIL}`)
        expect(tip).not.toContain('runtime.trials.worker')
    })

    it('names the control, which runs on what it would without the trial', () => {
        render(<TrialChip models={[worker('config', null)]} />)
        expect(tipOf(screen.getByText('trial control'))).toContain(
            'keep the model they would have had without the trial',
        )
    })

    it("says an override after the draw chooses the workers' model instead", () => {
        render(<TrialChip models={[worker('ticket', 'acme/strong@high')]} />)
        expect(tipOf(screen.getByText('trial arm'))).toContain(
            "But this ticket's override now chooses its workers' model, which takes its runs off the arm",
        )
    })

    it('shows nothing for a ticket never drawn', () => {
        render(<TrialChip models={[worker('config', null, false), PLANNER]} />)
        expect(screen.queryByTestId('ticket-trial')).toBeNull()
    })
})
