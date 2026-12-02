import type { SpendAsked, SpendAskedTicket, SpendKind, SpendModel } from '@/api/types'
import { isRouter, pickerModel, withoutVariant } from '@/lib/models'

/** One model a router's runs were sent on to, and how much of what they spent it took. */
export interface RouterServed {
    /** The model, as `provider/model`. */
    model: string
    /** What the runs spent on it, in dollars. */
    cost_usd: number
    /** That over what the runs spent on every model, 0 to 1; null when they spent nothing. */
    share: number | null
}

/** Some of a By router row's runs, and what they spent. */
export interface RouterRuns {
    /** How many runs. */
    runs: number
    /** What they spent, in dollars. */
    cost_usd: number
}

/** One row of the By router table: a router's runs, all of them or those that asked for it at one variant. */
export interface RouterRow {
    /** What tells the row from the table's others. */
    key: string
    /** What the row names: the router, as `provider/model`, or what its runs asked for, variant and all. */
    name: string
    /** The variant its runs asked for the router at, for a row under a router's own; null for any other row. */
    variant: string | null
    /** Whether it is a row under a router's own, of the runs that asked for it at one variant or at none. */
    member: boolean
    /** How many runs, each counted once whatever it was sent on to. */
    runs: number
    /** What they spent, in dollars. */
    cost_usd: number
    /** Of the runs, how many have ended. */
    ended: number
    /** Of those, how many failed, as the Health page counts them. */
    failed: number
    /** The models they were sent on to, the most costly first. */
    served: RouterServed[]
    /** How many tickets the runs name between them; 0 when none names one, as an overseer's or a chore's. */
    tickets: number
    /** The runs that name a ticket, and what they spent: what `tickets` cost between them. */
    ticketed: RouterRuns
    /** The worker runs that started a ticket's work, an `implement`. */
    implement: RouterRuns
    /** The worker runs that carried a ticket's work on, a `resume`. */
    resume: RouterRuns
}

/** A router of the By router table: its runs, and those at each variant when they asked for more than one. */
export interface RouterGroup {
    /** The router, as `provider/model`. */
    router: string
    /** All its runs, named for the router, or for what they asked for when that is one thing alone. */
    total: RouterRow
    /** Its runs at each variant asked for, the most costly first; none when they all asked for the same. */
    variants: RouterRow[]
}

/**
 * The By router table's groups: each router (`isRouter`, with the `routers` config names) the runs of `kind`, or of
 * every kind with none, asked for and were sent on from, the most costly first. `asked` counts each run once, where
 * `models` counts it under each model that served it, so a router's runs, what a run of them cost, and how many
 * failed are its own; `models` says what they were sent on to. A router asked for at two variants or more has a row
 * for each under its own, so one variant reads against another. `tickets` says which tickets those runs name and what
 * each run did, so a row has what a ticket cost at it, however many runs that took, and a first run apart from a
 * resume. A model that is no router and did not serve is in no group: By model says what it asked for.
 */
export function routerGroups(
    asked: readonly SpendAsked[],
    models: readonly SpendModel[],
    tickets: readonly SpendAskedTicket[],
    kind: SpendKind | undefined,
    routers: readonly string[],
): RouterGroup[] {
    const of = <T extends { kind: SpendKind }>(rows: readonly T[]) =>
        rows.filter((row) => kind === undefined || row.kind === kind)
    const sentOn = of(models)
    const named = of(tickets)
    const byRouter = new Map<string, Map<string, SpendAsked[]>>()
    for (const row of of(asked)) {
        if (isRouter(row.asked, routers)) {
            const router = withoutVariant(row.asked)
            const variants = byRouter.get(router) ?? new Map<string, SpendAsked[]>()
            variants.set(row.asked, [...(variants.get(row.asked) ?? []), row])
            byRouter.set(router, variants)
        }
    }
    const groups = [...byRouter].map(([router, variants]): RouterGroup => {
        const each = [...variants].map(([name, rows]) =>
            Object.assign(summed(rows, sentOn, named), {
                key: name,
                name,
                variant: pickerModel(name).variant,
                member: true,
            }),
        )
        const [only] = each
        if (each.length === 1 && only !== undefined) {
            return { router, total: { ...only, variant: null, member: false }, variants: [] }
        }
        const total = { ...summed([...variants.values()].flat(), sentOn, named), key: `${router} *`, name: router }
        return { router, total: { ...total, variant: null, member: false }, variants: each.toSorted(dearestFirst) }
    })
    return groups.toSorted((a, b) => dearestFirst(a.total, b.total))
}

/** What a By router row's runs, or some of them, spent each, on average; null for no run. */
export function perRouterRun(row: RouterRuns): number | null {
    return row.runs === 0 ? null : row.cost_usd / row.runs
}

/** What each ticket a By router row's runs name cost at it, over however many runs it took; null with no ticket. */
export function perRouterTicket(row: Pick<RouterRow, 'tickets' | 'ticketed'>): number | null {
    return row.tickets === 0 ? null : row.ticketed.cost_usd / row.tickets
}

/** What a By router row's per ticket counts, on its hover: `3 tickets, 2.3 runs each`. Undefined with no ticket. */
export function routerTicketHint(row: Pick<RouterRow, 'tickets' | 'ticketed'>): string | undefined {
    if (row.tickets === 0) {
        return undefined
    }
    const each = (row.ticketed.runs / row.tickets).toFixed(1)
    return row.tickets === 1 ? `1 ticket, ${each} runs` : `${row.tickets} tickets, ${each} runs each`
}

/** Every row of the By router table's groups, each router's own and those under it, as a column's figures are read. */
export function routerRows(groups: readonly RouterGroup[]): RouterRow[] {
    return groups.flatMap((group) => [group.total, ...group.variants])
}

// The figures of the runs `rows` count, what `models` says those that asked for the same were sent on to, and what
// `tickets` says of the tickets they name.
function summed(
    rows: readonly SpendAsked[],
    models: readonly SpendModel[],
    tickets: readonly SpendAskedTicket[],
): Omit<RouterRow, 'key' | 'name' | 'variant' | 'member'> {
    const asked = new Set(rows.map((row) => row.asked))
    const cost = rows.reduce((sum, row) => sum + row.cost_usd, 0)
    const spent = new Map<string, number>()
    for (const m of models) {
        if (m.model !== null && typeof m.asked === 'string' && asked.has(m.asked)) {
            spent.set(m.model, (spent.get(m.model) ?? 0) + (m.cost_usd ?? 0))
        }
    }
    const served = [...spent]
        .map(([model, usd]) => ({ model, cost_usd: usd, share: cost === 0 ? null : usd / cost }))
        .toSorted((a, b) => (a.cost_usd === b.cost_usd ? a.model.localeCompare(b.model) : b.cost_usd - a.cost_usd))
    return {
        runs: rows.reduce((sum, row) => sum + row.runs, 0),
        cost_usd: cost,
        ended: rows.reduce((sum, row) => sum + row.ended, 0),
        failed: rows.reduce((sum, row) => sum + row.failed, 0),
        served,
        tickets: new Set(tickets.filter((t) => asked.has(t.asked)).map((t) => t.ticket_key)).size,
        ticketed: runsOf(tickets.filter((t) => asked.has(t.asked))),
        implement: runsOf(tickets.filter((t) => asked.has(t.asked) && t.run_kind === 'implement')),
        resume: runsOf(tickets.filter((t) => asked.has(t.asked) && t.run_kind === 'resume')),
    }
}

function runsOf(rows: readonly SpendAskedTicket[]): RouterRuns {
    return { runs: rows.reduce((n, t) => n + t.runs, 0), cost_usd: rows.reduce((n, t) => n + t.cost_usd, 0) }
}

function dearestFirst(a: Pick<RouterRow, 'cost_usd' | 'name'>, b: Pick<RouterRow, 'cost_usd' | 'name'>): number {
    return a.cost_usd === b.cost_usd ? a.name.localeCompare(b.name) : b.cost_usd - a.cost_usd
}
