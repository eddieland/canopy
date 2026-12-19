import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Play } from 'lucide-react'
import { useState } from 'react'

import { refreshTicket, startPieces } from '@/api/mutations'
import type { Piece } from '@/api/types'
import { Notice } from '@/components/notice'
import { TicketLink } from '@/components/ticket-link'
import { Button } from '@/components/ui/button'
import { piecesStartedText } from '@/lib/outcomes'
import { RUN_DOT } from '@/lib/run-state'
import { cn } from '@/lib/utils'

// Each state's dot: a piece left to start waits on the operator, as a question does; one started is under way; one
// closed is done, or stopped when the tracker says it closed without its work or says nothing.
const DOT: Record<Piece['state'] | 'done', string> = {
    not_started: RUN_DOT.blocked,
    started: RUN_DOT.running,
    closed: RUN_DOT.stopped,
    done: RUN_DOT.done,
}

/**
 * The pieces of a ticket's split (ROADMAP M74), a section of its Work panel: how many are left to start, then each
 * piece in the order its worker filed them, which is the order they are worked in, each blocked by the one before:
 * where it stands, its key, opening its page, and its repository. A ticket never split has no such section. The work
 * its workers found outside it is no piece, and is not listed. While any piece is left to start, `Start the N left`
 * starts each privately, in order, as `canopy start KEY --pieces` does, once the operator confirms what that does.
 */
export function TicketPieces({
    ticketKey,
    pieces,
    className,
}: {
    /** The key of the ticket split. */
    ticketKey: string
    /** The ticket's pieces, in the order filed. */
    pieces: readonly Piece[]
    /** Classes for the section, such as its border. */
    className?: string
}) {
    const client = useQueryClient()
    const [confirming, setConfirming] = useState(false)
    const [said, setSaid] = useState<string | null>(null)
    const start = useMutation({
        mutationFn: () => startPieces(ticketKey),
        onSuccess: (started) => {
            setSaid(piecesStartedText(ticketKey, started))
            setConfirming(false)
            void refreshTicket(client, ticketKey)
            for (const key of started.started) {
                void refreshTicket(client, key)
            }
        },
    })
    if (pieces.length === 0) {
        return null
    }
    const left = pieces.filter((piece) => piece.state === 'not_started').length
    return (
        <section className={cn('flex flex-col gap-2 p-3', className)} aria-label="Pieces" data-testid="ticket-pieces">
            <div className="flex min-h-6 flex-wrap items-center gap-x-2 gap-y-1">
                <h3 className="panel-label">pieces of its split</h3>
                <span className="readout text-xs text-muted-foreground" data-testid="ticket-pieces-left">
                    {left === 0 ? `all ${pieces.length} started or closed` : `${left} of ${pieces.length} not started`}
                </span>
            </div>
            <ol className="flex flex-col gap-1 text-xs">
                {pieces.map((piece) => (
                    <li key={piece.key} className="flex min-w-0 items-center gap-2">
                        <span aria-hidden className={cn('size-2 shrink-0 rounded-full', DOT[dotOf(piece)])} />
                        <TicketLink ticketKey={piece.key} tracker={false} className="shrink-0" />
                        {piece.repo !== null && (
                            <span className="truncate font-mono text-muted-foreground">{piece.repo}</span>
                        )}
                        <span className="ml-auto shrink-0 text-muted-foreground">{stateText(piece)}</span>
                    </li>
                ))}
            </ol>
            {left > 0 && !confirming && (
                <Button
                    variant="outline"
                    size="sm"
                    className="self-start"
                    onClick={() => setConfirming(true)}
                    disabled={start.isPending}
                >
                    <Play />
                    Start the {left} left
                </Button>
            )}
            {left > 0 && confirming && (
                <div className="flex flex-col gap-2" data-testid="ticket-pieces-confirm">
                    <p className="text-xs text-muted-foreground">
                        Each piece not started is started privately, in the order filed, as a ticket you start is:
                        workers read it and write nothing to it. Keeping each behind the one before it is the
                        overseer&apos;s call.
                    </p>
                    <div className="flex flex-wrap items-center gap-2">
                        <Button size="sm" onClick={() => start.mutate()} disabled={start.isPending}>
                            <Play />
                            Start {left === 1 ? 'it' : `all ${left}`}
                        </Button>
                        <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => setConfirming(false)}
                            disabled={start.isPending}
                        >
                            Not now
                        </Button>
                    </div>
                </div>
            )}
            <Notice error={start.error}>{said}</Notice>
        </section>
    )
}

// Where a piece stands, in words, but one closed, which says how where the tracker does.
const STATE_TEXT: Record<Piece['state'], string> = {
    not_started: 'not started',
    started: 'started',
    closed: 'closed',
}

function stateText(piece: Piece): string {
    return piece.state === 'closed' && piece.closed_as !== null ? `closed, ${piece.closed_as}` : STATE_TEXT[piece.state]
}

function dotOf(piece: Piece): Piece['state'] | 'done' {
    return piece.state === 'closed' && piece.closed_as === 'done' ? 'done' : piece.state
}
