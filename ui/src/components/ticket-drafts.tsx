import { useQueryClient } from '@tanstack/react-query'
import { MessageSquareReply, X } from 'lucide-react'
import { useState } from 'react'

import { refreshTicketDrafts } from '@/api/mutations'
import type { Draft } from '@/api/types'
import { Disclosure } from '@/components/disclosure'
import { DraftCard } from '@/components/review-threads'
import { Chip } from '@/components/status'
import { Tip } from '@/components/tip'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent } from '@/components/ui/collapsible'
import { Sheet, SheetClose, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from '@/components/ui/sheet'
import { awaits, draftsText, settled, settledText } from '@/lib/drafts'
import { cn } from '@/lib/utils'

/**
 * A ticket's own drafts on its page (DESIGN §29), the comments its runs would have posted on it: a chip beside the
 * title, which opens them in a sheet from the window's right edge, over the page and as tall as the window. The chip
 * counts those that wait on the operator, in `status-blocked`, or while none waits, every draft, plain. Nothing when it
 * has none, which is every ticket until a `tracker` source has a post command.
 */
export function TicketDraftsSheet({ ticketKey, drafts }: { ticketKey: string; drafts: Draft[] }) {
    if (drafts.length === 0) {
        return null
    }
    const waits = drafts.filter((d) => awaits(d)).length
    const said =
        waits === 0
            ? `${draftsText(drafts.length)} for the ticket, none waiting on you`
            : `${draftsText(waits)} for the ticket ${waits === 1 ? 'waits' : 'wait'} on you to send`
    return (
        <Sheet>
            <Tip fact={said}>
                <SheetTrigger asChild>
                    <button
                        type="button"
                        className="inline-flex shrink-0 rounded-sm hover:brightness-110"
                        data-testid="ticket-drafts-chip"
                    >
                        <Chip tone={waits === 0 ? 'plain' : 'blocked'}>
                            <MessageSquareReply className="size-3" aria-hidden />
                            {draftsText(waits === 0 ? drafts.length : waits)}
                        </Chip>
                    </button>
                </SheetTrigger>
            </Tip>
            <SheetContent side="right" className="w-11/12 max-w-2xl">
                <div className="flex items-center justify-between gap-3 border-b bg-surface-raised/50 py-1 pr-1.5 pl-3">
                    <SheetTitle className="panel-label font-medium text-foreground">Drafts</SheetTitle>
                    <SheetClose asChild>
                        <Button variant="ghost" size="icon-sm" aria-label="Close">
                            <X aria-hidden />
                        </Button>
                    </SheetClose>
                </div>
                <SheetDescription className="px-3 pt-3 text-sm text-muted-foreground">
                    What runs on {ticketKey} would have posted on its issue, for you to send, edit, or drop.
                </SheetDescription>
                <div className="min-h-0 flex-1 overflow-y-auto">
                    <TicketDrafts ticketKey={ticketKey} drafts={drafts} />
                </div>
            </SheetContent>
        </Sheet>
    )
}

/**
 * A ticket's own drafts as their cards, each with the issue it goes to and its verbs, as a PR's are on its threads:
 * on its page's sheet, an attention item's detail, and the drafts page. Those sent, dropped, or replaced fold under the
 * rest, `Show 1 dropped`, so what still needs the operator is most of what shows. Which fold is settled once, as the
 * list is first drawn: one the operator drops or sends meanwhile keeps its place, its Undo, and the line saying what
 * the verb did. Nothing when it has none.
 */
export function TicketDrafts({
    ticketKey,
    drafts,
    className,
}: {
    ticketKey: string
    drafts: Draft[]
    className?: string
}) {
    const client = useQueryClient()
    const [folded] = useState(() => new Set(drafts.filter((d) => settled(d)).map((d) => draftKey(d))))
    const [open, setOpen] = useState(false)
    if (drafts.length === 0) {
        return null
    }
    const changed = () => void refreshTicketDrafts(client, ticketKey)
    const card = (d: Draft) => <DraftCard key={draftKey(d)} draft={d} onChange={changed} />
    const listed = drafts.filter((d) => !folded.has(draftKey(d)))
    const done = drafts.filter((d) => folded.has(draftKey(d)))
    return (
        <div className={cn('flex flex-col gap-2 p-3', className)} data-testid="ticket-drafts">
            {listed.length === 0 ? (
                <p className="text-sm text-muted-foreground">None waits on you.</p>
            ) : (
                listed.map((d) => card(d))
            )}
            {done.length > 0 && (
                <Collapsible open={open} onOpenChange={setOpen} className="flex flex-col gap-2">
                    <Disclosure open={open} what={settledText(done)} className="-ml-2 self-start" />
                    <CollapsibleContent className="flex flex-col gap-2">{done.map((d) => card(d))}</CollapsibleContent>
                </Collapsible>
            )}
        </div>
    )
}

// A draft's identity: its run and its number there.
function draftKey(draft: Pick<Draft, 'run' | 'number'>): string {
    return `${draft.run}-${draft.number}`
}
