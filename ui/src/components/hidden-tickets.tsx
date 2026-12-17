import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronDown, Eye } from 'lucide-react'

import { hideTicket, refreshHidden } from '@/api/mutations'
import { hiddenTicketsQuery } from '@/api/queries'
import type { Hid, HiddenTicket } from '@/api/types'
import { Notice } from '@/components/notice'
import { TicketLink } from '@/components/ticket-link'
import { TicketTitle } from '@/components/ticket-title'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { useClock } from '@/lib/clock'
import { counted } from '@/lib/descriptions'
import { stamp } from '@/lib/time'

/**
 * The tickets hidden from the attention list, so a hidden ticket is never mistaken for a quiet one: a muted line per
 * ticket, saying until when, with the button that lists it again, as `canopy hide KEY --undo` does. Nothing while none
 * is hidden. The page shows it in the list's place when hides leave the list empty.
 */
export function HiddenTickets() {
    const hidden = useQuery(hiddenTicketsQuery).data
    if (hidden === undefined || hidden.length === 0) {
        return null
    }
    return (
        <section className="text-sm text-muted-foreground" aria-label="Hidden tickets">
            <HiddenList hidden={hidden} />
        </section>
    )
}

/**
 * How many tickets are hidden from the attention list, in the list's header: a button that opens them (`HiddenTickets`)
 * over the page, so the list keeps its height when a hide is made or lapses. Nothing while none is hidden.
 */
export function HiddenTicketsCount() {
    const hidden = useQuery(hiddenTicketsQuery).data
    if (hidden === undefined || hidden.length === 0) {
        return null
    }
    return (
        <Popover>
            <PopoverTrigger asChild>
                <Button
                    variant="ghost"
                    size="xs"
                    className="-my-1 text-muted-foreground"
                    title="The tickets you hid from this list"
                    data-testid="attention-hidden"
                >
                    {hidden.length} hidden
                    <ChevronDown aria-hidden />
                </Button>
            </PopoverTrigger>
            <PopoverContent align="end" className="w-[min(32rem,90vw)] text-sm" aria-label="Hidden tickets">
                <HiddenList hidden={hidden} />
            </PopoverContent>
        </Popover>
    )
}

function HiddenList({ hidden }: { hidden: HiddenTicket[] }) {
    const client = useQueryClient()
    const clock = useClock()
    const unhide = useMutation({
        mutationFn: (key: string) => hideTicket(key, null, true),
        onSuccess: (hid: Hid) => refreshHidden(client, hid),
    })
    return (
        <div className="flex flex-col gap-1">
            <p>{counted(hidden.length, 'ticket')} hidden from this list. The loop works each as before.</p>
            <ul className="flex flex-col gap-1">
                {hidden.map((h) => (
                    <li key={h.ticket_key} className="flex flex-wrap items-center gap-2">
                        <TicketLink ticketKey={h.ticket_key} className="shrink-0" />
                        <TicketTitle title={h.ticket_title} />
                        <span>{h.until === null ? 'until you list it again' : `until ${stamp(h.until, clock)}`}</span>
                        <Button
                            variant="ghost"
                            size="xs"
                            className="-my-1"
                            title={`List ${h.ticket_key}'s items again`}
                            aria-label={`List ${h.ticket_key} again`}
                            disabled={unhide.isPending}
                            onClick={() => unhide.mutate(h.ticket_key)}
                        >
                            <Eye />
                            list again
                        </Button>
                    </li>
                ))}
            </ul>
            <Notice error={unhide.error} />
        </div>
    )
}
