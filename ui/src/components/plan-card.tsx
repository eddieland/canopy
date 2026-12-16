import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { Check, FileText, MessageSquareReply } from 'lucide-react'
import { useState } from 'react'
import type { ReactNode } from 'react'

import { decidePlan, refreshTicket } from '@/api/mutations'
import type { PlanChanged, TicketPlans } from '@/api/types'
import { Age } from '@/components/age'
import { Field, Fields } from '@/components/fields'
import { LinkedText } from '@/components/linked-text'
import { None } from '@/components/none'
import { Notice } from '@/components/notice'
import { Panel, PanelFooter, PanelHeader } from '@/components/panel'
import { PlanDecisions } from '@/components/plan-decisions'
import { RunLink } from '@/components/run-link'
import { Chip } from '@/components/status'
import { Button } from '@/components/ui/button'
import { planText } from '@/lib/outcomes'
import { decisionAnswers, decisionsTold } from '@/lib/plan-decisions'
import { clearPicks, pickOption, usePlanPicks } from '@/lib/plan-picks'
import {
    approveLabel,
    epicHeld,
    epicHeldNote,
    openDecisions,
    planApprovable,
    planNeededWhy,
    planWaits,
    ticketChangedNote,
} from '@/lib/plan-state'
import { planRef } from '@/lib/refs'
import { cn } from '@/lib/utils'

// What an approval that carried answers says after the CLI's words, as the plan's page says of its notes.
const NOTED = ' Your notes went with it, to its implement.'
// What Approve does, on its hover, in the CLI's words: alone, or with the answers to the plan's open decisions.
const APPROVE_TITLE = 'Approve the plan as its file stands, as canopy plan --approve does'
const APPROVE_NOTED_TITLE =
    'Approve the plan as its file stands, with your answers as its note, as canopy plan --approve --message does'

/**
 * A ticket's plan in brief (docs/design/PLANNING.md §25): where the plan stands, which plan it is, the run that wrote
 * it and when, how many comments are open, the decisions it leaves open, Approve while it can be approved, and the link
 * to the plan's own page, where it is read, edited, commented on, and sent back. Approve is never offered without the
 * plan's open decisions over it (`PlanDecisions`): each is asked here as its page asks it, the planner's choice picked,
 * and another pick goes with the approval as its note, to the implement; while none is answered the button reads
 * `Approve as planned`, so its own words say whose choices it takes. A ticket's page shows the card, and so does a
 * `plan_review` item on the attention list, `bare` there: its parts without a panel of their own, inside the item's.
 * It imports no editor, so neither page loads one. `className` places its panel on a page, where it has one.
 */
export function PlanCard({
    ticketKey,
    plans,
    bare = false,
    className,
}: {
    ticketKey: string
    plans: TicketPlans
    bare?: boolean
    className?: string
}) {
    const client = useQueryClient()
    const [said, setSaid] = useState<string | null>(null)
    const decide = useMutation({
        mutationFn: ({ action, notes }: { action: PlanChanged['action']; notes: string }) =>
            decidePlan(ticketKey, action, notes === '' ? undefined : notes),
        onSuccess: (changed, { notes }) => {
            setSaid(planText(ticketKey, changed) + (notes === '' ? '' : NOTED))
            // Sent, or taken as the planner chose: the plan is decided, and its page asks none of them again. Dropped
            // once the plan is read again as decided, so an answer just sent never shows as the planner's meanwhile.
            void refreshTicket(client, ticketKey).finally(() => clearPicks(ticketKey))
        },
    })
    const newest = plans.newest?.plan
    const open = plans.threads.filter((thread) => !thread.resolved).length
    const approvable = planApprovable(plans)
    // Asked while the plan waits on the operator, as its page asks them, and answered by the same picks.
    const decisions = openDecisions(plans)
    const picks = usePlanPicks(ticketKey, newest?.id ?? 0, decisions)
    const answers = decisionAnswers(decisions, picks)
    const note = cardNote(plans, open, decisions.length, answers.length)
    const parts = (
        <>
            <PanelHeader label="Plan">
                <span className="flex items-center gap-2">
                    {newest !== undefined && (
                        <span className="readout text-xs text-muted-foreground">{planRef(newest.id)}</span>
                    )}
                    <PlanChip plans={plans} />
                </span>
            </PanelHeader>
            <Fields>
                <Field label="written by" mono>
                    {newest === undefined ? (
                        <None />
                    ) : (
                        <>
                            <RunLink id={newest.run_id} />{' '}
                            <span className="text-muted-foreground">
                                <Age at={newest.created_at} variant="ago" />
                            </span>
                        </>
                    )}
                </Field>
                {newest !== undefined && newest.effort !== null && (
                    <Field label="effort" title="How much work the plan is for its worker, as its planner judged">
                        {newest.effort}
                    </Field>
                )}
                {newest?.large === true && newest.steps !== null && (
                    <Field
                        label="size"
                        title="canopy counts a plan of three steps or more large: a note, which refuses nothing"
                    >
                        large, {newest.steps} steps
                    </Field>
                )}
                {newest?.split === 'recommended' && (
                    <Field label="split" title="Its planner recommends landing the work as more than one PR">
                        recommended
                    </Field>
                )}
                {newest?.approved_channel === 'planner' && (
                    <Field label="approved by">
                        the planner: <LinkedText text={newest.approved_reason ?? ''} />
                    </Field>
                )}
                <Field label="open comments" mono>
                    {open}
                </Field>
            </Fields>
            <ChangesAsked plans={plans} className="mx-3 mb-3" />
            {newest !== undefined && decisions.length > 0 && (
                // Over the foot, so no Approve is pressed without the choices it takes in view.
                <PlanDecisions
                    decisions={decisions}
                    picks={picks}
                    onPick={(decision, letter) => pickOption(ticketKey, newest.id, decision, letter)}
                    told={decisionsTold(answers.length, 'card')}
                    className="p-3"
                />
            )}
            <PanelFooter>
                <div className="flex flex-wrap items-center gap-2">
                    {approvable && (
                        <Button
                            onClick={() => decide.mutate({ action: 'approve', notes: answers.join('\n') })}
                            disabled={decide.isPending}
                            title={answers.length > 0 ? APPROVE_NOTED_TITLE : APPROVE_TITLE}
                        >
                            <Check />
                            {approveLabel({ noted: answers.length > 0, planned: decisions.length > 0 })}
                        </Button>
                    )}
                    {/* The one primary is Approve while there is one; the rest step back. */}
                    <Button asChild variant="outline">
                        <Link to="/tickets/$key/plan" params={{ key: ticketKey }}>
                            <FileText />
                            Open plan
                        </Link>
                    </Button>
                    {note !== null && <span className="text-xs text-muted-foreground">{note}</span>}
                </div>
                <Notice error={decide.error}>{said}</Notice>
            </PanelFooter>
        </>
    )
    return bare ? (
        <div className="border-b" data-testid="plan-card">
            {parts}
        </div>
    ) : (
        <Panel className={className} data-testid="plan-card">
            {parts}
        </Panel>
    )
}

/**
 * Where a ticket's plan stands, in words, as a chip: `waiting on you` in the blocked tone while its newest plan waits
 * on the operator, as everything that waits on them reads; `changes asked` in the running tone while a proposed plan
 * waits on the planner for the changes the operator asked; `held (epic_changed)` in the blocked tone while a change of
 * its epic's plan holds its implement; else its status. With no plan at all, whether the ticket needs one, and why
 * (its own setting or `policy.plan`) on hover.
 */
export function PlanChip({ plans }: { plans: TicketPlans }) {
    const newest = plans.newest?.plan
    if (newest === undefined) {
        const word = plans.needed ? 'needed' : 'not needed'
        return (
            <span title={planNeededWhy(plans)} className="inline-flex">
                <Chip>{word}</Chip>
            </span>
        )
    }
    if (planWaits(plans)) {
        return <Chip tone="blocked">waiting on you</Chip>
    }
    if (plans.newest !== null && epicHeld(plans.newest)) {
        return <EpicHeldChip ids={plans.newest.epic_changed} />
    }
    return changesAsked(plans) && newest.status === 'proposed' ? (
        <Chip tone="running">changes asked</Chip>
    ) : (
        <Chip>{newest.status}</Chip>
    )
}

/**
 * `held (epic_changed)` in the blocked tone, as everything that waits on the operator reads: a change of its epic's
 * plan reached a member's approved plan, by `ids`, before its ticket had a branch, so its implement waits until they
 * approve the plan again or ask for a new one (DESIGN §43). Why, on hover. The member's plan page and its row on the
 * epic's board both show it.
 */
export function EpicHeldChip({ ids }: { ids: readonly string[] }) {
    return (
        <span title={epicHeldNote(ids)} className="inline-flex">
            <Chip tone="blocked">held (epic_changed)</Chip>
        </span>
    )
}

/**
 * The band that says the operator asked for changes no planner has read yet, and when: until the next tick sends the
 * planner back, the plan's word is the loop's, not theirs. It heads the plan's page and sits in its card, in the
 * running tone, since the loop acts on it next, and leaves once a planner starts.
 */
export function ChangesAsked({ plans, className }: { plans: TicketPlans; className?: string }) {
    if (!changesAsked(plans)) {
        return null
    }
    return (
        <ChangesAskedBand at={plans.changes_asked} className={className}>
            the next tick asks the planner for a new plan.
        </ChangesAskedBand>
    )
}

/**
 * Changes the operator asked `at`, which the loop acts on next, as a band in the running tone, and what it does with
 * them (`children`): a ticket's plan's (`ChangesAsked`), or an epic's.
 */
export function ChangesAskedBand({
    at,
    className,
    children,
}: {
    /** When the operator asked. */
    at: string
    /** Where it sits, beside the band's own look. */
    className?: string | undefined
    /** What the loop does with the request next, after the colon. */
    children: ReactNode
}) {
    return (
        <section
            aria-label="Changes asked"
            data-testid="changes-asked"
            className={cn(
                'flex items-start gap-3 rounded-md border px-3 py-2',
                'border-status-running/40 bg-status-running/8',
                className,
            )}
        >
            <MessageSquareReply aria-hidden className="mt-0.5 size-4 shrink-0 text-status-running" />
            <p className="text-sm wrap-break-word">
                <span className="font-medium text-status-running">
                    You asked for changes <Age at={at} variant="ago" className="text-sm text-status-running" />:
                </span>{' '}
                {children}
            </p>
        </section>
    )
}

// Whether the operator asked for changes that no planner has started on yet. A ticket whose plan was put aside and that
// needs none now has no planner coming to read them, so it is not.
function changesAsked(plans: TicketPlans): plans is TicketPlans & { changes_asked: string } {
    const needless = plans.newest?.plan.status === 'superseded' && !plans.needed
    return plans.changes_asked !== null && plans.planning === null && !needless
}

// What comes next for the plan, in a line beside its actions: a planner at work, or what the operator's word on it
// does, its `decisions` open and those `answered` among them. Nothing while changes asked wait on a planner, which the
// card's band says.
function cardNote(plans: TicketPlans, open: number, decisions: number, answered: number): string | null {
    if (plans.planning !== null) {
        return `Run ${plans.planning} is writing a new plan.`
    }
    if (changesAsked(plans)) {
        return null
    }
    if (plans.newest === null) {
        return plans.needed ? 'None yet: the next tick dispatches a planner.' : 'No plan yet.'
    }
    if (!planApprovable(plans)) {
        return 'Read it and its earlier plans on its page.'
    }
    if (epicHeld(plans.newest)) {
        return epicHeldNote(plans.newest.epic_changed)
    }
    const ticketChanged = ticketChangedNote(plans.newest)
    if (ticketChanged !== null) {
        return ticketChanged
    }
    if (decisions > 0) {
        const takes = decisionsNote(decisions, answered)
        if (open > 0) {
            const comments = open === 1 ? '1 open comment is' : `${open} open comments are`
            return `${takes} Its ${comments} not sent: open the plan to ask for changes.`
        }
        // An answer can go to the planner instead, for a new plan around it: only the plan's page asks for changes.
        return answered > 0 ? `${takes} Open the plan to ask the planner for changes instead.` : takes
    }
    if (open > 0) {
        const comments = open === 1 ? 'comment' : 'comments'
        return `${open} open ${comments}: approving sends none. Open the plan to ask for changes.`
    }
    return 'Approving takes it as its file stands and lets its implement go ahead.'
}

// What approving does with the plan's open decisions, `answered` of them the operator's: whose choice it takes on
// each, said beside the button, since that is the last line read before it is pressed.
function decisionsNote(decisions: number, answered: number): string {
    if (answered === 0) {
        return decisions === 1
            ? "Approving takes the planner's choice on its open decision."
            : `Approving takes the planner's choice on each of its ${decisions} open decisions.`
    }
    const answers = answered === 1 ? 'your answer' : `your ${answered} answers`
    const left = decisions - answered
    const rest = left === 0 ? '' : `, and takes the planner's choice on the ${left === 1 ? 'other' : 'rest'}`
    return `Approving sends ${answers} to the implement${rest}.`
}
