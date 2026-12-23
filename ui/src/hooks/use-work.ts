import { useQuery } from '@tanstack/react-query'
import type { UseQueryResult } from '@tanstack/react-query'

import { attentionQuery, epicsQuery, tasksQuery, ticketsQuery } from '@/api/queries'
import { useNow } from '@/lib/time'
import { useOpenedFailures, workRows } from '@/lib/work'
import type { WorkRow } from '@/lib/work'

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
    const now = useNow()
    const waiting = [tickets, tasks, epics, attention].find((query) => query.data === undefined) ?? tickets
    if (
        tickets.data === undefined ||
        tasks.data === undefined ||
        epics.data === undefined ||
        attention.data === undefined
    ) {
        return { rows: undefined, waiting }
    }
    const lists = { tickets: tickets.data, tasks: tasks.data, epics: epics.data, attention: attention.data }
    return { rows: workRows(lists, opened, now), waiting }
}
