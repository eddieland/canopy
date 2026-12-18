import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ChevronDown, EyeOff } from 'lucide-react'

import { hideTicket, refreshHidden } from '@/api/mutations'
import type { Hid } from '@/api/types'
import { Notice } from '@/components/notice'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { useToast } from '@/hooks/use-toast'
import { useClock } from '@/lib/clock'
import { hidText } from '@/lib/outcomes'
import { stamp } from '@/lib/time'

/**
 * How long a ticket may be hidden from the attention list, in the order its menu lists them: each choice's words, and
 * its minutes, null for a hide that holds until it is taken back.
 */
const HIDE_CHOICES: readonly { label: string; minutes: number | null }[] = [
    { label: 'for an hour', minutes: 60 },
    { label: 'for a day', minutes: 24 * 60 },
    { label: 'for a week', minutes: 7 * 24 * 60 },
    { label: 'until I list it again', minutes: null },
]

/**
 * `canopy hide KEY` on an attention item's ticket (DESIGN §14): `button` opens a menu of how long (`HIDE_CHOICES`),
 * and picking one takes every item of the ticket off the list and out of notifications until then; a toast says what
 * it did, since the item it sat on leaves with the rest. `notice` says why a hide was refused, and is nothing before
 * one. The button sits in the item's head line, the notice under it. Both are nothing for an item about no ticket,
 * `ticketKey` null, which nothing hides.
 */
export function useHideTicket(ticketKey: string | null) {
    const client = useQueryClient()
    const toast = useToast()
    const clock = useClock()
    const hide = useMutation({
        mutationFn: (minutes: number | null) => hideTicket(ticketKey ?? '', minutes, false),
        onSuccess: (hid: Hid) => {
            const until = hid.hidden.find((h) => h.ticket_key === ticketKey)?.until ?? null
            toast({ title: hidText(ticketKey ?? '', until === null ? null : stamp(until, clock)), tone: 'done' })
            void refreshHidden(client, hid)
        },
    })
    if (ticketKey === null) {
        return { button: null, notice: null }
    }
    const button = (
        <DropdownMenu>
            <DropdownMenuTrigger asChild>
                <Button
                    variant="ghost"
                    size="xs"
                    // Negative margins keep the head line as tall as it is without the button.
                    className="-my-1 text-muted-foreground"
                    title={`Take ${ticketKey} off this list and out of notifications. The loop works it as before`}
                    disabled={hide.isPending}
                    data-testid={`hide-${ticketKey}`}
                >
                    <EyeOff />
                    hide
                    <ChevronDown aria-hidden />
                </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="min-w-48">
                {HIDE_CHOICES.map(({ label, minutes }) => (
                    <DropdownMenuItem key={label} onSelect={() => hide.mutate(minutes)}>
                        {label}
                    </DropdownMenuItem>
                ))}
            </DropdownMenuContent>
        </DropdownMenu>
    )
    const notice = <Notice error={hide.error} />
    return { button, notice }
}
