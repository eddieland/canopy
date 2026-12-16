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
 * commented, and comments. In the feedback fills, hues off the status colors, since a review that asks for changes
 * is a review working, and a comment in the neutral.
 */
export const ACTIVITY_SERIES: readonly ActivitySeries[] = [
    {
        key: 'approved',
        label: 'approved',
        noun: 'approval',
        hint: 'Reviews that approved the PR',
        fill: 'bg-feedback-approved',
        token: '--feedback-approved',
    },
    {
        key: 'changes_requested',
        label: 'asked for changes',
        noun: 'request for changes',
        hint: 'Reviews that asked for changes',
        fill: 'bg-feedback-changes',
        token: '--feedback-changes',
    },
    {
        key: 'commented',
        label: 'reviewed with comments',
        noun: 'commenting review',
        hint: 'Reviews that neither approved nor asked for changes',
        fill: 'bg-feedback-reviewed',
        token: '--feedback-reviewed',
    },
    {
        key: 'comments',
        label: 'commented',
        noun: 'comment',
        hint: "Comments on a line of the diff or on the PR's conversation, outside a review's verdict",
        fill: 'bg-check-other',
        token: '--check-other',
    },
]

/** How many reviewers get a lane of their own, the busiest first; one more gets one too, never `1 other`. */
export const MAX_LANES = 8

// A day so far over the rest sets the scale aside: one at least twice the 95th percentile of the days with feedback,
// and past what a lane has room to draw a unit of.
const OUTLIER_TIMES = 2
const OUTLIER_FLOOR = 8
const TYPICAL = 0.95

/** One day of a lane: what its reviewer left that day. */
export interface ActivityCell {
    /** The day, as the server names it, `2026-10-07`. */
    day: string
    /** Each series' count, in `ACTIVITY_SERIES`' order. */
    counts: readonly number[]
    /** Their sum. */
    total: number
    /** Its bar's height as a share of the lane's room, 0 to 1: its sum against the chart's top, full when over it. */
    share: number
    /** Whether its sum is over the chart's top, so its bar is drawn broken, with its sum over it. */
    over: boolean
    /** Its sum as said over its bar, where the chart says one: on a day over the top, and on the tallest under it. */
    readout: string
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
    /** A lane per reviewer, the busiest first, then the others' when more than one is past `MAX_LANES`. */
    lanes: readonly ActivityLane[]
    /** Each day of the window, oldest first, with its name on the axis; empty for a day the axis leaves unnamed. */
    axis: readonly { day: string; label: string }[]
    /** What fills a lane's height: the most any lane holds on one day, or less where a day is far over the rest. */
    top: number
}

/**
 * The window's feedback as lanes: a reviewer each, the one who left the most first, then by login, and past
 * `MAX_LANES` of them the rest together in one, so the chart stays a size the eye can read. Every lane shares one
 * scale, the busiest day of any; a day far over the rest is drawn broken at the top with its sum, so it does not
 * flatten every other day to a sliver.
 */
export function activityChart(
    activity: readonly ReviewsActivity[],
    days: readonly ReviewsDay[],
    clock: Clock,
): ActivityChartData {
    const by = new Map<string, ReviewsActivity[]>()
    for (const row of activity) {
        const theirs = by.get(row.author)
        if (theirs === undefined) {
            by.set(row.author, [row])
        } else {
            theirs.push(row)
        }
    }
    const ranked = [...by.entries()]
        .map(([author, rows]) => ({ author, rows, total: rows.reduce((sum, row) => sum + activitySum(row), 0) }))
        .toSorted((a, b) => (a.total === b.total ? (a.author < b.author ? -1 : 1) : b.total - a.total))
    // One reviewer past the lanes keeps their name: a lane called `1 other` would hide it to save nothing.
    const kept = ranked.length === MAX_LANES + 1 ? ranked.length : MAX_LANES
    const rest = ranked.slice(kept)
    const drawn = ranked.slice(0, kept).map(({ author, rows }) => ({ key: `who:${author}`, name: author, rows }))
    if (rest.length > 0) {
        drawn.push({ key: 'others', name: counted(rest.length, 'other'), rows: rest.flatMap(({ rows }) => rows) })
    }
    const sums = drawn.map(({ rows }) => days.map((day) => daySum(rows, day.day)))
    const top = activityTop(sums.flat())
    // The tallest day under the top says its sum, the latest of any equal, so the scale reads without a hover.
    const tallest = Math.max(0, ...sums.flat().filter((sum) => sum <= top))
    const named = sums.flat().lastIndexOf(tallest)
    const step = axisStep(days.length, 7)
    return {
        lanes: drawn.map(({ key, name, rows }, row) =>
            lane(key, name, rows, days, clock, { top, named: tallest === 0 ? -1 : named - row * days.length }),
        ),
        axis: days.map((day, i) => ({
            day: day.day,
            label: axisNames(i, days.length, step) ? dayLabel(day, clock) : '',
        })),
        top,
    }
}

/**
 * What fills a lane's height, from each day's sum: the largest, or, where that is far over the rest (twice the 95th
 * percentile of the days with feedback, and more than a lane can draw a unit of), that percentile; 0 with no feedback.
 */
export function activityTop(sums: readonly number[]): number {
    const left = sums.filter((sum) => sum > 0).toSorted((a, b) => a - b)
    const peak = left.at(-1) ?? 0
    const typical = left[Math.floor(TYPICAL * (left.length - 1))] ?? 0
    return peak > OUTLIER_FLOOR && peak >= OUTLIER_TIMES * typical ? typical : peak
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

// The saved picture's measures, in its own pixels: the page's chart, a lane's name over its days.
const WIDTH = 960
const PAD = 24
// The plot's inset from the picture's padding, and a day's widest bar and the gap to the next, as the page's are.
const INSET = 12
const BAR_MAX = 48
const BAR_GAP = 4
// A lane: its name's line, the room its bars and the sum over the tallest have, and the gap to the next lane.
const NAME_LINE = 18
const BAR_ROOM = 30
const READOUT_ROOM = 14
const LANE_GAP = 14
const LANE_HEIGHT = NAME_LINE + READOUT_ROOM + BAR_ROOM + LANE_GAP
// The least a segment is drawn, so a count of one still shows, and the gap between two.
const SEGMENT_MIN = 3
const SEGMENT_GAP = 1
const CORNER = 2
const HEAD = 92
const AXIS = 22
const NAME_CHARS = 60
const FONT = 'ui-sans-serif, system-ui, sans-serif'
const MONO = 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'
// A monospace character's width, as a share of its size.
const MONO_WIDTH = 0.61

/**
 * The chart as an SVG of its own, to save or to draw as a PNG: `title` over `caption`, the legend, a lane per
 * reviewer, their name and window's total over their days, and the days' axis, in `colors`, laid out as the page lays
 * it. It holds shapes and text alone, no script, link, or image, and every word in it is escaped.
 */
export function activitySvg(
    chart: ActivityChartData,
    { title, caption, colors }: { title: string; caption: string; colors: ActivityColors },
): string {
    const days = Math.max(chart.axis.length, 1)
    const room = WIDTH - 2 * (PAD + INSET)
    const pitch = Math.min(BAR_MAX + BAR_GAP, room / days)
    const bar = Math.max(2, pitch - BAR_GAP)
    const left = PAD + INSET + (room - pitch * days) / 2
    const center = (i: number) => left + pitch * (i + 0.5)
    const height = HEAD + chart.lanes.length * LANE_HEIGHT + AXIS + PAD
    const parts: string[] = [
        `<rect width="${WIDTH}" height="${height}" fill="${colors.surface}"/>`,
        text(PAD, 34, title, { fill: colors.text, size: 16, weight: 600 }),
        text(PAD, 54, caption, { fill: colors.muted, size: 12 }),
    ]
    let x = PAD
    for (const [i, series] of ACTIVITY_SERIES.entries()) {
        parts.push(
            `<rect x="${round(x)}" y="68" width="10" height="10" rx="2" fill="${colors.fills[i] ?? colors.muted}"/>`,
            text(x + 16, 77, series.label, { fill: colors.muted, size: 12 }),
        )
        x += 16 + sansWidth(series.label, 12) + 20
    }
    for (const [row, found] of chart.lanes.entries()) {
        const head = HEAD + row * LANE_HEIGHT
        const base = head + NAME_LINE + READOUT_ROOM + BAR_ROOM
        parts.push(
            text(PAD, head + 12, clipped(found.name), { fill: colors.text, size: 12, family: MONO }),
            text(WIDTH - PAD, head + 12, `${found.total} total`, {
                fill: colors.muted,
                size: 12,
                family: MONO,
                anchor: 'end',
            }),
            line(PAD + INSET, base + 0.5, WIDTH - PAD - INSET, colors.line),
        )
        for (const [i, cell] of found.cells.entries()) {
            parts.push(...cellBar(cell, center(i) - bar / 2, base, bar, colors))
        }
    }
    const axisY = HEAD + chart.lanes.length * LANE_HEIGHT - LANE_GAP + 16
    for (const [i, day] of chart.axis.entries()) {
        if (day.label !== '') {
            // A name stays inside the picture's padding, where the first or the last day's would hang over it.
            const half = (day.label.length * 11 * MONO_WIDTH) / 2
            const at = Math.min(WIDTH - PAD - half, Math.max(PAD + half, center(i)))
            parts.push(text(at, axisY, day.label, { fill: colors.muted, size: 11, family: MONO, anchor: 'middle' }))
        }
    }
    return (
        `<svg xmlns="http://www.w3.org/2000/svg" width="${WIDTH}" height="${height}" ` +
        `viewBox="0 0 ${WIDTH} ${height}" role="img" aria-label="${escaped(title)}">${parts.join('')}</svg>`
    )
}

// A day's bar on its lane's baseline, `base`: its segments bottom up, the top one's corners rounded, never taller in
// all than the lane's room; broken near its top where the day is over the chart's, and its sum over it where it says
// one.
function cellBar(cell: ActivityCell, x: number, base: number, width: number, colors: ActivityColors): string[] {
    const drawn = cell.counts.flatMap((count, s) =>
        count > 0 ? [{ count, fill: colors.fills[s] ?? colors.muted }] : [],
    )
    if (drawn.length === 0) {
        return []
    }
    const gaps = (drawn.length - 1) * SEGMENT_GAP
    const whole = Math.max(cell.share * BAR_ROOM, drawn.length * SEGMENT_MIN + gaps)
    const heights = drawn.map(({ count }) => Math.max(SEGMENT_MIN, (count / cell.total) * (whole - gaps)))
    // The slivers' floor comes out of the tallest segment, so the bar keeps its height.
    const excess = heights.reduce((sum, h) => sum + h, 0) + gaps - whole
    const tallest = heights.indexOf(Math.max(...heights))
    heights[tallest] = Math.max(SEGMENT_MIN, (heights[tallest] ?? 0) - excess)
    const parts: string[] = []
    let top = base
    for (const [i, segment] of drawn.entries()) {
        const tall = heights[i] ?? 0
        top -= tall
        const square =
            `<rect x="${round(x)}" y="${round(top)}" width="${round(width)}" height="${round(tall)}" ` +
            `fill="${segment.fill}"/>`
        parts.push(i === drawn.length - 1 ? roundedTop(x, top, width, tall, segment.fill) : square)
        top -= SEGMENT_GAP
    }
    top += SEGMENT_GAP
    if (cell.over) {
        parts.push(
            `<line x1="${round(x - 1)}" y1="${round(top + 9)}" x2="${round(x + width + 1)}" y2="${round(top + 5)}" ` +
                `stroke="${colors.surface}" stroke-width="2"/>`,
        )
    }
    if (cell.readout !== '') {
        parts.push(
            text(x + width / 2, top - 4, cell.readout, {
                fill: colors.text,
                size: 10,
                family: MONO,
                anchor: 'middle',
            }),
        )
    }
    return parts
}

// A segment whose top corners are rounded, as the top of a bar is.
function roundedTop(x: number, y: number, width: number, tall: number, fill: string): string {
    const r = Math.min(CORNER, tall, width / 2)
    const [l, t, right, b] = [round(x), round(y), round(x + width), round(y + tall)]
    return (
        `<path d="M${l},${b}V${round(y + r)}Q${l},${t} ${round(x + r)},${t}H${round(x + width - r)}` +
        `Q${right},${t} ${right},${round(y + r)}V${b}Z" fill="${fill}"/>`
    )
}

// About how wide `words` are in the interface's face at `size`, which the picture cannot measure: narrow letters a
// third of an em, wide ones most of one, the rest about half.
function sansWidth(words: string, size: number): number {
    let ems = 0
    for (const char of words) {
        ems += /[fijlrt .,']/u.test(char) ? 0.32 : /[mw]/u.test(char) ? 0.85 : 0.56
    }
    return ems * size
}

// A reviewer's lane: each day of the window with what `rows`, theirs, hold of it, against the chart's `top`; `named`
// is the day of it that says its sum as the tallest under the top, -1 or past its days for none.
function lane(
    key: string,
    name: string,
    rows: readonly ReviewsActivity[],
    days: readonly ReviewsDay[],
    clock: Clock,
    { top, named }: { top: number; named: number },
): ActivityLane {
    const cells = days.map((day, i): ActivityCell => {
        const counts = ACTIVITY_SERIES.map((series) =>
            rows.filter((row) => row.day === day.day).reduce((sum, row) => sum + row[series.key], 0),
        )
        const total = counts.reduce((sum, n) => sum + n, 0)
        const said = ACTIVITY_SERIES.flatMap((series, s) => {
            const n = counts[s] ?? 0
            return n > 0 ? [counted(n, series.noun)] : []
        })
        const what = total === 0 ? 'nothing' : said.join(', ')
        const over = total > top
        return {
            day: day.day,
            counts,
            total,
            share: top === 0 ? 0 : Math.min(total, top) / top,
            over,
            readout: over || i === named ? String(total) : '',
            hint: `${name}, ${dayName(day, clock)}: ${what}`,
        }
    })
    return { key, name, total: cells.reduce((sum, cell) => sum + cell.total, 0), cells }
}

// Everything `rows` hold of a day.
function daySum(rows: readonly ReviewsActivity[], day: string): number {
    return rows.filter((row) => row.day === day).reduce((sum, row) => sum + activitySum(row), 0)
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
