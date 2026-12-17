import { describe, expect, it } from 'vitest'

import type { TrialConfigured, TrialLine } from '@/api/types'

import {
    bySize,
    configText,
    failedText,
    perTicketCost,
    rateText,
    shareText,
    trialsLine,
    trialState,
    trialUntil,
    uncostedText,
} from './trial-report'

const UNTIL = '2026-12-31'

function configured(over: Partial<TrialConfigured> = {}): TrialConfigured {
    return { until: UNTIL, arms: ['acme/strong@high', 'acme/cheap'], share: 0.2, ended: false, ...over }
}

function line(over: Partial<TrialLine>): TrialLine {
    return {
        size: 'small',
        arm: null,
        tickets: 4,
        runs: 6,
        resumes: 2,
        failed: 1,
        cost_usd: 9,
        uncosted_tickets: 0,
        too_few: true,
        ...over,
    }
}

describe('trialUntil', () => {
    it('takes a day and drops anything else', () => {
        expect(trialUntil({ until: UNTIL })).toBe(UNTIL)
        expect(trialUntil({ until: 'December' })).toBeUndefined()
        expect(trialUntil({ until: 20261231 })).toBeUndefined()
        expect(trialUntil({})).toBeUndefined()
    })
})

describe("a line's rates", () => {
    it('reads as the command prints them, a dash where there is nothing to divide by', () => {
        expect(rateText(1.5, 1)).toBe('1.5')
        expect(rateText(null, 1)).toBe('–')
        expect(failedText(line({ runs: 6, failed: 1 }))).toBe('17%')
        expect(failedText(line({ runs: 0, failed: 0 }))).toBe('–')
        expect(perTicketCost(line({ cost_usd: 9, tickets: 4 }))).toBe('$2.25')
        expect(perTicketCost(line({ cost_usd: 0, tickets: 0 }))).toBe('–')
    })

    it('says what a cost per ticket leaves out, only when it leaves something out', () => {
        expect(uncostedText(line({}))).toBeUndefined()
        expect(uncostedText(line({ uncosted_tickets: 2 }))).toBe('Leaves out runs whose cost is unknown, on 2 tickets')
    })
})

describe('bySize', () => {
    it("groups the report's lines by size, in its order", () => {
        const lines = [
            line({ size: 'small' }),
            line({ size: 'small', arm: 'acme/cheap' }),
            line({ size: 'large', arm: 'acme/cheap' }),
        ]
        expect(bySize(lines).map((s) => [s.size, s.lines.map((n) => n.arm)])).toEqual([
            ['small', [null, 'acme/cheap']],
            ['large', ['acme/cheap']],
        ])
    })
})

describe("a trial's state", () => {
    it('follows the config: drawing, past its last day, or named no more', () => {
        expect(trialState(UNTIL, configured())).toBe('drawing')
        expect(trialState(UNTIL, configured({ ended: true }))).toBe('ended')
        expect(trialState(UNTIL, null)).toBe('removed')
        expect(trialState('2026-10-31', configured())).toBe('removed')
    })

    it('says what the config draws, what to do once it ended, and that a draw outlives it', () => {
        expect(shareText(0.2)).toBe('20%')
        expect(shareText(0.125)).toBe('12.5%')
        expect(configText(UNTIL, configured())).toBe(
            `runtime.trials.worker draws 20% of tickets into 2 arms until ${UNTIL}.`,
        )
        expect(configText(UNTIL, configured({ ended: true }))).toContain('Remove it from your private config')
        expect(configText(UNTIL, null)).toContain('no longer names this trial')
        expect(configText('2026-10-31', configured())).toContain(`It names another, until ${UNTIL}.`)
    })
})

describe('trialsLine', () => {
    it('names the trial, its tickets, and where it stands', () => {
        expect(trialsLine({ until: UNTIL, tickets: 12, in_arms: 3, configured: configured() })).toBe(
            `trial until ${UNTIL} · 12 tickets drawn, 3 into an arm · still drawing`,
        )
        expect(trialsLine({ until: UNTIL, tickets: 1, in_arms: 0, configured: null })).toBe(
            `trial until ${UNTIL} · 1 ticket drawn, 0 into an arm · no longer in your config`,
        )
    })

    it('says so when nothing was drawn, with the trial that will draw if there is one', () => {
        expect(trialsLine({ until: null, tickets: 0, in_arms: 0, configured: null })).toBe(
            'no model trial has drawn a ticket',
        )
        expect(trialsLine({ until: null, tickets: 0, in_arms: 0, configured: configured() })).toBe(
            `trial until ${UNTIL} · no ticket drawn yet`,
        )
    })
})
