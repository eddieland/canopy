// Changes, the report: what changed of the workspace's setup, and the days before a day against those from it on. The
// log, the figures, and the tests they pass are the server's (`canopy.serve.setup_changes`); this says them in words.

import type { ComparisonReport, Insight, InsightDays, SettingChange, SetupChange } from '@/api/types'
import { counted } from '@/lib/descriptions'
import { ofVerdict } from '@/lib/insights'
import { hoursChange, pointsChange, readoutDelta, usdChange } from '@/lib/readout-delta'
import { dayText } from '@/lib/sessions'

/** The days on each side when the address names none, the server's own default. */
export const DEFAULT_COMPARE_DAYS: InsightDays = 14

/** How many of a change's settings its sentence names before it counts the rest. */
export const SETTINGS_NAMED = 3

// How a median's change is written, by its metric: every other figure is a share, whose change is in points.
const CHANGE_IN: Partial<Record<Insight['metric'], (size: number) => string>> = {
    cost_to_land: usdChange,
    time_to_land: hoursChange,
    answer_wait: hoursChange,
}

const list = new Intl.ListFormat('en-US', { type: 'conjunction' })

/**
 * The page's one line: how many figures moved, over which days, and how many have too few samples to say:
 * `1 of 11 figures moved in the 30 days from Aug 28, 2026, against the 30 before · 7 have too few samples`.
 */
export function comparisonLine(report: ComparisonReport): string {
    const moved = ofVerdict(report, 'moved').length
    const thin = ofVerdict(report, 'thin').length
    const so = report.days_after < report.days ? ' so far' : ''
    const days = `in the ${counted(report.days_after, 'day')}${so} from ${dayText(report.at)}`
    const few = thin === 0 ? '' : ` · ${thin} ${thin === 1 ? 'has' : 'have'} too few samples`
    const figures = counted(report.figures.length, 'figure')
    return `${moved === 0 ? 'none' : moved} of ${figures} moved ${days}, against the ${report.days} before${few}`
}

/**
 * How far a figure moved, before to after: a share in points, `+39 pts`; a median in its unit and as a share of what it
 * was, `−$1.72, −58%`. Undefined where either side has too few samples to read one from.
 */
export function differenceText({ metric, before, after }: Pick<Insight, 'metric' | 'before' | 'after'>) {
    const format = CHANGE_IN[metric] ?? pointsChange
    const delta = readoutDelta(after.value, before.value, format)
    if (delta === null) {
        return
    }
    const [was, now] = [before.value ?? 0, after.value ?? 0]
    if (format === pointsChange || delta.direction === 'same' || was === 0) {
        return delta.text
    }
    const share = Math.round((Math.abs(now - was) / was) * 100)
    return `${delta.text}, ${delta.direction === 'up' ? '+' : '−'}${share}%`
}

/** Where a change falls in the days compared: before the day, on it, or after. */
export function sideOf(change: Pick<SetupChange, 'day'>, { at }: Pick<ComparisonReport, 'at'>) {
    return change.day === at ? 'that day' : change.day < at ? 'before' : 'after'
}

/** What a setting changed from and to: `policy.plan went from off to required`. */
export function settingText({ key, before, after }: SettingChange): string {
    if (before === null) {
        return `${key} is new, ${after ?? 'unset'}`
    }
    return after === null ? `${key} is gone, was ${before}` : `${key} went from ${before} to ${after}`
}

/** What a change was, in one sentence, with no period: its first settings, and how many more. */
export function changeText({ kind, settings, digests, model, served, agents }: SetupChange): string {
    if (settings.length > 0) {
        const named = settings.slice(0, SETTINGS_NAMED).map((setting) => settingText(setting))
        const more = settings.length - named.length
        return `${named.join('; ')}${more > 0 ? `; and ${counted(more, 'more setting')}` : ''}`
    }
    const kinds = agents.filter((agent) => agent !== 'overseer')
    const who = [
        ...(agents.length > kinds.length ? ['the overseer'] : []),
        ...(kinds.length > 0 ? [`${list.format(kinds)} runs`] : []),
    ]
    const subject = capital(list.format(who))
    if (kind === 'definitions') {
        const snapshots = digests.length === 1 ? 'a new definitions snapshot' : `${digests.length} new snapshots`
        return `${subject} first loaded ${snapshots}, ${digests.map((digest) => digest.slice(0, 8)).join(', ')}`
    }
    const asked = served ? 'first ran on' : 'first asked for'
    return `${subject} ${asked} ${model ?? 'another model'}`
}

/** Every setting a change names, one a line, for the hover of a sentence that leaves some out; undefined for none. */
export function settingsTip({ settings }: Pick<SetupChange, 'settings'>): string | undefined {
    return settings.length > SETTINGS_NAMED ? settings.map((setting) => settingText(setting)).join('\n') : undefined
}

/** What tells one change from the rest. */
export function changeKey({ kind, at, tick_id, run_id, model, served }: SetupChange): string {
    return [kind, at, tick_id, run_id, model, served].join('|')
}

function capital(words: string): string {
    return words.charAt(0).toUpperCase() + words.slice(1)
}
