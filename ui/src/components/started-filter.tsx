import { useState } from 'react'

import { DateField } from '@/components/input'
import { dayOf, startedInverted, startedRangeOf } from '@/lib/sessions'
import type { StartedRange } from '@/lib/sessions'

// A range as one string, to tell one from another.
function keyOf(range: StartedRange | undefined): string {
    return `${range?.from ?? ''}..${range?.to ?? ''}`
}

/**
 * A list's filter by the day each row started, kept in its page's `?from=` and `?to=` (`range`): two date fields that
 * read as a sentence, `started` a day `to` a day, both days within the range, either left empty for every day before
 * or after. The list narrows as each field comes to hold a day, `onFilter` taking the range, or undefined while
 * neither does. Each field's calendar stops at the other's day; a range typed to end before it starts draws both in
 * the failure color, and the list says why it is empty. Back or a link changing the range shows it here, as a
 * `FilterField` shows its text.
 */
export function StartedFilter({
    range,
    onFilter,
}: {
    /** The page's validated `?from=` and `?to=`. */
    range: StartedRange | undefined
    /** Sets the page's `?from=` and `?to=`. */
    onFilter: (range: StartedRange | undefined) => void
}) {
    const [from, setFrom] = useState(range?.from ?? '')
    const [to, setTo] = useState(range?.to ?? '')
    // What the range was when the control last looked: a change to anything but what the fields hold came from
    // outside them, Back or a link, and shows here. A field may hold a day the page does not keep, a year half typed.
    const key = keyOf(range)
    const [seen, setSeen] = useState(key)
    if (key !== seen) {
        setSeen(key)
        if (key !== keyOf(startedRangeOf(dayOf(from), dayOf(to)))) {
            setFrom(range?.from ?? '')
            setTo(range?.to ?? '')
        }
    }

    function filter(nextFrom: string, nextTo: string) {
        setFrom(nextFrom)
        setTo(nextTo)
        onFilter(startedRangeOf(dayOf(nextFrom), dayOf(nextTo)))
    }

    const invalid = startedInverted({ from: dayOf(from), to: dayOf(to) })
    return (
        <fieldset aria-label="Filter by when it started" className="flex min-w-0 flex-wrap items-center gap-2">
            <span className="font-mono text-xs text-muted-foreground">started</span>
            <DateField
                aria-label="Started on or after"
                value={from}
                max={dayOf(to)}
                invalid={invalid}
                onDay={(day) => filter(day, to)}
                onClear={() => filter('', to)}
                clearLabel="Clear the first day"
                className="w-40"
            />
            <span className="font-mono text-xs text-muted-foreground">to</span>
            <DateField
                aria-label="Started on or before"
                value={to}
                min={dayOf(from)}
                invalid={invalid}
                onDay={(day) => filter(from, day)}
                onClear={() => filter(from, '')}
                clearLabel="Clear the last day"
                className="w-40"
            />
        </fieldset>
    )
}
