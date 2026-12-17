// A router's page: what one router sent its runs on to over a window, by model and by day.
// The numbers are the server's; this lays them out.

import type { SpendAsked, SpendKind, SpendModel, SpendRouter, SpendRouterDay } from '@/api/types'
import type { DayBar, DayChartSeries } from '@/lib/chart'
import type { Clock } from '@/lib/clock'
import { costText } from '@/lib/cost-total'
import { counted } from '@/lib/descriptions'
import { modelNames } from '@/lib/models'
import { windowName } from '@/lib/report-window'
import { dayLabel, dayName, shareText } from '@/lib/spend'

// The models' fills by their rank in the window's spend, the CI page's checks', written out so Tailwind finds them;
// past them one neutral for the rest together.
const MODEL_FILLS = ['bg-check-1', 'bg-check-2', 'bg-check-3', 'bg-check-4'] as const
const OTHER_FILL = 'bg-check-other'

/** One row of a router's Sent on to table: the router's runs, those at one variant, or one model's part of either. */
export interface SentRow {
    /** What tells the row from the table's others. */
    key: string
    /** What the row is of: every run of the router's, its runs at one variant, or a model that served some. */
    of: 'router' | 'variant' | 'model'
    /** What it names: the router, what its runs asked for, variant and all, or the model, each as `provider/model`. */
    name: string
    /** Its runs: each counted once for a router's or a variant's, and those a model wrote a reply of for a model's. */
    runs: number
    /** What they spent, a model's on that model alone, in dollars. */
    cost_usd: number
    /** Of the runs, how many have ended. */
    ended: number
    /** Of those, how many failed, as the Health page counts them. */
    failed: number
    /** A model's part of what its group's runs spent, 0 to 1; null for a router's or a variant's row, or of nothing. */
    share: number | null
}

/** A group of the Sent on to table: a router's runs, or those at one variant, over the models that served them. */
export interface SentGroup {
    /** What tells the group from the table's others. */
    key: string
    /** The runs themselves, each counted once. */
    head: SentRow
    /** The models that served them, the most costly first. */
    models: SentRow[]
}

/**
 * The Sent on to table's groups, of `kind`'s runs or of every kind's with none: the router's runs at each variant
 * asked for, the most costly first, each over the models that served them. A router asked for at two variants or more
 * has a group of all its runs first, so the whole reads before its parts. A run sent on to two models is one run of
 * its group's head and a run under each model.
 */
export function sentGroups(
    found: Pick<SpendRouter, 'router' | 'asked' | 'models'>,
    kind: SpendKind | undefined,
): SentGroup[] {
    const asked = found.asked.filter((row) => kind === undefined || row.kind === kind)
    const models = found.models.filter((row) => kind === undefined || row.kind === kind)
    const variants = [...new Set(asked.map((row) => row.asked))].map((name) =>
        group(
            name,
            'variant',
            asked.filter((row) => row.asked === name),
            models.filter((row) => row.asked === name),
        ),
    )
    const each = variants.toSorted(dearestFirst)
    return each.length > 1 ? [group(found.router, 'router', asked, models), ...each] : each
}

// One group: its head, the runs of `asked` summed, each counted once, over `models` summed by model.
function group(
    name: string,
    of: 'router' | 'variant',
    asked: readonly SpendAsked[],
    models: readonly SpendModel[],
): SentGroup {
    const spent = models.reduce((sum, row) => sum + (row.cost_usd ?? 0), 0)
    const served = [...new Set(models.flatMap((row) => (row.model === null ? [] : [row.model])))].map(
        (model): SentRow => {
            const rows = models.filter((row) => row.model === model)
            const cost = rows.reduce((sum, row) => sum + (row.cost_usd ?? 0), 0)
            const { runs, ended, failed } = outcomes(rows)
            return {
                key: `${of} ${name} ${model}`,
                of: 'model',
                name: model,
                runs,
                ended,
                failed,
                cost_usd: cost,
                share: spent === 0 ? null : cost / spent,
            }
        },
    )
    const { runs, ended, failed } = outcomes(asked)
    const head: SentRow = {
        key: `${of} ${name}`,
        of,
        name,
        runs,
        ended,
        failed,
        cost_usd: asked.reduce((sum, row) => sum + row.cost_usd, 0),
        share: null,
    }
    return { key: head.key, head, models: served.toSorted((a, b) => b.cost_usd - a.cost_usd) }
}

// Some rows' runs summed, with how many ended and how many of those failed.
function outcomes(
    rows: readonly Pick<SpendAsked, 'runs' | 'ended' | 'failed'>[],
): Pick<SentRow, 'runs' | 'ended' | 'failed'> {
    return {
        runs: rows.reduce((sum, row) => sum + row.runs, 0),
        ended: rows.reduce((sum, row) => sum + row.ended, 0),
        failed: rows.reduce((sum, row) => sum + row.failed, 0),
    }
}

// The dearest group first, then by name.
function dearestFirst(a: SentGroup, b: SentGroup): number {
    const by = b.head.cost_usd - a.head.cost_usd
    return by === 0 ? a.head.name.localeCompare(b.head.name) : by
}

/** What a Sent on to row's runs spent each, on average; null for no run. */
export function perSentRun(row: Pick<SentRow, 'runs' | 'cost_usd'>): number | null {
    return row.runs === 0 ? null : row.cost_usd / row.runs
}

/**
 * The page's description, the window's state: `$5.23 over 30 days · 4 runs sent on to 3 models`, or that no run asked
 * for the router in it. `groups` are `sentGroups`', whose first is all the router's runs.
 */
export function routerLine(
    groups: readonly SentGroup[],
    range: { days?: number | null; hours?: number | null },
): string {
    const [all] = groups
    if (all === undefined) {
        return `no run asked for it over ${windowName(range)}`
    }
    const sent = `${counted(all.head.runs, 'run')} sent on to ${counted(all.models.length, 'model')}`
    return `${costText(all.head.cost_usd)} over ${windowName(range)} · ${sent}`
}

/** One series of the mix chart: a model the router sent runs on to, or the models past the dearest four together. */
export interface MixSeries extends DayChartSeries {
    /** The models it counts, each as `provider/model`: one, or the rest. */
    models: readonly string[]
}

/** One day of the mix chart, or one hour: what the router's runs that started in it spent on each series. */
export interface MixDay extends Pick<SpendRouterDay, 'day' | 'start'> {
    /** What they spent on every model together, in dollars. */
    total: number
    /** Each series' part, in `mixSeries`' order: what was spent on it, and the runs it wrote a reply of. */
    sent: readonly { cost_usd: number; runs: number }[]
}

/**
 * The mix chart's series, of `kind`'s runs or every kind's: the models the router sent runs on to in the window, by
 * what was spent on each, the most first, in the check fills by rank. Two or more past four are one series in the
 * neutral, named for how many they are, so the chart's colors stay few enough to tell apart; a fifth alone keeps its
 * name, in the neutral. A series' key is its
 * rank, `model-0`, since a model's id holds a slash.
 */
export function mixSeries(found: Pick<SpendRouter, 'per_day'>, kind: SpendKind | undefined): MixSeries[] {
    const spent = new Map<string, number>()
    for (const row of found.per_day.flatMap((day) => sentOf(day, kind))) {
        spent.set(row.model, (spent.get(row.model) ?? 0) + row.cost_usd)
    }
    const ranked = [...spent]
        .toSorted(([a, m], [b, n]) => (n === m ? a.localeCompare(b) : n - m))
        .map(([model]) => model)
    const names = modelNames(ranked)
    // A fifth model alone keeps its name: `other` is for two or more.
    const lone = ranked.length <= MODEL_FILLS.length + 1 ? ranked.length : MODEL_FILLS.length
    const series = ranked.slice(0, lone).map((model, i): MixSeries => ({
        key: `model-${i}`,
        label: names.get(model) ?? model,
        hint: `What its runs spent on ${model}`,
        fill: MODEL_FILLS[i] ?? OTHER_FILL,
        models: [model],
    }))
    const rest = ranked.slice(lone)
    if (rest.length === 0) {
        return series
    }
    return [
        ...series,
        {
            key: 'model-other',
            label: `${rest.length} others`,
            hint: `What its runs spent on the models past the dearest ${lone}: ${rest.join(', ')}`,
            fill: OTHER_FILL,
            models: rest,
        },
    ]
}

/** Each day of the window, or hour, oldest first, with what the router's runs spent on each of `series` in it. */
export function mixDays(
    found: Pick<SpendRouter, 'per_day'>,
    kind: SpendKind | undefined,
    series: readonly MixSeries[],
): MixDay[] {
    return found.per_day.map((day) => {
        const rows = sentOf(day, kind)
        const sent = series.map((s) => {
            const mine = rows.filter((row) => s.models.includes(row.model))
            return {
                cost_usd: mine.reduce((sum, row) => sum + row.cost_usd, 0),
                runs: mine.reduce((sum, row) => sum + row.runs, 0),
            }
        })
        return { day: day.day, start: day.start, total: sent.reduce((sum, s) => sum + s.cost_usd, 0), sent }
    })
}

// A day's rows of one kind, or of every kind.
function sentOf(day: SpendRouterDay, kind: SpendKind | undefined): SpendRouterDay['sent'] {
    return day.sent.filter((row) => kind === undefined || row.kind === kind)
}

/** Each day, or hour, as the mix chart draws it: its series bottom up, the dearest of the window lowest. */
export function mixBars(days: readonly MixDay[], series: readonly MixSeries[], clock: Clock): DayBar[] {
    return days.map((day) => ({
        key: day.day,
        label: dayLabel(day, clock),
        hint: mixHint(day, series, clock),
        total: day.total,
        totalText: costText(day.total),
        segments: series.map((s, i) => ({ key: s.key, fill: s.fill, value: day.sent[i]?.cost_usd ?? 0 })),
    }))
}

/**
 * A day's bar on hover: its date, what the router's runs spent, and each model's part with its share of the day, by
 * the legend's names: `Sep 24: $1.58, claude-sonnet-4.5 $1.10 (70%), gpt-5 $0.48 (30%)`.
 */
export function mixHint(day: MixDay, series: readonly MixSeries[], clock: Clock): string {
    const parts = series.flatMap((s, i) => {
        const cost = day.sent[i]?.cost_usd ?? 0
        return cost > 0 ? [`${s.label} ${costText(cost)} (${shareText(cost / day.total)})`] : []
    })
    const name = dayName(day, clock)
    return parts.length === 0 ? `${name}: none of its runs` : `${name}: ${costText(day.total)}, ${parts.join(', ')}`
}

/**
 * What a cell of the mix table counts, on its hover: the runs the series' models wrote a reply of that day and their
 * share of the day's spend, `1 run, 70% of the day`. Undefined for a day with none.
 */
export function mixCellHint(day: MixDay, index: number): string | undefined {
    const cell = day.sent[index]
    if (cell === undefined || cell.runs === 0) {
        return undefined
    }
    return `${counted(cell.runs, 'run')}, ${shareText(day.total === 0 ? null : cell.cost_usd / day.total)} of its spend`
}
