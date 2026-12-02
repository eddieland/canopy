import type { SpendAsked, SpendKind, SpendModel } from '@/api/types'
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
 * for each under its own, so one intensity reads against another. A model that is no router and did not serve is in
 * no group: By model says what it asked for.
 */
export function routerGroups(
    asked: readonly SpendAsked[],
    models: readonly SpendModel[],
    kind: SpendKind | undefined,
    routers: readonly string[],
): RouterGroup[] {
    const of = <T extends { kind: SpendKind }>(rows: readonly T[]) =>
        rows.filter((row) => kind === undefined || row.kind === kind)
    const sentOn = of(models)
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
            Object.assign(summed(rows, sentOn), {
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
        const total = { ...summed([...variants.values()].flat(), sentOn), key: `${router} *`, name: router }
        return { router, total: { ...total, variant: null, member: false }, variants: each.toSorted(dearestFirst) }
    })
    return groups.toSorted((a, b) => dearestFirst(a.total, b.total))
}

/** What a By router row's runs spent each, on average; null for a row of no run. */
export function perRouterRun(row: Pick<RouterRow, 'runs' | 'cost_usd'>): number | null {
    return row.runs === 0 ? null : row.cost_usd / row.runs
}

/** Every row of the By router table's groups, each router's own and those under it, as a column's figures are read. */
export function routerRows(groups: readonly RouterGroup[]): RouterRow[] {
    return groups.flatMap((group) => [group.total, ...group.variants])
}

// The figures of the runs `rows` count, and what `models` says those that asked for the same were sent on to.
function summed(
    rows: readonly SpendAsked[],
    models: readonly SpendModel[],
): Pick<RouterRow, 'runs' | 'cost_usd' | 'ended' | 'failed' | 'served'> {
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
    }
}

function dearestFirst(a: Pick<RouterRow, 'cost_usd' | 'name'>, b: Pick<RouterRow, 'cost_usd' | 'name'>): number {
    return a.cost_usd === b.cost_usd ? a.name.localeCompare(b.name) : b.cost_usd - a.cost_usd
}
