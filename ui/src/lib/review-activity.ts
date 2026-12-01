// The Reviews page's activity chart: who left what feedback on canopy's PRs on which day, a lane per reviewer. The
// numbers are the server's (`canopy.core.review_report`); this lays them out, for the page, and for the files the
// page saves of them: the chart as a picture, and its rows for a spreadsheet. A reviewer's login is GitHub's text, so
// the picture escapes it and the rows go through `table-export`.

import type { ReviewsActivity, ReviewsDay, ReviewsReport } from '@/api/types'
import { axisNames, axisStep } from '@/lib/chart'
import type { DayChartSeries } from '@/lib/chart'
import type { Clock } from '@/lib/clock'
import { counted } from '@/lib/descriptions'
import { windowName } from '@/lib/report-window'
import { dayLabel, dayName } from '@/lib/spend'
import type { Rows } from '@/lib/table-export'

// What a reviewer did, as the server counts each: a field of a day's activity.
type ActivityKind = 'approved' | 'changes_requested' | 'commented' | 'comments'

/** One series of the activity chart: a kind of feedback, with the noun the hover counts it by. */
export interface ActivitySeries extends DayChartSeries {
    /** What it counts, a field of a day's activity. */
    key: ActivityKind
    /** One of it, as a bar's hover counts them: `approval`. */
    noun: string
    /** Its fill's token, for a saved picture, which reads no class. */
    token: string
}

/**
 * The chart's series, a kind of feedback each, bottom up: approvals, reviews that asked for changes, reviews that only
 * commented, and comments. In the answer fills, where green and red mean what they say.
 */
export const ACTIVITY_SERIES: readonly ActivitySeries[] = [
    {
        key: 'approved',
        label: 'approved',
        noun: 'approval',
        hint: 'Reviews that approved the PR',
        fill: 'bg-answer-pass',
        token: '--answer-pass',
    },
    {
        key: 'changes_requested',
        label: 'asked for changes',
        noun: 'request for changes',
        hint: 'Reviews that asked for changes',
        fill: 'bg-answer-held',
        token: '--answer-held',
    },
    {
        key: 'commented',
        label: 'reviewed with comments',
        noun: 'commenting review',
        hint: 'Reviews that neither approved nor asked for changes',
        fill: 'bg-answer-fixed',
        token: '--answer-fixed',
    },
    {
        key: 'comments',
        label: 'commented',
        noun: 'comment',
        hint: "Comments on a line of the diff or on the PR's conversation, outside a review's verdict",
        fill: 'bg-answer-na',
        token: '--answer-na',
    },
]

/** How many reviewers get a lane of their own, the busiest first; the rest share one. */
export const MAX_LANES = 8

/** One day of a lane: what its reviewer left that day. */
export interface ActivityCell {
    /** The day, as the server names it, `2026-10-07`. */
    day: string
    /** Each series' count, in `ACTIVITY_SERIES`' order. */
    counts: readonly number[]
    /** Their sum. */
    total: number
    /** It on hover: `dana, Oct 7: 1 approval, 2 comments`. */
    hint: string
}

/** A reviewer's lane of the chart: every day of the window, with what they left on each. */
export interface ActivityLane {
    /** Its key among the lanes: the login after `who:`, or `others`. */
    key: string
    /** Who it is: a login, or `3 others` for the lane the quieter reviewers share. */
    name: string
    /** Everything they left in the window. */
    total: number
    /** Every day of the window, oldest first. */
    cells: readonly ActivityCell[]
}

/** The activity chart as drawn: its lanes over the window's days. */
export interface ActivityChartData {
    /** A lane per reviewer, the busiest first, then the others' when there are more than `MAX_LANES`. */
    lanes: readonly ActivityLane[]
    /** Each day of the window, oldest first, with its name on the axis; empty for a day the axis leaves unnamed. */
    axis: readonly { day: string; label: string }[]
    /** The most any lane holds on one day, which fills a lane's height; 0 with no feedback. */
    peak: number
}

/**
 * The window's feedback as lanes: a reviewer each, the one who left the most first, then by login, and past
 * `MAX_LANES` of them the rest together in one, so the chart stays a size the eye can read. Every lane shares one
 * scale, the busiest day of any.
 */
export function activityChart(
    activity: readonly ReviewsActivity[],
    days: readonly ReviewsDay[],
    clock: Clock,
): ActivityChartData {
    const by = new Map<string, ReviewsActivity[]>()
    for (const row of activity) {
        by.set(row.author, [...(by.get(row.author) ?? []), row])
    }
    const ranked = [...by.entries()]
        .map(([author, rows]) => ({ author, rows, total: rows.reduce((sum, row) => sum + activitySum(row), 0) }))
        .toSorted((a, b) => (a.total === b.total ? (a.author < b.author ? -1 : 1) : b.total - a.total))
    const own = ranked.slice(0, MAX_LANES)
    const rest = ranked.slice(MAX_LANES)
    const lanes = own.map(({ author, rows }) => lane(`who:${author}`, author, rows, days, clock))
    if (rest.length > 0) {
        const name = counted(rest.length, 'other')
        lanes.push(
            lane(
                'others',
                name,
                rest.flatMap(({ rows }) => rows),
                days,
                clock,
            ),
        )
    }
    const step = axisStep(days.length, 7)
    return {
        lanes,
        axis: days.map((day, i) => ({
            day: day.day,
            label: axisNames(i, days.length, step) ? dayLabel(day, clock) : '',
        })),
        peak: Math.max(0, ...lanes.flatMap((l) => l.cells.map((cell) => cell.total))),
    }
}

/** Everything a reviewer left on a day: their reviews of each kind and their comments. */
export function activitySum(row: ReviewsActivity): number {
    return ACTIVITY_SERIES.reduce((sum, series) => sum + row[series.key], 0)
}

/**
 * The window's feedback as a spreadsheet's rows, a reviewer's day each, the oldest first, under a header row: the day
 * as the server names it, `2026-10-07`, which a spreadsheet reads as a date, the login, and each kind's count.
 */
export function activityRows(activity: readonly ReviewsActivity[]): Rows {
    return [
        ['day', 'reviewer', ...ACTIVITY_SERIES.map((series) => series.label), 'total'],
        ...activity.map((row) => [
            row.day,
            row.author,
            ...ACTIVITY_SERIES.map((series) => String(row[series.key])),
            String(activitySum(row)),
        ]),
    ]
}

/**
 * What a file of the window's activity is named, without its extension: `canopy-review-activity-2026-10-02-to-
 * 2026-10-08`, by its first and last days.
 */
export function activityFileName(found: Pick<ReviewsReport, 'per_day'>): string {
    const first = found.per_day[0]?.day
    const last = found.per_day.at(-1)?.day
    return ['canopy-review-activity', ...(first === undefined || last === undefined ? [] : [first, 'to', last])].join(
        '-',
    )
}

/** The colors a saved picture of the chart is drawn in, each as CSS a file outside the page reads. */
export interface ActivityColors {
    /** What it is drawn on. */
    surface: string
    /** Its title's and its totals' ink. */
    text: string
    /** Its names', legend's, and axis's ink. */
    muted: string
    /** Each lane's baseline. */
    line: string
    /** Each series' fill, in `ACTIVITY_SERIES`' order. */
    fills: readonly string[]
}

// The saved picture's measures, in its own pixels.
const WIDTH = 960
const PAD = 24
const NAME_WIDTH = 168
const TOTAL_WIDTH = 48
const LANE_HEIGHT = 40
const BAR_ROOM = 30
const BAR_MAX = 36
const HEAD = 84
const AXIS = 28
const NAME_CHARS = 22
const FONT = 'ui-sans-serif, system-ui, sans-serif'
const MONO = 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'

/**
 * The chart as an SVG of its own, to save or to draw as a PNG: `title` over `caption`, the legend, a lane per
 * reviewer with their window's total at its end, and the days' axis, in `colors`. It holds shapes and text alone, no
 * script, link, or image, and every word in it is escaped.
 */
export function activitySvg(
    chart: ActivityChartData,
    { title, caption, colors }: { title: string; caption: string; colors: ActivityColors },
): string {
    const plotLeft = PAD + NAME_WIDTH
    const plotWidth = WIDTH - PAD - TOTAL_WIDTH - plotLeft
    const pitch = plotWidth / Math.max(chart.axis.length, 1)
    const bar = Math.min(BAR_MAX, Math.max(2, pitch - 4))
    const height = HEAD + chart.lanes.length * LANE_HEIGHT + AXIS + PAD
    const center = (i: number) => plotLeft + pitch * (i + 0.5)
    const parts: string[] = [
        `<rect width="${WIDTH}" height="${height}" fill="${colors.surface}"/>`,
        text(PAD, 34, title, { fill: colors.text, size: 16, weight: 600 }),
        text(PAD, 54, caption, { fill: colors.muted, size: 12 }),
    ]
    let x = PAD
    for (const [i, series] of ACTIVITY_SERIES.entries()) {
        parts.push(
            `<rect x="${x}" y="66" width="10" height="10" rx="2" fill="${colors.fills[i] ?? colors.muted}"/>`,
            text(x + 16, 75, series.label, { fill: colors.muted, size: 12 }),
        )
        // The interface's face is about 6.5px a character at 12px: room for the name and a gap.
        x += 16 + series.label.length * 6.5 + 20
    }
    for (const [row, found] of chart.lanes.entries()) {
        const base = HEAD + (row + 1) * LANE_HEIGHT - 6
        parts.push(
            text(PAD, base - 4, clipped(found.name), { fill: colors.muted, size: 12, family: MONO }),
            line(plotLeft, base + 0.5, plotLeft + plotWidth, colors.line),
            text(WIDTH - PAD, base - 4, String(found.total), {
                fill: colors.text,
                size: 12,
                family: MONO,
                anchor: 'end',
            }),
        )
        for (const [i, cell] of found.cells.entries()) {
            let top = base
            for (const [s, count] of cell.counts.entries()) {
                if (count > 0) {
                    // A sliver still shows, and segments sit a pixel apart.
                    const tall = Math.max(2, (count / chart.peak) * BAR_ROOM - 1)
                    top -= tall + 1
                    parts.push(
                        `<rect x="${round(center(i) - bar / 2)}" y="${round(top)}" width="${round(bar)}" ` +
                            `height="${round(tall)}" fill="${colors.fills[s] ?? colors.muted}"/>`,
                    )
                }
            }
        }
    }
    const axisY = HEAD + chart.lanes.length * LANE_HEIGHT + 14
    for (const [i, day] of chart.axis.entries()) {
        if (day.label !== '') {
            parts.push(
                text(center(i), axisY, day.label, { fill: colors.muted, size: 11, family: MONO, anchor: 'middle' }),
            )
        }
    }
    return (
        `<svg xmlns="http://www.w3.org/2000/svg" width="${WIDTH}" height="${height}" ` +
        `viewBox="0 0 ${WIDTH} ${height}" role="img" aria-label="${escaped(title)}">${parts.join('')}</svg>`
    )
}

// A reviewer's lane: each day of the window with what `rows`, theirs, hold of it.
function lane(
    key: string,
    name: string,
    rows: readonly ReviewsActivity[],
    days: readonly ReviewsDay[],
    clock: Clock,
): ActivityLane {
    const cells = days.map((day): ActivityCell => {
        const counts = ACTIVITY_SERIES.map((series) =>
            rows.filter((row) => row.day === day.day).reduce((sum, row) => sum + row[series.key], 0),
        )
        const total = counts.reduce((sum, n) => sum + n, 0)
        const said = ACTIVITY_SERIES.flatMap((series, i) => {
            const n = counts[i] ?? 0
            return n > 0 ? [counted(n, series.noun)] : []
        })
        const what = total === 0 ? 'nothing' : said.join(', ')
        return { day: day.day, counts, total, hint: `${name}, ${dayName(day, clock)}: ${what}` }
    })
    return { key, name, total: cells.reduce((sum, cell) => sum + cell.total, 0), cells }
}

/** What a saved picture says under its title: `7 days to Oct 8 · 12 reviews and comments from 3 reviewers`. */
export function activityCaption(found: Pick<ReviewsReport, 'days' | 'per_day' | 'activity'>, clock: Clock): string {
    const last = found.per_day.at(-1)
    const span = last === undefined ? windowName(found) : `${windowName(found)} to ${dayName(last, clock)}`
    const left = found.activity.reduce((sum, row) => sum + activitySum(row), 0)
    const people = new Set(found.activity.map((row) => row.author)).size
    const what = left === 1 ? '1 review or comment' : `${left} reviews and comments`
    return `${span} · ${what} from ${counted(people, 'reviewer')}`
}

// A line of the picture's text at a point, escaped.
function text(
    x: number,
    y: number,
    words: string,
    {
        fill,
        size,
        weight = 400,
        family = FONT,
        anchor = 'start',
    }: { fill: string; size: number; weight?: number; family?: string; anchor?: 'start' | 'middle' | 'end' },
): string {
    return (
        `<text x="${round(x)}" y="${round(y)}" fill="${fill}" font-family="${family}" font-size="${size}" ` +
        `font-weight="${weight}" text-anchor="${anchor}">${escaped(words)}</text>`
    )
}

// A hairline across the plot.
function line(x1: number, y: number, x2: number, stroke: string): string {
    return `<line x1="${round(x1)}" y1="${y}" x2="${round(x2)}" y2="${y}" stroke="${stroke}" stroke-width="1"/>`
}

// A name cut to the room the picture has for it, which measures no text.
function clipped(name: string): string {
    return name.length > NAME_CHARS ? `${name.slice(0, NAME_CHARS - 1)}…` : name
}

// A measure to a tenth of a pixel, so the file is not a wall of digits.
function round(n: number): number {
    return Math.round(n * 10) / 10
}

// `words` as XML text or an attribute's value, which writes no element.
function escaped(words: string): string {
    return words
        .replaceAll('&', '&amp;')
        .replaceAll('<', '&lt;')
        .replaceAll('>', '&gt;')
        .replaceAll('"', '&quot;')
        .replaceAll("'", '&apos;')
}
