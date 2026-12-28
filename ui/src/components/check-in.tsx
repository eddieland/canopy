import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useId, useState } from 'react'

import { ApiError } from '@/api/client'
import { editCheckIn, refreshTask } from '@/api/mutations'
import type { CheckInEdit, TaskCheckIn } from '@/api/types'
import { Input } from '@/components/input'
import { LinkedText } from '@/components/linked-text'
import { Notice } from '@/components/notice'
import { TaskRunLink } from '@/components/task-link'
import { Button } from '@/components/ui/button'
import { useToast } from '@/hooks/use-toast'
import { useClock } from '@/lib/clock'
import { durationText } from '@/lib/notice-time'
import { taskRef } from '@/lib/refs'
import { stamp, useNow } from '@/lib/time'
import { cn } from '@/lib/utils'

function span(seconds: number): string {
    const whole = seconds >= 60 ? durationText(Math.floor(seconds / 60)) : ''
    return seconds % 60 === 0 && whole ? whole : `${whole}${seconds % 60}s`
}

function Due({ at }: { at: string }) {
    const now = useNow()
    const clock = useClock()
    const seconds = Math.trunc((Date.parse(at) - now) / 1000)
    const relative = seconds > 0 ? `in ${span(seconds)}` : seconds < 0 ? `${span(-seconds)} late` : 'due now'
    return (
        <time dateTime={at}>
            {stamp(at, { ...clock, zone: true })} · {relative}
        </time>
    )
}

/** A task's timed return on Work, Tasks and its page. Only the pending version shown can be edited. */
export function CheckIn({ task, entry, className }: { task: number; entry: TaskCheckIn; className?: string }) {
    const clock = useClock()
    const pending = entry.status === 'pending'
    const refused = entry.status === 'refused'
    const running = entry.status === 'claimed'
    // A refusal may concern a further request by this leg. Its explanation names the requested return.
    const which = refused ? 'Check-in' : entry.number === 1 ? 'First return' : 'Second return'
    if (!pending && !refused && !running && entry.status !== 'cancelled') {
        return null
    }
    return (
        <section
            aria-label={`${which} for ${taskRef(task)}`}
            className={cn('grid min-w-0 gap-1 text-xs leading-relaxed wrap-anywhere', className)}
        >
            <p>
                {refused ? <>{entry.problem} Reply to continue.</> : <span className="font-medium">{which}</span>}{' '}
                {pending && entry.due_at && <Due at={entry.due_at} />}
                {running && entry.child_id !== null && (
                    <>
                        running · <TaskRunLink task={task} run={entry.child_id} />
                    </>
                )}
                {entry.status === 'cancelled' && 'cancelled. You can still reply.'}
            </p>
            {pending && (
                <>
                    {entry.reason && (
                        <p>
                            <span className="text-muted-foreground">Waiting for </span>
                            <LinkedText text={entry.reason} />
                        </p>
                    )}
                    {entry.intent && (
                        <p>
                            <span className="text-muted-foreground">Next </span>
                            <LinkedText text={entry.intent} />
                        </p>
                    )}
                    {entry.active_seconds !== null && entry.setup_seconds !== null && entry.expires_at && (
                        <p className="text-muted-foreground">
                            {span(entry.active_seconds)} active and {span(entry.setup_seconds)} setup left, expires{' '}
                            {stamp(entry.expires_at, { ...clock, zone: true })}
                        </p>
                    )}
                    {entry.problem && <p>{entry.problem}</p>}
                    {/* A stream update must retire even a half-filled form or a confirmation for an older wait. */}
                    <Decide key={`${entry.id}:${entry.revision}`} task={task} entry={entry} />
                </>
            )}
        </section>
    )
}

const OUTCOME = { wake: 'due', postpone: 'postponed', cancel: 'cancelled' }

// datetime-local carries no offset. Round-trip it to catch a missing hour at the change to summer time.
function localInput(date: Date): string {
    return new Date(date.valueOf() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16)
}

function Decide({ task, entry }: { task: number; entry: TaskCheckIn }) {
    const input = useId()
    const client = useQueryClient()
    const toast = useToast()
    const clock = useClock()
    const [mode, setMode] = useState<'postpone' | 'cancel' | null>(null)
    const [local, setLocal] = useState('')
    const time = new Date(local)
    const valid = Number.isFinite(time.valueOf()) && localInput(time) === local
    const edit = useMutation({
        mutationFn: (body: CheckInEdit) => editCheckIn(task, body),
        onSuccess: (_, body) => {
            toast({ title: `${taskRef(task)} check-in ${OUTCOME[body.action]}.`, tone: 'done' })
        },
        onError: (error) => {
            if (error instanceof ApiError && error.guard === 'stale') {
                toast({ title: error.message, tone: 'failed' })
            }
        },
        onSettled: () => refreshTask(client, task),
    })
    function change(action: CheckInEdit['action']) {
        edit.mutate({
            id: entry.id,
            revision: entry.revision,
            action,
            ...(action === 'postpone' ? { when: time.toISOString() } : {}),
        })
    }
    function choose(next: typeof mode) {
        edit.reset()
        setMode(next)
        if (next === 'postpone' && entry.due_at) {
            setLocal(localInput(new Date(Math.max(Date.now(), Date.parse(entry.due_at)) + 3_600_000)))
        }
    }
    return (
        <>
            <fieldset disabled={edit.isPending} className="flex min-w-0 flex-wrap items-center gap-2 pt-1">
                {mode === null && (
                    <>
                        <Button variant="outline" className="min-h-11" onClick={() => change('wake')}>
                            Start now
                        </Button>
                        <Button variant="outline" className="min-h-11" onClick={() => choose('postpone')}>
                            Postpone
                        </Button>
                        <Button variant="ghost" className="min-h-11" onClick={() => choose('cancel')}>
                            Cancel check-in
                        </Button>
                        <span className="text-muted-foreground">Start now makes it due for the next tick.</span>
                    </>
                )}
                {mode === 'postpone' && (
                    <>
                        <label htmlFor={input} className="grid min-w-0 gap-1">
                            Later time on your clock
                            <Input
                                id={input}
                                type="datetime-local"
                                className="min-h-11 min-w-0"
                                value={local}
                                onChange={(event) => setLocal(event.target.value)}
                                aria-invalid={!valid}
                            />
                        </label>
                        <span className="basis-full text-muted-foreground">
                            Choose a later time, 3 minutes to 24 hours from now, before expiry.{' '}
                            {valid ? stamp(time.toISOString(), { ...clock, zone: true }) : 'Enter a valid local time.'}
                        </span>
                        <Button
                            variant="outline"
                            className="min-h-11"
                            disabled={!valid}
                            onClick={() => change('postpone')}
                        >
                            Save time
                        </Button>
                    </>
                )}
                {mode === 'cancel' && (
                    <>
                        <span className="basis-full">The return already counts. You can still reply to the task.</span>
                        <Button variant="destructive" className="min-h-11" onClick={() => change('cancel')}>
                            Confirm cancellation
                        </Button>
                    </>
                )}
                {mode !== null && (
                    <Button variant="ghost" className="min-h-11" onClick={() => choose(null)}>
                        Keep it
                    </Button>
                )}
            </fieldset>
            <Notice error={edit.error} />
        </>
    )
}
