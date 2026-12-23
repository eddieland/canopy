import { useQuery } from '@tanstack/react-query'
import type { UseQueryResult } from '@tanstack/react-query'

import { attentionQuery, epicsQuery, hiddenTicketsQuery, tasksQuery, ticketsQuery } from '@/api/queries'
import { useNow } from '@/lib/time'
import { useOpenedFailures, workRows } from '@/lib/work'
import type { WorkRow } from '@/lib/work'

const MINUTE_MS = 60_000

/** The Work page's rows, and what they still wait on. */
export interface Work {
    /** Every row, in the page's order; undefined until every list it is made from has arrived. */
    rows: WorkRow[] | undefined
    /** The first list not here yet, for the page to say why; the tickets' once all are. */
    waiting: UseQueryResult
}

/** Every ticket, task, and epic as the Work page lists them (`workRows`), live, for the page and the nav's count. */
export function useWork(): Work {
    const tickets = useQuery(ticketsQuery)
    const tasks = useQuery(tasksQuery)
    const epics = useQuery(epicsQuery)
    const attention = useQuery(attentionQuery)
    const opened = useOpenedFailures()
    const hidden = useQuery(hiddenTicketsQuery).data
    // Compared only with a week, so to the minute: the nav is on every page, and need not sort the rows each second.
    const now = Math.floor(useNow() / MINUTE_MS) * MINUTE_MS
    const waiting = [tickets, tasks, epics, attention].find((query) => query.data === undefined) ?? tickets
    if (
        tickets.data === undefined ||
        tasks.data === undefined ||
        epics.data === undefined ||
        attention.data === undefined
    ) {
        return { rows: undefined, waiting }
    }
    const lists = {
        tickets: tickets.data,
        tasks: tasks.data,
        epics: epics.data,
        attention: attention.data,
        hidden: new Set(hidden?.map((ticket) => ticket.ticket_key)),
    }
    return { rows: workRows(lists, opened, now), waiting }
}
