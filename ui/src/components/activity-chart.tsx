import { Clipped } from '@/components/tip'
import type { ActivityChartData, ActivityLane } from '@/lib/review-activity'
import { ACTIVITY_SERIES } from '@/lib/review-activity'
import { cn } from '@/lib/utils'

// The grid every row of the chart sits on: a reviewer's name, their days, and their total.
const ROW = 'grid grid-cols-[minmax(4rem,10rem)_minmax(0,1fr)_2.5rem] items-end gap-x-3'

/**
 * Who left what feedback when (ui/DESIGN.md, "The activity chart"): a lane per reviewer over the window's days, each
 * day a bar of what they left on it, stacked by kind in the answer fills, every lane on one scale so a tall bar is a
 * busy day whoever's it is. A lane ends in its reviewer's total, and the days' axis sits under the last. It is for
 * the eye, so it is hidden from a screen reader: the page puts a table of the same numbers under it. `testId`
 * prefixes each part's test id: `reviews-activity-chart`, `reviews-activity-lane`.
 */
export function ActivityChart({ chart, testId }: { chart: ActivityChartData; testId: string }) {
    return (
        <div aria-hidden className="flex flex-col gap-1 px-3" data-testid={`${testId}-chart`}>
            {chart.lanes.map((lane) => (
                <Lane key={lane.key} lane={lane} peak={chart.peak} testId={testId} />
            ))}
            <div className={ROW}>
                <span />
                <div className="flex gap-0.5">
                    {chart.axis.map((day) => (
                        <span key={day.day} className="relative h-4 min-w-0 flex-1">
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
                <span />
            </div>
        </div>
    )
}

/**
 * One reviewer's lane: their name, cut to fit and whole in its tip, a bar a day on the lane's baseline, each as tall
 * as its share of the chart's busiest day and saying its counts on hover, and their window's total.
 */
function Lane({ lane, peak, testId }: { lane: ActivityLane; peak: number; testId: string }) {
    return (
        <div className={ROW} data-testid={`${testId}-lane`}>
            <Clipped text={lane.name} mono className="block pb-0.5 font-mono text-xs text-muted-foreground" />
            <div className="flex h-9 items-end gap-0.5 border-b border-border">
                {lane.cells.map((cell) => (
                    <div
                        key={cell.day}
                        className="flex h-full min-w-0 flex-1 flex-col justify-end rounded-t-xs hover:bg-surface-raised"
                        title={cell.hint}
                        data-testid={`${testId}-cell-${cell.day}`}
                    >
                        {cell.total > 0 && (
                            <span
                                className="mx-auto flex min-h-min w-full max-w-9 shrink-0 flex-col-reverse gap-0.5"
                                style={{ height: `${(cell.total / peak) * 100}%` }}
                            >
                                {ACTIVITY_SERIES.map((series, i) => {
                                    const count = cell.counts[i] ?? 0
                                    return (
                                        count > 0 && (
                                            <span
                                                key={series.key}
                                                className={cn('min-h-0.5 w-full last:rounded-t-xs', series.fill)}
                                                // A share of 100, not of 1, as a day chart's segments are.
                                                style={{ flexGrow: (count / cell.total) * 100, flexBasis: 0 }}
                                                data-testid={`${testId}-segment-${series.key}`}
                                            />
                                        )
                                    )
                                })}
                            </span>
                        )}
                    </div>
                ))}
            </div>
            <span className="pb-0.5 text-right readout text-xs">{lane.total}</span>
        </div>
    )
}
