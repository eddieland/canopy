import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Paperclip, X } from 'lucide-react'
import { useRef, useState } from 'react'
import type { DragEvent } from 'react'

import { attachFile, detachFile, refreshSubject } from '@/api/mutations'
import type { AttachmentSubject } from '@/api/mutations'
import type { Attached, Attachments as AttachmentsData } from '@/api/types'
import { Notice } from '@/components/notice'
import { Button } from '@/components/ui/button'
import { ATTACHMENT_TYPES, readBeside, sizeText } from '@/lib/attachments'
import { attachedText, detachedText } from '@/lib/outcomes'
import { epicRef, taskRef } from '@/lib/refs'
import { cn } from '@/lib/utils'

/**
 * The files the operator attached to a ticket, a task, or an epic (DESIGN §22), which each of its later runs reads as
 * data, an epic's its plan runs and every run of its members: each by name and size, with a button that removes it, as
 * `canopy detach` does, and Attach a file, which uploads the text files chosen, one after another, each as
 * `canopy attach` does, named from its own name. The whole section takes files dropped on it the same way, and while
 * some are dragged over it, it wears the accent's tint and a dashed outline, and says where they would go. The page
 * refuses what the server would, a file over a bound, one too many, a name taken, or bytes not UTF-8, before sending
 * it, in the CLI's words; the server's guards decide the rest. One refused keeps none of the others back: what was
 * attached is said, and the first refusal under it, with how many more there were. Under the list, how much of
 * `policy`'s limits it holds. `closed`, for a stopped task or epic, keeps the list and drops the button and the drop:
 * it takes no more.
 */
export function Attachments({
    subject,
    attachments,
    closed = false,
    className,
}: {
    /** The ticket, task, or epic they are on. */
    subject: AttachmentSubject
    /** Its attachments, and the limits they are held to. */
    attachments: AttachmentsData
    /** Whether it takes no more, as a stopped task or epic does. */
    closed?: boolean
    /** Classes for the section, such as its border. */
    className?: string
}) {
    const client = useQueryClient()
    const input = useRef<HTMLInputElement>(null)
    const [said, setSaid] = useState<string | null>(null)
    // What the last files chosen were refused for, the first of them shown.
    const [refused, setRefused] = useState<readonly unknown[]>([])
    // Whether files are dragged over the section now.
    const [dragged, setOver] = useState(false)
    const ref = subject.kind === 'ticket' ? subject.key : (subject.kind === 'task' ? taskRef : epicRef)(subject.id)
    const { items, max_files: maxFiles, max_total_bytes: maxTotal } = attachments
    const attach = useMutation({
        mutationFn: async (files: readonly File[]) => {
            const held = items.map(({ name, size }) => ({ name, size }))
            const attached: Attached[] = []
            const failed: unknown[] = []
            for (const file of files) {
                try {
                    // oxlint-disable-next-line eslint/no-await-in-loop -- each is checked beside the ones before it
                    const { name, text } = await readBeside(file, held, attachments, ref)
                    // oxlint-disable-next-line eslint/no-await-in-loop -- one after another, in the order chosen
                    const sent = await attachFile(subject, name, text)
                    attached.push(sent)
                    held.push({ name: sent.attachment.name, size: sent.attachment.size })
                } catch (error) {
                    // A refusal holds none of the files after it back: each is taken or refused by itself.
                    failed.push(error)
                }
            }
            return { attached, failed }
        },
        onMutate: () => {
            setSaid(null)
            setRefused([])
        },
        onSuccess: ({ attached, failed }) => {
            setSaid(attached.length === 0 ? null : attachedText(ref, attached))
            setRefused(failed)
            if (attached.length > 0) {
                void refreshSubject(client, subject)
            }
        },
    })
    const detach = useMutation({
        mutationFn: (name: string) => detachFile(subject, name),
        onMutate: () => {
            setSaid(null)
            setRefused([])
        },
        onSuccess: (detached) => {
            setSaid(detachedText(ref, detached))
            void refreshSubject(client, subject)
        },
    })
    const total = items.reduce((sum, a) => sum + a.size, 0)
    const pending = attach.isPending || detach.isPending
    const full = items.length >= maxFiles
    const open = !closed && maxFiles > 0
    // A section closed while files are over it takes none, and stops saying it would.
    const over = dragged && open
    // Only files are taken: text or a link dragged across the page is none of the section's business.
    const drags = (event: DragEvent<HTMLElement>) => open && event.dataTransfer.types.includes('Files')
    const [firstRefused] = refused
    return (
        // A drop has no keyboard form: the button in it is the same action for keys.
        // oxlint-disable-next-line no-noninteractive-element-interactions -- only where a pointer lets files go
        <section
            className={cn(
                'flex flex-col gap-2 rounded-md p-3 outline-1 -outline-offset-4 outline-transparent outline-dashed',
                'motion-safe:transition-colors motion-safe:duration-150',
                over && 'bg-accent/8 outline-accent/70',
                className,
            )}
            aria-label="Attachments"
            data-testid="attachments"
            data-over={over || undefined}
            onDragEnter={(event) => {
                if (drags(event)) {
                    event.preventDefault()
                    setOver(!pending)
                }
            }}
            onDragOver={(event) => {
                if (drags(event)) {
                    // Without this the browser takes the drop itself, and opens the file over the page.
                    event.preventDefault()
                    event.dataTransfer.dropEffect = pending ? 'none' : 'copy'
                }
            }}
            onDragLeave={(event) => {
                // Crossing onto one of the section's own rows leaves nothing. By where the pointer is, since not
                // every browser says what it crossed onto.
                const box = event.currentTarget.getBoundingClientRect()
                const within =
                    event.clientX > box.left &&
                    event.clientX < box.right &&
                    event.clientY > box.top &&
                    event.clientY < box.bottom
                if (!within) {
                    setOver(false)
                }
            }}
            onDrop={(event) => {
                if (drags(event)) {
                    event.preventDefault()
                    setOver(false)
                    const dropped = [...event.dataTransfer.files]
                    if (!pending && dropped.length > 0) {
                        attach.mutate(dropped)
                    }
                }
            }}
        >
            <div className="flex items-center justify-between gap-2">
                <h3 className="panel-label">attachments</h3>
                {open && (
                    <>
                        <Button
                            variant="outline"
                            size="xs"
                            disabled={pending || full}
                            aria-busy={attach.isPending || undefined}
                            onClick={() => input.current?.click()}
                        >
                            <Paperclip />
                            Attach a file
                        </Button>
                        <input
                            ref={input}
                            type="file"
                            multiple
                            className="sr-only"
                            tabIndex={-1}
                            aria-label="Files to attach"
                            accept={ATTACHMENT_TYPES}
                            onChange={(event) => {
                                const chosen = [...(event.currentTarget.files ?? [])]
                                // Cleared, so choosing the same file again uploads it again.
                                event.currentTarget.value = ''
                                if (chosen.length > 0) {
                                    attach.mutate(chosen)
                                }
                            }}
                        />
                    </>
                )}
            </div>
            {items.length > 0 && (
                <ul className="flex flex-col gap-1">
                    {items.map((a) => (
                        <li key={a.name} className="flex items-center gap-2 font-mono text-xs">
                            <span className="min-w-0 truncate" title={a.name}>
                                {a.name}
                            </span>
                            <span className="shrink-0 text-muted-foreground">{sizeText(a.size)}</span>
                            <Button
                                variant="ghost"
                                size="icon-xs"
                                className="ml-auto"
                                aria-label={`Remove ${a.name}`}
                                disabled={pending}
                                onClick={() => detach.mutate(a.name)}
                            >
                                <X />
                            </Button>
                        </li>
                    ))}
                </ul>
            )}
            <p className={cn('text-xs text-muted-foreground', over && 'text-accent')}>
                {over ? `Drop to attach to ${ref}.` : heldText(items.length, maxFiles, total, maxTotal, closed)}
            </p>
            <Notice>{said}</Notice>
            <Notice error={firstRefused ?? detach.error} />
            {refused.length > 1 && <p className="text-xs text-status-failed">{moreRefusedText(refused.length - 1)}</p>}
        </section>
    )
}

/** How much of its limits a subject's attachments hold and how it takes more, or that attaching is off. */
function heldText(files: number, maxFiles: number, total: number, maxTotal: number, closed: boolean): string {
    if (maxFiles === 0) {
        return 'Attaching is off: policy.max_attachments is 0.'
    }
    const held = `${files} of ${maxFiles} files, ${sizeText(total)} of ${sizeText(maxTotal)}.`
    if (closed) {
        return `${held} Text only; its runs read them as data.`
    }
    if (files >= maxFiles) {
        return `${held} It holds the most it may: remove one first.`
    }
    return `${held} Drop text files here, or choose them; its runs read them as data.`
}

/** What is said of the files refused after the first, whose refusal is shown. */
function moreRefusedText(more: number): string {
    return `${more} more ${more === 1 ? 'was' : 'were'} refused too.`
}
