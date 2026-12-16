import type { ActivityCell, ActivityChartData, ActivityLane } from '@/lib/review-activity'
import { ACTIVITY_SERIES } from '@/lib/review-activity'
import { cn } from '@/lib/utils'

/**
 * Who left what feedback when (ui/DESIGN.md, "The activity chart"): a lane per reviewer, their name and window's
 * total over a row of the window's days, each day a bar of what they left on it, stacked by kind in the feedback
 * fills. A lane's days are a day chart's, as wide and as centered, so a day here sits under the same day of the chart
 * above. Every lane is on one scale, and the tallest bar says its sum, as a day chart's peak does; a day far over the
 * rest is drawn to the top, broken, with its sum. The days' axis sits under the last lane. It is for the eye, so it is
 * hidden from a screen reader and holds nothing the keyboard stops on: the page puts a table of the same numbers under
 * it. `testId` prefixes each part's test id: `reviews-activity-chart`, `reviews-activity-lane`.
 */
export function ActivityChart({ chart, testId }: { chart: ActivityChartData; testId: string }) {
    return (
        <div aria-hidden className="flex flex-col gap-3" data-testid={`${testId}-chart`}>
            {chart.lanes.map((lane) => (
                <Lane key={lane.key} lane={lane} testId={testId} />
            ))}
            <div className="-mt-2 flex justify-center gap-1 px-3">
                {chart.axis.map((day) => (
                    <span key={day.day} className="relative h-4 max-w-12 min-w-0 flex-1">
                        {day.label !== '' && (
                            <span
                                className={cn(
                                    'absolute left-1/2 -translate-x-1/2 readout',
                                    'text-2xs whitespace-nowrap text-muted-foreground',
                                )}
                            >
                                {day.label}
                            </span>
                        )}
                    </span>
                ))}
            </div>
        </div>
    )
}

/**
 * One reviewer's lane: their name, cut to fit and whole on hover, with their window's total at the line's end, over
 * a bar a day on the lane's baseline, a hairline.
 */
function Lane({ lane, testId }: { lane: ActivityLane; testId: string }) {
    return (
        <div className="flex flex-col gap-0.5" data-testid={`${testId}-lane`}>
            <div className="flex items-baseline justify-between gap-3 text-xs">
                <span className="min-w-0 truncate font-mono" title={lane.name}>
                    {lane.name}
                </span>
                <span className="shrink-0 readout text-muted-foreground">{lane.total} total</span>
            </div>
            <div className="border-b border-border px-3">
                <div className="flex h-11 items-end justify-center gap-1">
                    {lane.cells.map((cell) => (
                        <Cell key={cell.day} cell={cell} testId={testId} />
                    ))}
                </div>
            </div>
        </div>
    )
}

/**
 * One day of a lane: its bar, as tall as its share of the room under a readout's line, its segments bottom up, each a
 * count's share and 4px at least, so one comment still shows; its sum over it where the chart says one, and a notch
 * near its top where the day is over the chart's top. A day of nothing draws nothing and answers no hover.
 */
function Cell({ cell, testId }: { cell: ActivityCell; testId: string }) {
    if (cell.total === 0) {
        return <div className="max-w-12 min-w-0 flex-1" title={cell.hint} data-testid={`${testId}-cell-${cell.day}`} />
    }
    return (
        <div
            className={cn(
                'group/cell flex h-full max-w-12 min-w-0 flex-1 flex-col items-center justify-end',
                'rounded-t-xs hover:bg-surface-raised',
            )}
            title={cell.hint}
            data-over={cell.over || undefined}
            data-testid={`${testId}-cell-${cell.day}`}
        >
            {cell.readout !== '' && (
                <span className="pb-0.5 readout text-2xs whitespace-nowrap" data-testid={`${testId}-readout`}>
                    {cell.readout}
                </span>
            )}
            <span
                className="relative flex min-h-min w-full shrink-0 flex-col-reverse gap-0.5"
                // The room a bar has is the lane's height less the line its sum sits on.
                style={{ height: `calc((100% - 0.875rem) * ${cell.share})` }}
            >
                {ACTIVITY_SERIES.map((series, i) => {
                    const count = cell.counts[i] ?? 0
                    return (
                        count > 0 && (
                            <span
                                key={series.key}
                                className={cn('min-h-1 w-full last:rounded-t-xs', series.fill)}
                                // A share of 100, not of 1, as a day chart's segments are.
                                style={{ flexGrow: (count / cell.total) * 100, flexBasis: 0 }}
                                data-testid={`${testId}-segment-${series.key}`}
                            />
                        )
                    )
                })}
                {cell.over && (
                    <span
                        className={cn(
                            'absolute -inset-x-px top-1.5 h-0.5 -skew-y-12',
                            'bg-surface group-hover/cell:bg-surface-raised',
                        )}
                        data-testid={`${testId}-break`}
                    />
                )}
            </span>
        </div>
    )
}
