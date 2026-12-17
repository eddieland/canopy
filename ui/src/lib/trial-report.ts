// The Trials report (DESIGN §13): a workers' model trial, each arm read against the control of its plan size, in the
// words and rates `canopy trial report worker` prints.

import type { TrialConfigured, TrialLine, TrialsReport, TrialsSummary, TrialTicket } from '@/api/types'
import { costText } from '@/lib/cost-total'
import { counted } from '@/lib/descriptions'

/** The trial a page's `?until=` names, a day as `YYYY-MM-DD`; undefined for anything else. */
export function trialUntil(search: { until?: unknown }): string | undefined {
    return typeof search.until === 'string' && /^\d{4}-\d{2}-\d{2}$/u.test(search.until) ? search.until : undefined
}

/** An arm as the page names it: its model, or `control`. */
export function armName(arm: string | null): string {
    return arm ?? 'control'
}

/** What `total` comes to per ticket; null with no ticket. */
export function perTicket(total: number, tickets: number): number | null {
    return tickets === 0 ? null : total / tickets
}

/** A rate to `places` decimal places, as the command prints it; a dash for none. */
export function rateText(rate: number | null, places: number): string {
    return rate === null ? '–' : rate.toFixed(places)
}

/** A line's runs that ended failed as a share of its runs, `25%`; a dash with no run. */
export function failedText(line: Pick<TrialLine, 'runs' | 'failed'>): string {
    return line.runs === 0 ? '–' : `${Math.round((line.failed / line.runs) * 100)}%`
}

/** A line's cost per ticket in dollars; a dash with no ticket. */
export function perTicketCost(line: Pick<TrialLine, 'cost_usd' | 'tickets'>): string {
    return costText(perTicket(line.cost_usd, line.tickets))
}

/** What a line's cost per ticket leaves out, for its tip: undefined when every run's cost is known. */
export function uncostedText(line: Pick<TrialLine, 'uncosted_tickets'>): string | undefined {
    return line.uncosted_tickets === 0
        ? undefined
        : `Leaves out runs whose cost is unknown, on ${counted(line.uncosted_tickets, 'ticket')}`
}

/** A trial's lines of one plan size: the control, then its arms. */
export interface TrialSize {
    /** The size: `small`, `medium`, `large`, or `unsized`. */
    size: string
    /** Its lines, in the report's order. */
    lines: TrialLine[]
}

/** A report's lines by plan size, in the report's order. */
export function bySize(lines: readonly TrialLine[]): TrialSize[] {
    const sizes: TrialSize[] = []
    for (const line of lines) {
        const last = sizes.at(-1)
        if (last?.size === line.size) {
            last.lines.push(line)
        } else {
            sizes.push({ size: line.size, lines: [line] })
        }
    }
    return sizes
}

/** A share of tickets as a percentage, `20%`, to a tenth where it is not whole. */
export function shareText(share: number): string {
    return `${Number((share * 100).toFixed(1))}%`
}

/**
 * Where the trial ending `until` stands in the config now: still drawing, past its last day, or no longer the trial
 * the config names, which a ticket's draw outlives.
 */
export function trialState(until: string, configured: TrialConfigured | null): 'drawing' | 'ended' | 'removed' {
    if (configured?.until !== until) {
        return 'removed'
    }
    return configured.ended ? 'ended' : 'drawing'
}

/** A trial's state as a clause after its figures. */
const STATE_TEXT = {
    drawing: 'still drawing',
    ended: 'drew its last ticket',
    removed: 'no longer in your config',
} as const

/**
 * The page's description, the newest trial at a glance: `trial until 2026-10-31 · 3 tickets drawn, 1 into an arm ·
 * no longer in your config`. With no draw yet, the trial the config names, or that there is none.
 */
export function trialsLine(found: Pick<TrialsSummary, 'until' | 'tickets' | 'in_arms' | 'configured'>): string {
    if (found.until === null) {
        return found.configured === null
            ? 'no model trial has drawn a ticket'
            : `trial until ${found.configured.until} · no ticket drawn yet`
    }
    return [
        `trial until ${found.until}`,
        `${counted(found.tickets, 'ticket')} drawn, ${found.in_arms} into an arm`,
        STATE_TEXT[trialState(found.until, found.configured)],
    ].join(' · ')
}

/** The report's figures as its summary counts them, for its line: the tickets of the trial shown. */
export function trialsCounts(
    found: Pick<TrialsReport, 'until' | 'tickets' | 'configured'>,
): Pick<TrialsSummary, 'until' | 'tickets' | 'in_arms' | 'configured'> {
    return {
        until: found.until,
        tickets: found.tickets.length,
        in_arms: found.tickets.filter((t) => t.arm !== null).length,
        configured: found.configured,
    }
}

/**
 * What the config says of the trial shown, under its lines: what it draws while it does, what to do once it is past
 * its last day, or that the config names it no more.
 */
export function configText(until: string, configured: TrialConfigured | null): string {
    const state = trialState(until, configured)
    if (configured === null || state === 'removed') {
        const gone =
            'runtime.trials.worker no longer names this trial: its tickets keep their draw, and it draws no more.'
        return configured === null ? gone : `${gone} It names another, until ${configured.until}.`
    }
    if (state === 'ended') {
        const remove = 'Remove it from your private config once you have read this.'
        return `runtime.trials.worker drew its last ticket on ${until}. ${remove}`
    }
    const arms = counted(configured.arms.length, 'arm')
    return `runtime.trials.worker draws ${shareText(configured.share)} of tickets into ${arms} until ${until}.`
}

/** A ticket's runs that ended failed, for its cell: the count, or a dash before any run. */
export function ticketFailedText(ticket: Pick<TrialTicket, 'runs' | 'failed'>): string {
    return ticket.runs === 0 ? '–' : String(ticket.failed)
}
