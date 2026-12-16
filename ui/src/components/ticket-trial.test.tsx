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
    it('names an arm, the trial by its last day in its tip, and the model the ticket keeps for its life', () => {
        render(<TrialChip models={[worker('trial', 'acme/strong@high'), PLANNER]} />)
        const chip = screen.getByText('trial arm')
        const tip = tipOf(chip)
        expect(tip).toContain(`runtime.trials.worker: until=${UNTIL}`)
        expect(tip).toContain("its worker runs are on acme/strong@high for the ticket's life")
        expect(tip).toContain(`canopy trial report worker --until ${UNTIL}`)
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
            "This ticket's override now chooses its workers' model instead",
        )
    })

    it('shows nothing for a ticket never drawn', () => {
        render(<TrialChip models={[worker('config', null, false), PLANNER]} />)
        expect(screen.queryByTestId('ticket-trial')).toBeNull()
    })
})
