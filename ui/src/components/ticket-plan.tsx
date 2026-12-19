import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useBlocker } from '@tanstack/react-router'
import { Check, Save, SkipForward, Split } from 'lucide-react'
import { Fragment, useEffect, useEffectEvent, useRef, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent, ReactNode } from 'react'

import {
    changePlanThread,
    commentPlan,
    decidePlan,
    deletePlanThread,
    newSubmission,
    replyPlanThread,
    replyTicket,
    savePlan,
} from '@/api/mutations'
import { keys, ticketPlanQuery } from '@/api/queries'
import type { PlanChanged, PlanFile, PlanSummary, TicketPlans } from '@/api/types'
import { Age } from '@/components/age'
import { ApprovedBand } from '@/components/approved-band'
import { ConfirmLeave } from '@/components/confirm-leave'
import { CopyablePath } from '@/components/copy-button'
import { Disclosure } from '@/components/disclosure'
import { LinkedText } from '@/components/linked-text'
import { Notice } from '@/components/notice'
import { Empty, Panel, PanelHeader, PanelSkeleton } from '@/components/panel'
import { PersonaPanel } from '@/components/persona-panel'
import { PlanChip } from '@/components/plan-card'
import { PlanEditor } from '@/components/plan-editor'
import { RunLink } from '@/components/run-link'
import { Chip } from '@/components/status'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent } from '@/components/ui/collapsible'
import { PendingWork, usePending, usePendingWork } from '@/hooks/use-pending'
import { planText } from '@/lib/outcomes'
import { planDecisions } from '@/lib/plan-decisions'
import type { PlanDecision } from '@/lib/plan-decisions'
import { clearPicks, pickOption, usePlanPicks } from '@/lib/plan-picks'
import { printLine } from '@/lib/plan-print'
import { approvedChanged, approveLabel, epicHeld, epicHeldNote, planNeededWhy, planWaits } from '@/lib/plan-state'
import { fromServer, MAX_NOTES, movedAnchors, threadChanges, unread } from '@/lib/plan-threads'
import type { PlanThread, ThreadChange } from '@/lib/plan-threads'
import { probe } from '@/lib/probe'
import { isApple } from '@/lib/send-key'
import { ariaKeys, isPressed, keysLabel } from '@/lib/shortcut'

const APPLE = isApple(navigator.userAgent)
// Save, as a document's: anywhere on the page while the plan is open.
const SAVE_KEYS = 'Mod-s'
// What Approve does, on its hover: the line under the actions is kept for what the comments open call for.
const APPROVE_TITLE = 'Approving takes the plan as saved, your edits included, and lets its implement go ahead.'
// The same, while the plan's open decisions all stand as its planner chose them.
const APPROVE_PLANNED_TITLE = `${APPROVE_TITLE} It takes the planner's choice on each open decision.`
// What Approve its split does, on its hover, for a plan whose `## Split` lists `pieces` (ROADMAP M74).
function splitTitle(pieces: number): string {
    const rest =
        pieces === 2
            ? 'the other as a follow-up, waiting on you to label or start it'
            : `the other ${String(pieces - 1)} as follow-ups, in order, each waiting on you to label or start it`
    return (
        'Approving its split takes the plan as saved, your edits included, as Approve does, but its implement does ' +
        `the first of its ${String(pieces)} pieces alone and files ${rest}.`
    )
}
// A plan that waits on no answer.
const NO_DECISIONS: readonly PlanDecision[] = []

/**
 * A ticket's plan (docs/design/PLANNING.md §25): its newest plan in the plan editor, where the operator edits it and
 * comments on its passages, with Approve, Ask for changes, and Skip; then its earlier plans, each read only. Every
 * write goes through the CLI's code: approve and skip are `canopy plan`'s, asking for changes is a reply, and a save
 * writes the plan's file as the operator's own editor would, refused if the file changed since it was read. Comments
 * are saved as they are made; a passage an edit moved is saved with the plan.
 */
export function TicketPlan({ ticketKey, plans }: { ticketKey: string; plans: TicketPlans }) {
    const newest = plans.newest
    const earlier = plans.plans.filter((plan) => plan.id !== newest?.plan.id).toReversed()
    // What leaving the page would lose, which it asks about first: an edit not yet saved, or words not yet sent.
    const [pending, reportPending] = usePendingWork()
    const held = new Set(pending.values())
    const leaving = useBlocker({
        // A move within the page, such as a list flipped, loses nothing.
        shouldBlockFn: ({ current, next }) => current.pathname !== next.pathname,
        enableBeforeUnload: true,
        disabled: pending.size === 0,
        withResolver: true,
    })
    return (
        <section aria-label="Plan" className="flex flex-col gap-3" data-testid="ticket-plan">
            {newest === null && (
                <Panel>
                    <Empty size="panel">{emptyText(plans)}</Empty>
                </Panel>
            )}
            {newest !== null && newest.text !== null && (
                <PendingWork value={reportPending}>
                    <NewestPlan
                        key={newest.plan.id}
                        ticketKey={ticketKey}
                        plans={plans}
                        newest={newest}
                        text={newest.text}
                    />
                </PendingWork>
            )}
            {newest !== null && newest.text === null && (
                <Panel>
                    <Empty size="panel">
                        plan {newest.plan.id}&apos;s file is {newest.problem ?? 'unreadable'}: {newest.path}
                    </Empty>
                </Panel>
            )}
            {newest !== null && newest.persona !== null && (
                // As wide as the plan above it, as the earlier plans are.
                <PersonaPanel persona={newest.persona} className="max-w-plan" />
            )}
            {earlier.length > 0 && <EarlierPlans ticketKey={ticketKey} plans={earlier} />}
            <ConfirmLeave
                open={leaving.status === 'blocked'}
                lost={[
                    ...(held.has('edit') ? ['your edits to the plan are not saved'] : []),
                    ...(held.has('words') ? ['what you wrote in a comment is not sent'] : []),
                ]}
                onStay={() => leaving.reset?.()}
                onLeave={() => leaving.proceed?.()}
            />
        </section>
    )
}

// What the plan's page says with no plan to show: a planner at work, or the planner to come.
function emptyText(plans: TicketPlans): string {
    if (plans.planning !== null) {
        return `no plan yet: run ${plans.planning} is writing one`
    }
    return 'no plan yet: the next tick dispatches a planner'
}

/**
 * The plan's state in a sentence or two, its page's description: the run that wrote it, its approval, what changed in
 * its file since, how much work its planner judged it, whether canopy counts it large, the split its planner
 * recommends, what comes next, and where its file is. Its status and age are its panel's header, and changes asked are
 * the band under the page's header (`ChangesAsked`); with no plan, its panel says what comes, and this says nothing.
 */
export function PlanState({ plans }: { plans: TicketPlans }) {
    const newest = plans.newest
    if (newest === null) {
        return null
    }
    const { plan } = newest
    // A plan skipped or otherwise put aside, its ticket needing none now: no planner comes for it.
    const needless = plan.status === 'superseded' && !plans.needed
    // The harness approved it on its planner's word that it needs no review (policy.planner_may_approve).
    const byPlanner = plan.approved_at !== null && plan.approved_channel === 'planner'
    const next: [string, ReactNode][] = []
    if (plan.effort !== null) {
        next.push(['effort', `Its planner judged it ${plan.effort} work.`])
    }
    if (plan.large && plan.steps !== null) {
        next.push(['large', `It is large, at ${String(plan.steps)} steps.`])
    }
    if (plan.split === 'recommended') {
        next.push([
            'split',
            <span key="split">
                Its planner recommends a split
                {plan.split_reason === null ? '.' : ': '}
                {plan.split_reason !== null && <LinkedText text={plan.split_reason} />}
            </span>,
        ])
    }
    if (plan.split_approved) {
        next.push([
            'split-approved',
            'You approved its split: its implement does the first piece and files the rest as follow-ups.',
        ])
    }
    if (plans.planning !== null) {
        next.push(['planning', `Run ${plans.planning} is writing a new plan.`])
    }
    if (byPlanner) {
        next.push([
            'planner',
            <span key="planner">
                It said the plan needs no review: <LinkedText text={plan.approved_reason ?? ''} />
            </span>,
        ])
    }
    if (planWaits(plans)) {
        next.push(['waits', 'It waits on you: read it, comment, then approve it or ask for changes.'])
    }
    if (epicHeld(newest)) {
        next.push(['held', epicHeldNote(newest.epic_changed)])
    }
    if (needless) {
        next.push([
            'needless',
            <span key="needless" title={planNeededWhy(plans)}>
                Its ticket needs no plan now.
            </span>,
        ])
    }
    return (
        <>
            Written by <RunLink id={plan.run_id} className="text-sm" />
            {plan.approved_at !== null && (
                <>
                    , approved <Age at={plan.approved_at} variant="ago" className="text-sm" />{' '}
                    {byPlanner ? 'by the planner' : `via ${plan.approved_channel}`}
                </>
            )}
            {newest.edited && ', edited since the planner wrote it'}
            {newest.changed_since_approval && ', changed since it was approved'}
            {newest.ticket_changed.length > 0 &&
                `, its ticket’s ${newest.ticket_changed.join(' and ')} changed since`}.{' '}
            {/* How much work it is, and what comes next, a sentence each, apart by a space. */}
            {next.map(([key, sentence], i) => (
                <Fragment key={key}>
                    {i > 0 && ' '}
                    {sentence}
                </Fragment>
            ))}
            {/* Where its file is, on a line of its own, for the operator's own tools. */}
            <span className="block" data-testid="plan-file-path">
                Its file: <CopyablePath path={newest.path} label="plan path" />
            </span>
        </>
    )
}

/**
 * The newest plan in the editor, and the operator's word on it. Its threads are the journal's, held here as the
 * editor changes them and written as each change is made, one after another, so a reply to a comment just made waits
 * for the comment.
 */
function NewestPlan({
    ticketKey,
    plans,
    newest,
    text,
}: {
    ticketKey: string
    plans: TicketPlans
    newest: PlanFile
    text: string
}) {
    const client = useQueryClient()
    // The plan this one replaces, the newest before it, for what changed since.
    const before = plans.plans.findLast(
        (plan) => plan.id !== newest.plan.id && plan.created_at <= newest.plan.created_at,
    )
    const replaced = useQuery({ ...ticketPlanQuery(ticketKey, before?.id ?? 0), enabled: before !== undefined }).data
    const saved = fromServer(plans.threads)
    const [held, setHeld] = useState(saved)
    const [seen, setSeen] = useState(plans.threads)
    const [markdown, setMarkdown] = useState(text)
    const [said, setSaid] = useState<string | null>(null)
    // How many times the operator approved the plan here, the last thing they did: what the foot says then is a
    // moment of its own, and each approval drops its leaf once.
    const [approvals, setApprovals] = useState(0)
    const [approved, setApproved] = useState(false)
    const [failure, setFailure] = useState<unknown>(null)
    const [busy, setBusy] = useState(0)
    // Whether the foot asks before Skip, which nothing on this page undoes.
    const [confirming, setConfirming] = useState(false)
    // A comment made here has a local id until the journal gives it one: later changes to it wait for that.
    const created = useRef(new Map<string, Promise<number>>())
    const queue = useRef<Promise<unknown>>(Promise.resolve())
    if (seen !== plans.threads && busy === 0) {
        // The journal's threads, read again: they replace what is held, but for passages an unsaved edit moved.
        setSeen(plans.threads)
        const moved = new Map(movedAnchors(fromServer(seen), held).map((thread) => [thread.id, thread.anchor]))
        setHeld(saved.map((thread) => Object.assign(thread, { anchor: moved.get(thread.id) ?? thread.anchor })))
    }
    probe(`NP render held=${held.length} seenSame=${seen === plans.threads} busy=${busy}`)
    const status = newest.plan.status
    const editable = plans.planning === null && (status === 'proposed' || status === 'approved')
    const dirty = markdown !== text
    usePending(dirty, 'edit')
    const approvable = status === 'proposed' || (status === 'approved' && (approvedChanged(newest) || dirty))
    // Asked while the plan waits on the operator, as it reads now: an edit to its Decisions changes what is. The picks
    // are this browser's, so the plan's card shows the same answers.
    const decisions = status === 'proposed' ? planDecisions(markdown) : NO_DECISIONS
    const picks = usePlanPicks(ticketKey, newest.plan.id, decisions)
    // Open comments go with Ask for changes, to the planner. Those no planner has read go with Approve instead, to the
    // implement, as notes: the foot's line says so.
    const open = held.filter((thread) => !thread.resolved)
    const notable = unread(held)

    function refresh(): Promise<void> {
        return client.invalidateQueries({ queryKey: keys.ticketPlans(ticketKey) })
    }

    // Runs `work` after every write before it, and reads the plans again once the last one ends, then runs `after`.
    function enqueue(work: () => Promise<unknown>, after?: () => void) {
        setBusy((n) => n + 1)
        const next = queue.current.then(work).catch((error: unknown) => setFailure(error))
        queue.current = next
        // Busy until the plans are read again: a save before then would send the hash of the file as it was.
        void next.then(refresh).finally(() => {
            after?.()
            setBusy((n) => n - 1)
        })
    }

    async function serverId(id: string): Promise<number> {
        return (await created.current.get(id)) ?? Number(id)
    }

    async function write(change: ThreadChange): Promise<unknown> {
        switch (change.kind) {
            case 'add': {
                const made = commentPlan(ticketKey, change.thread.anchor, change.thread.body).then((t) => t.id)
                created.current.set(change.thread.id, made)
                return made
            }
            case 'delete': {
                return deletePlanThread(ticketKey, await serverId(change.id))
            }
            case 'edit': {
                return changePlanThread(ticketKey, await serverId(change.id), { body: change.body })
            }
            case 'resolve': {
                return changePlanThread(ticketKey, await serverId(change.id), { resolved: change.resolved })
            }
            case 'reply': {
                return replyPlanThread(ticketKey, await serverId(change.id), change.body)
            }
            case 'edit-reply': {
                return changePlanThread(ticketKey, await serverId(change.id), {
                    body: change.body,
                    reply: Number(change.replyId),
                })
            }
        }
    }

    function onThreadsChange(next: PlanThread[]) {
        const changes = threadChanges(held, next)
        setHeld(next)
        setFailure(null)
        for (const change of changes) {
            enqueue(() => write(change))
        }
    }

    // The edit over the plan's file, then each passage it moved, so a comment stays on its words in the journal too.
    async function save(): Promise<void> {
        await savePlan(ticketKey, newest.plan.id, markdown, newest.sha256 ?? '')
        const moved = movedAnchors(fromServer(plans.threads), held)
        await Promise.all(
            moved.map(async (thread) =>
                changePlanThread(ticketKey, await serverId(thread.id), { anchor: thread.anchor }),
            ),
        )
    }

    async function saveAndSay(): Promise<string> {
        await save()
        return 'Saved the plan.'
    }

    function act(work: () => Promise<string>, after?: () => void) {
        setFailure(null)
        setSaid(null)
        setApproved(false)
        enqueue(async () => setSaid(await work()), after)
    }

    const onSaveKey = useEffectEvent((event: KeyboardEvent) => {
        if (!isPressed(SAVE_KEYS, event, APPLE)) {
            return
        }
        // Never the browser's own Save, which would keep a copy of the page rather than save the plan.
        event.preventDefault()
        if (editable && dirty && busy === 0) {
            act(saveAndSay)
        }
    })
    useEffect(() => {
        const listener = (event: KeyboardEvent) => onSaveKey(event)
        document.addEventListener('keydown', listener)
        return () => document.removeEventListener('keydown', listener)
    }, [])

    // `notes`, with Approve, are the open comments and the note on the whole plan (`approvalNotes`), for its implement;
    // `split` approves the plan's split rather than the plan whole.
    function decide(action: PlanChanged['action'], notes = '', split = false) {
        setConfirming(false)
        // The comments the notes carry, resolved once they are sent: the implement has them, so they ask for nothing.
        const sent = notes === '' ? [] : notable.map((thread) => thread.id)
        // Whether the journal holds the decision: a refused one keeps the picks it would have sent. A field, not a
        // variable: the compiler refuses a variable the async work reassigns.
        const decision = { made: false }
        act(
            async () => {
                if (dirty && action === 'approve') {
                    await save()
                }
                const decided = await decidePlan(ticketKey, action, notes === '' ? undefined : notes, split)
                decision.made = true
                await Promise.all(
                    sent.map(async (id) => changePlanThread(ticketKey, await serverId(id), { resolved: true })),
                )
                const done =
                    planText(ticketKey, decided) + (notes === '' ? '' : ' Your notes went with it, to its implement.')
                // Only once the journal holds it: the moment never shows for an approval that was refused.
                if (action === 'approve') {
                    setApproved(true)
                    setApprovals((n) => n + 1)
                }
                return done
            },
            // Sent with the notes, or taken as the planner chose. Dropped once the plan is read again as decided, so
            // an answer just sent never shows as the planner's choice meanwhile.
            () => {
                if (decision.made) {
                    clearPicks(ticketKey)
                }
            },
        )
    }

    function askForChanges(message: string) {
        // The comments the request carries, marked sent once it is recorded: when the next plan is written from them,
        // they are its planner's, and Approve leaves them out of its notes rather than send them to the implement too.
        const sent = open.map((thread) => thread.id)
        act(async () => {
            // The planner reads the plan's file: an edit only in the editor would not reach it, and the new plan
            // would replace it unseen.
            if (dirty) {
                await save()
            }
            const replied = await replyTicket(ticketKey, message, newSubmission())
            // Sent: the planner has the answers, and the next plan follows them.
            clearPicks(ticketKey)
            // The request is recorded whatever the marks do: one that fails costs only that Approve sends its comment
            // once more, where failing the request would have the operator send it again.
            await Promise.allSettled(
                sent.map(async (id) => changePlanThread(ticketKey, await serverId(id), { sent: true })),
            )
            void client.invalidateQueries({ queryKey: keys.ticket(ticketKey) })
            return (
                `Recorded message ${replied.message_id} on ${ticketKey}: the next tick asks the planner for a new ` +
                'plan with your comments.'
            )
        })
    }

    return (
        <PlanEditor
            markdown={text}
            threads={held}
            onThreadsChange={onThreadsChange}
            onChange={setMarkdown}
            editable={editable}
            edited={newest.edited}
            marks={ticketKey}
            name={`${ticketKey}-plan-${newest.plan.id}`}
            file={newest.archive_name}
            unsaved={dirty}
            printLine={printLine(ticketKey, newest.plan.id, newest.plan.status, newest.plan.created_at)}
            // A waiting plan that replaced one is read for what changed, so its changes show first.
            previous={
                before !== undefined && typeof replaced?.text === 'string'
                    ? { label: `plan ${before.id}`, markdown: replaced.text, shown: status === 'proposed' }
                    : undefined
            }
            status={
                <>
                    <PlanChip plans={plans} />
                    <Age at={newest.plan.created_at} variant="ago" />
                </>
            }
            onAskForChanges={status === 'proposed' ? askForChanges : undefined}
            asked={plans.changes_asked !== null}
            decisions={decisions}
            picks={picks}
            onPick={(decision, letter) => pickOption(ticketKey, newest.plan.id, decision, letter)}
            renderActions={(notes) => (
                // `contents`, so its buttons are items of the foot's line, with Ask for changes after them.
                <div className="contents" data-testid="plan-actions">
                    {confirming && <ConfirmSkip onConfirm={() => decide('skip')} onKeep={() => setConfirming(false)} />}
                    {!confirming && approvable && (
                        // The foot's one primary, whatever is open: Ask for changes, its other way out, is outlined.
                        // The open comments and the note go with it, to the implement, as small points that need no
                        // new plan; over an operator message's bound, they wait for some to be resolved or shortened.
                        <Button
                            onClick={() => decide('approve', notes)}
                            disabled={busy > 0 || notes.length > MAX_NOTES}
                            title={notes === '' && decisions.length > 0 ? APPROVE_PLANNED_TITLE : APPROVE_TITLE}
                        >
                            <Check />
                            {approveLabel({ saves: dirty, noted: notes !== '', planned: decisions.length > 0 })}
                        </Button>
                    )}
                    {!confirming && approvable && newest.split_approvable && (
                        // Beside Approve, outlined: the plan's split, offered only where canopy would take it, a
                        // public ticket's plan whose `## Split` lists two pieces or more. It carries what Approve does.
                        <Button
                            variant="outline"
                            onClick={() => decide('approve', notes, true)}
                            disabled={busy > 0 || notes.length > MAX_NOTES}
                            title={splitTitle(newest.split_pieces)}
                        >
                            <Split />
                            Approve its split
                        </Button>
                    )}
                    {!confirming && (
                        <Button
                            variant="outline"
                            onClick={() => act(saveAndSay)}
                            disabled={busy > 0 || !dirty}
                            title={`Save (${keysLabel(SAVE_KEYS, APPLE)})`}
                            aria-keyshortcuts={ariaKeys(SAVE_KEYS, APPLE)}
                        >
                            <Save />
                            Save
                        </Button>
                    )}
                    {!confirming && dirty && (
                        // As a document says it, so an edit not yet in the plan's file is never taken for one that is.
                        <span className="text-xs text-muted-foreground">Unsaved edits</span>
                    )}
                    {!confirming && (
                        <Button variant="ghost" onClick={() => setConfirming(true)} disabled={busy > 0}>
                            <SkipForward />
                            Skip the plan
                        </Button>
                    )}
                </div>
            )}
            actionsNote={actionsNote(status, notable.length, open.length - notable.length)}
            // Kept once the plan is read only, so a decision that ends its editing, Skip's, still says what it did.
            outcome={
                approved && said !== null && failure === null ? (
                    <ApprovedBand key={approvals} text={said} />
                ) : said !== null || failure !== null ? (
                    <Notice error={failure}>{said}</Notice>
                ) : undefined
            }
        />
    )
}

// What the line under the actions says of them, after how many comments go with Ask for changes: that Approve sends
// the `open` ones no planner has read to the implement instead, and leaves out the ones one has (`read`), or that an
// approved plan's edit is approved again.
function actionsNote(status: PlanFile['plan']['status'], open: number, read: number): string | undefined {
    const them = open === 1 ? 'it' : 'them'
    const said: string[] = []
    if (open > 0) {
        said.push(
            `Approve sends ${them} to the implement${status === 'approved' ? '' : ' instead'}, and resolves ${them}.`,
        )
    }
    if (read > 0) {
        said.push(read === 1 ? 'The one a planner has read stays out.' : `The ${read} a planner has read stay out.`)
    }
    const line = said.join(' ')
    if (status === 'approved') {
        const again = 'Saving an edit means approving it again.'
        return line === '' ? again : `${again} ${line}`
    }
    if (status === 'proposed' && line !== '') {
        return line
    }
    return undefined
}

// Skip asked about in its place in the foot before it is made, as deleting a comment is: nothing on this page undoes
// it. Keep, the choice that loses nothing, takes the focus, and Escape keeps too.
function ConfirmSkip({ onConfirm, onKeep }: { onConfirm: () => void; onKeep: () => void }) {
    const keep = useRef<HTMLButtonElement>(null)
    useEffect(() => {
        keep.current?.focus()
    }, [])
    function onKey(event: ReactKeyboardEvent<HTMLButtonElement>) {
        if (event.key === 'Escape') {
            event.preventDefault()
            onKeep()
        }
    }
    return (
        <fieldset className="flex flex-wrap items-center gap-2">
            <legend className="float-left mr-1 text-sm">Skip the plan? Its implement goes ahead without it.</legend>
            <Button ref={keep} type="button" variant="ghost" onClick={onKeep} onKeyDown={onKey}>
                Keep
            </Button>
            <Button type="button" variant="outline" onClick={onConfirm} onKeyDown={onKey}>
                <SkipForward />
                Skip the plan
            </Button>
        </fieldset>
    )
}

/** The ticket's earlier plans, newest first, each read only once opened. */
function EarlierPlans({ ticketKey, plans }: { ticketKey: string; plans: PlanSummary[] }) {
    return (
        // As wide as the plan above it, not the plan and its comments: its plans read in the plan's measure.
        <Panel data-testid="earlier-plans" className="max-w-plan">
            <PanelHeader label="Earlier plans">
                <span className="readout text-xs text-muted-foreground">{plans.length}</span>
            </PanelHeader>
            <ul className="flex flex-col divide-y">
                {plans.map((plan) => (
                    <EarlierPlan key={plan.id} ticketKey={ticketKey} plan={plan} />
                ))}
            </ul>
        </Panel>
    )
}

function EarlierPlan({ ticketKey, plan }: { ticketKey: string; plan: PlanSummary }) {
    const [open, setOpen] = useState(false)
    const found = useQuery({ ...ticketPlanQuery(ticketKey, plan.id), enabled: open }).data
    return (
        <Collapsible asChild open={open} onOpenChange={setOpen}>
            <li className="flex flex-col">
                <div className="flex items-center gap-2 px-3 py-2 text-sm">
                    <Disclosure open={open} what={`plan ${plan.id}`} />
                    <Chip>{plan.status}</Chip>
                    <span className="text-muted-foreground">
                        written <Age at={plan.created_at} variant="ago" />
                    </span>
                </div>
                <CollapsibleContent>
                    {found === undefined && <PanelSkeleton rows={3} />}
                    {found !== undefined && found.text === null && (
                        <Empty>its file is {found.problem ?? 'unreadable'}</Empty>
                    )}
                    {found !== undefined && found.text !== null && (
                        <div className="flex flex-col gap-3 p-3">
                            <PlanEditor
                                markdown={found.text}
                                threads={[]}
                                onThreadsChange={ignore}
                                editable={false}
                                name={`${ticketKey}-plan-${plan.id}`}
                                file={found.archive_name}
                            />
                            {found.persona !== null && <PersonaPanel persona={found.persona} />}
                        </div>
                    )}
                </CollapsibleContent>
            </li>
        </Collapsible>
    )
}

// An earlier plan is read only: nothing changes its threads.
function ignore(): void {
    // Nothing to do.
}
