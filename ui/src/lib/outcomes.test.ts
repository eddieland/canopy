import { describe, expect, it } from 'vitest'

import { ApiError } from '@/api/client'
import { draft, mockCapacity, reviewDraft } from '@/api/mocks'
import { DEFAULT_CLOCK } from '@/lib/clock'
import { localTime } from '@/lib/time'

import {
    dismissedText,
    draftDroppedText,
    draftEditedText,
    draftsSentText,
    draftsSentToast,
    draftsStagedText,
    draftsStagedToast,
    editedText,
    epicApprovedText,
    epicReachedWays,
    epicMemberAddedText,
    epicMemberRemovedText,
    epicRepliedText,
    epicStoppedText,
    failedText,
    forgotText,
    grantedText,
    itemNames,
    memoryForgottenText,
    notedText,
    planText,
    noticeSetText,
    promotedText,
    rejectedText,
    reloadedText,
    piecesStartedText,
    pinnedText,
    renewedText,
    unpinnedText,
    repliedText,
    reviewDismissedText,
    reviewDraftPublishedText,
    reviewDraftPublishedToast,
    reviewRequestedText,
    reviewSentText,
    reviewStoppedText,
    startedText,
    stoppedText,
    taskRepliedText,
    taskStoppedText,
    triedText,
} from './outcomes'

describe('failedText', () => {
    it("says a refusal's reason and the server's own words as they are", () => {
        expect(failedText(new ApiError(409, { guard: 'not_started', reason: 'ABC-1 was not started' }))).toBe(
            'ABC-1 was not started',
        )
        expect(failedText(new ApiError(503, 'the journal is busy'))).toBe('the journal is busy')
    })

    it('says whether an action was done when the server gave only its status', () => {
        expect(failedText(new ApiError(500, undefined))).toBe('canopy failed (500): it may not have been done')
        expect(failedText(new ApiError(502, { unexpected: true }))).toBe(
            'canopy failed (502): it may not have been done',
        )
        expect(failedText(new ApiError(404, undefined))).toBe('canopy answered 404: nothing was done')
    })

    it('says canopy did not answer, never the browser’s words, when no answer came', () => {
        const words = 'canopy did not answer: is `canopy loop` running?'
        expect(failedText(new TypeError('Failed to fetch'))).toBe(words)
        expect(failedText(new DOMException('The operation was aborted.', 'AbortError'))).toBe(words)
    })

    it('says any other error in its own words, or that the request failed', () => {
        expect(failedText(new Error('a review limit names its PR'))).toBe('a review limit names its PR')
        expect(failedText('no network')).toBe('no network')
        expect(failedText({ unexpected: true })).toBe('the request failed')
    })
})

describe('outcomes', () => {
    it('say what a start did, as canopy start does', () => {
        expect(startedText('A-1', { already: false, running_run: null, running_private: null })).toBe(
            'A-1 is started, privately: workers read it and write nothing to it. The next tick picks it up.',
        )
        expect(startedText('A-1', { already: true, running_run: 4, running_private: false })).toContain(
            'Run 4 (public, dispatched before this start, so it may write to the ticket) is still working it.',
        )
    })

    it("say which of a split's pieces a start started, in order, as canopy start --pieces does", () => {
        expect(piecesStartedText('A-1', { started: ['A-3'] })).toBe(
            "Started 1 piece of A-1's split, in the order filed: A-3. The next tick picks it up.",
        )
    })

    it('say what a reload found, when the loop runs on it, and what waits for a restart', () => {
        const notice = { text: 'CI is down.', since: '2026-10-08T11:50:00Z', lapses_at: '2026-10-08T15:50:00Z' }
        expect(
            noticeSetText({
                already: false,
                loop: { capacity: mockCapacity, paused: null, notice: { ...notice, channel: 'web' }, memory: null },
            }),
        ).toBe('Notice set: runs dispatched from now on hear it until it lapses. The loop ticks soon.')
        const unchanged = 'Nothing changed: the config files say what the loop already runs on.'
        expect(reloadedText({ changed: [], restart: [], after_tick: false })).toBe(unchanged)
        // A running tick delays nothing when there is nothing to apply.
        expect(reloadedText({ changed: [], restart: [], after_tick: true })).toBe(unchanged)
        expect(reloadedText({ changed: ['capacity.max_workers'], restart: [], after_tick: false })).toBe(
            'capacity.max_workers changed. The loop runs on the new config now.',
        )
        expect(reloadedText({ changed: ['capacity.max_workers'], restart: [], after_tick: true })).toBe(
            'capacity.max_workers changed. The loop runs on the new config once the running tick ends.',
        )
        expect(
            reloadedText({
                changed: ['serve.port', 'serve.bind'],
                restart: ['serve.port', 'serve.bind'],
                after_tick: false,
            }),
        ).toContain('serve.port, serve.bind take effect on a restart.')
        expect(reloadedText({ changed: ['serve.port'], restart: ['serve.port'], after_tick: false })).toContain(
            'serve.port takes effect on a restart.',
        )
    })

    it('say what a stop did, with and without now', () => {
        expect(stoppedText('A-1', { already: false, running_run: 4, ended: false }, false)).toContain(
            'Run 4 is still working it and will finish.',
        )
        expect(stoppedText('A-1', { already: true, running_run: 4, ended: true }, true)).toBe(
            'A-1 was already stopped; nothing dispatches it now. Run 4 was ended and its slots returned.',
        )
        expect(stoppedText('A-1', { already: true, running_run: 4, ended: false }, true)).toContain('had already ended')
    })

    it("say what a task's stop did, as canopy stop task:N does", () => {
        const stop = { already: false, dropped: false, running_run: null, ended: false, kept: false }
        expect(taskStoppedText(7, { ...stop, dropped: true }, false)).toBe(
            'task:7 is stopped; it had not started, and nothing starts it now.',
        )
        expect(taskStoppedText(3, { ...stop, already: true }, false)).toBe('task:3 was already stopped.')
        expect(taskStoppedText(6, { ...stop, already: true, running_run: 6 }, true)).toBe(
            'task:6 was already stopped. Its run 6 had already ended.',
        )
        expect(taskStoppedText(6, { ...stop, running_run: 6, ended: true }, true)).toBe(
            'task:6 is stopped; nothing starts it again. Its run 6 was ended and its slot returned.',
        )
        // A slot it could not tidy or return is said so, never reported returned.
        expect(taskStoppedText(6, { ...stop, running_run: 6, ended: true, kept: true }, true)).toBe(
            'task:6 is stopped; nothing starts it again. Its run 6 was ended, but its slot was not returned; the ' +
                'next tick returns it, or one canopy could not tidy stays leased for you: canopy.log says which',
        )
    })

    it("say what a task's reply recorded, or that one already said it, and what starts its next run", () => {
        const reply = { message_id: 14, answers: 13, new: false, running_run: null, told: false }
        expect(taskRepliedText(4, reply)).toBe(
            'Message 14 on task:4 already says this, answering message 13; nothing new recorded. The next tick ' +
                'starts its next run, on its branch.',
        )
        const sent = { ...reply, answers: null, new: true, running_run: 6 }
        expect(taskRepliedText(4, sent)).toBe(
            'Recorded message 14 on task:4. Its run 6 is still working; the first tick after it ends starts the next ' +
                'run.',
        )
        // Its running run hears of it: one it reads and then reports on starts no run (DESIGN §44).
        expect(taskRepliedText(4, { ...sent, told: true })).toBe(
            'Recorded message 14 on task:4. Its run 6 is still working, and its agent hears that the reply waits on ' +
                'its next tool call. If it reads it and then reports, that run has answered it; if not, the first ' +
                'tick after it ends starts the next run.',
        )
    })

    it("say what a forget cleared, and that its PRs and branch are the operator's to close", () => {
        expect(forgotText('A-1', { branch: null, prs: [] })).toBe(
            'A-1 is forgotten: its next implement starts over on a new branch.',
        )
        const said = forgotText('A-1', { branch: 'agent/A-1-x', prs: ['https://example.test/pr/1'] })
        expect(said).toContain('canopy no longer tracks branch agent/A-1-x, https://example.test/pr/1.')
        expect(said).toContain('delete its branch on origin yourself')
    })

    it('say what a grant did, as canopy grant does: the runs so far still count', () => {
        expect(grantedText('A-1', { kind: 'resume', repo: 'web', runs: 2, limit: 3 })).toBe(
            'A-1 in web has had 2 resume runs, and may now have 3. The next tick decides whether to dispatch it.',
        )
        expect(grantedText('https://example.test/o/r/pull/1', { kind: 'review', repo: null, runs: 3, limit: 4 })).toBe(
            'https://example.test/o/r/pull/1 has had 3 review runs, and may now have 4. ' +
                'The next tick decides whether to review it.',
        )
    })

    it('say what a review request did, as canopy start URL --review and canopy stop URL do', () => {
        const pr = 'https://example.test/o/r/pull/12'
        const request = {
            created_at: '2026-10-15T12:00:00Z',
            channel: 'web',
            ended_at: null,
            end_reason: null,
            notes: null,
            model: null,
            personas: [],
        }
        expect(reviewRequestedText(pr, { request, already: false })).toBe(
            `${pr} is requested for review. The next tick reviews its head, once.`,
        )
        expect(reviewRequestedText(pr, { request, already: true })).toBe(`${pr} was already requested for review.`)
        expect(reviewRequestedText(pr, { request, already: true }, true)).toBe(
            `${pr} was already requested for review. Its notes are replaced.`,
        )
        expect(
            reviewRequestedText(pr, { request: { ...request, personas: ['skeptic'] }, already: false }, false, true),
        ).toBe(`${pr} is requested for review. The next tick reviews its head, once. Its review is written in skeptic.`)
        // An open request that keeps its personas says which.
        const kept = { request: { ...request, personas: ['skeptic'] }, already: true }
        expect(reviewRequestedText(pr, kept)).toBe(
            `${pr} was already requested for review. Its review is written in skeptic.`,
        )
        const both = { request: { ...request, personas: ['skeptic', 'canopy'] }, already: true }
        expect(reviewRequestedText(pr, both, false, true)).toBe(
            `${pr} was already requested for review. It is reviewed once in each of skeptic, canopy, side by side.`,
        )
        // A model chosen is named, as --model is.
        const on = { request: { ...request, model: 'acme/deep-2@high' }, already: false }
        expect(reviewRequestedText(pr, on, false, false, true)).toBe(
            `${pr} is requested for review. The next tick reviews its head, once. Its reviews run on acme/deep-2@high.`,
        )
        expect(reviewStoppedText(pr, { request, running_review: null })).toBe(
            `${pr}'s review request is stopped; nothing reviews it now.`,
        )
        expect(reviewStoppedText(pr, { request, running_review: 4 })).toBe(
            `${pr}'s review request is stopped; nothing reviews it now. ` +
                'Review run 4 of it is still running and will finish.',
        )
    })

    it('say what a note to a chore did, and that its next run reads it', () => {
        expect(notedText('deps', { message_id: 9, answers: null, new: true })).toBe(
            'Recorded message 9 on chore:deps. Its next run reads it.',
        )
        expect(notedText('deps', { message_id: 9, answers: null, new: false })).toBe(
            'Message 9 on chore:deps already says this; nothing new recorded.',
        )
    })

    it('say what a try started, as canopy chore try does', () => {
        expect(triedText({ chore: 'deps', run_id: 5 })).toBe(
            'chore try deps: recorded as chore run 5, running now. Its findings reach the attention list when it ends.',
        )
    })

    it('say what a dismissal did, as canopy dismiss does', () => {
        expect(dismissedText({ chore: 'deps', finding: 'lodash-advisory', dismissed: true })).toBe(
            'chore:deps lodash-advisory is dismissed: it is off the attention list until the chore stops reporting it.',
        )
        expect(dismissedText({ chore: 'deps', finding: 'lodash-advisory', dismissed: false })).toBe(
            'chore:deps lodash-advisory is listed again while the chore reports it.',
        )
    })

    it("say what a dismissal of a review's finding did", () => {
        expect(reviewDismissedText({ run: 4, finding: 2, dismissed: true, reason: 'not_worth_it' })).toBe(
            'review:4 finding 2 is dismissed as not_worth_it: no worker or tick acts on it.',
        )
        expect(reviewDismissedText({ run: 4, finding: 2, dismissed: false, reason: null })).toBe(
            'review:4 finding 2 is no longer dismissed: a resume hands it to the worker again.',
        )
    })

    it('say where sent findings went, as canopy send does', () => {
        const sent = { run: 4, findings: [1, 3], ticket_key: 'ABC-099', message_id: 12, new: true }
        expect(reviewSentText(sent)).toBe(
            'review:4 findings 1, 3 went to ABC-099 as message 12: the next tick reads it as your go-ahead.',
        )
        expect(reviewSentText({ ...sent, new: false })).toBe(
            'review:4 findings 1, 3 already went to ABC-099 as message 12.',
        )
    })

    it('say what a verb on a draft did, as canopy draft does', () => {
        expect(draftEditedText(draft({ hash: 'abc123def456' }))).toBe(
            "Run 45's draft 1 is in your words now, hash abc123def456.",
        )
        expect(draftDroppedText(draft({ status: 'dropped' }))).toBe("Run 45's draft 1 is dropped.")
        const url = 'https://github.com/acme/web/pull/88#discussion_r1'
        expect(
            draftsSentText({
                posted: [draft({ status: 'sent', sent_url: url })],
                already: [draft({ number: 2, status: 'sent', sent_url: null })],
                failed: [{ draft: draft({ number: 3 }), why: 'the post failed: 502' }],
                unconfirmed: [draft({ number: 4, status: 'unconfirmed' })],
                staged: [draft({ number: 5, status: 'staged' })],
                joined: [],
            }),
        ).toBe(
            `Sent run 45's draft 1: ${url}. Run 45's draft 2 was sent already. ` +
                "Run 45's draft 3 was not sent: the post failed: 502. Run 45's draft 4 may have been posted: the " +
                'post ended without saying. A read of its PR settles it; canopy sends it no other time. Staged run ' +
                "45's draft 5 in a review for you to submit on GitHub.",
        )
    })

    it('say what a stage did: each draft in the review, and each reaction that went on its comment now', () => {
        const none = { posted: [], already: [], failed: [], unconfirmed: [], staged: [], joined: [] }
        expect(
            draftsStagedText({
                ...none,
                staged: [draft({ status: 'staged', reacted: 'heart' })],
                posted: [draft({ number: 2, status: 'sent', text: '', reacted: '+1' })],
                failed: [{ draft: draft({ number: 3 }), why: 'the post failed' }],
            }),
        ).toBe(
            "Staged run 45's draft 1 in a review for you to submit on GitHub. Run 45's draft 2 put thumbs up on its " +
                "comment now, not in the review: GitHub can't keep a reaction pending. Run 45's draft 1 put heart on " +
                "its comment now, not in the review: GitHub can't keep a reaction pending. Run 45's draft 3 was not " +
                'sent: the post failed.',
        )
    })

    it('toast a stage: how many drafts wait in the review, where to finish it, and the reactions added now', () => {
        const pr = 'https://github.com/acme/web/pull/88'
        const none = { posted: [], already: [], failed: [], unconfirmed: [], staged: [], joined: [] }
        const two = [draft({ status: 'staged' }), draft({ number: 2, status: 'staged' })]
        expect(draftsStagedToast({ ...none, staged: two }, pr)).toEqual({
            title: 'Staged 2 drafts in a review on GitHub',
            detail: `${pr}/files`,
            tone: 'done',
        })
        const alone = draft({ number: 3, status: 'sent', text: '', reacted: '+1' })
        expect(draftsStagedToast({ ...none, staged: two, posted: [alone] }, pr)).toEqual({
            title: 'Staged 2 drafts in a review on GitHub, and added 1 reaction now',
            detail: `${pr}/files`,
            tone: 'done',
        })
        expect(draftsStagedToast({ ...none, staged: two, joined: [pr] }, pr)).toEqual({
            title: 'Added 2 drafts to your pending review on GitHub',
            detail: `${pr}/files`,
            tone: 'done',
        })
        expect(draftsStagedText({ ...none, staged: [draft({ status: 'staged' })], joined: [pr] })).toBe(
            "Added run 45's draft 1 to your pending review on GitHub, for you to submit there.",
        )
        expect(draftsStagedToast({ ...none, posted: [alone] }, pr)).toEqual({
            title: 'Added 1 reaction now',
            tone: 'done',
        })
        expect(draftsStagedToast({ ...none, failed: [{ draft: draft(), why: 'refused' }] }, pr)).toEqual({
            title: 'Staged nothing',
            tone: 'failed',
        })
    })

    it("toast a send: the one draft's fate, or how many of several reached the PR, and where they went", () => {
        const url = 'https://github.com/acme/web/pull/88#pullrequestreview-1'
        const none = { posted: [], already: [], failed: [], unconfirmed: [], staged: [], joined: [] }
        expect(draftsSentToast({ ...none, posted: [draft({ status: 'sent', sent_url: url })] })).toEqual({
            title: "Sent run 45's draft 1",
            detail: url,
            tone: 'done',
        })
        expect(draftsSentToast({ ...none, already: [draft({ status: 'sent', sent_url: null })] })).toEqual({
            title: "Run 45's draft 1 was sent already",
            tone: 'done',
        })
        expect(draftsSentToast({ ...none, failed: [{ draft: draft(), why: 'the post failed: 502' }] })).toEqual({
            title: "Run 45's draft 1 was not sent",
            tone: 'failed',
        })
        expect(draftsSentToast({ ...none, unconfirmed: [draft({ status: 'unconfirmed' })] })).toEqual({
            title: "Run 45's draft 1 may have been posted",
            tone: 'failed',
        })
        const two = [draft({ status: 'sent', sent_url: url }), draft({ number: 2, status: 'sent', sent_url: url })]
        expect(draftsSentToast({ ...none, posted: two })).toEqual({
            title: 'Sent 2 drafts',
            detail: url,
            tone: 'done',
        })
        expect(
            draftsSentToast({
                ...none,
                posted: two,
                failed: [{ draft: draft({ number: 3 }), why: 'the post failed' }],
            }),
        ).toEqual({ title: 'Sent 2 of 3 drafts', detail: url, tone: 'failed' })
        expect(draftsSentToast({ ...none, failed: two.map((d) => ({ draft: d, why: 'the post failed' })) })).toEqual({
            title: '2 drafts not sent',
            tone: 'failed',
        })
    })

    it('say whether a reply was new', () => {
        expect(repliedText('A-1', { message_id: 9, answers: 5, new: true })).toBe(
            'Recorded message 9 on A-1, answering message 5. The next tick reads it.',
        )
        expect(repliedText('A-1', { message_id: 9, answers: null, new: false })).toBe(
            'Message 9 on A-1 already says this; nothing new recorded.',
        )
    })

    it("says what approving an epic's plan did, as `canopy plan epic:N --approve` does", () => {
        // What the change reached is the page's list under it, not this sentence.
        const reached = { stale: ['ABC-201'], held: [], told: [] }
        expect(epicApprovedText(2, { plan: 3, run_id: 3, change: null, reached })).toBe(
            "Approved epic:2's plan, written by run 3.",
        )
        const change = { added: ['B5', 'R4'], removed: ['B2'], changed: [] }
        expect(epicApprovedText(1, { plan: 5, run_id: 6, change, reached })).toBe(
            "Approved epic:1's plan, written by run 6. added: B5, R4; removed: B2.",
        )
        // A re-approval that changed no id says only that it approved.
        const none = { added: [], removed: [], changed: [] }
        expect(epicApprovedText(1, { plan: 5, run_id: 6, change: none, reached })).toBe(
            "Approved epic:1's plan, written by run 6.",
        )
    })

    it("names the members an epic's plan change reached each way, as `canopy plan epic:N --approve` does", () => {
        const reached = { stale: ['ABC-201'], held: ['ABC-202', 'ABC-203'], told: ['ABC-100'] }
        // Held first, the one way that waits on the operator; its guard set apart from the CLI's words.
        expect(epicReachedWays(reached)).toEqual([
            {
                way: 'held',
                what: 'Implements held until you approve the plan again or ask for a new one',
                guard: 'epic_changed',
                keys: ['ABC-202', 'ABC-203'],
            },
            { way: 'stale', what: 'Plans superseded as stale, to be planned again', keys: ['ABC-201'] },
            { way: 'told', what: 'Left as they are, each told at its next plan', keys: ['ABC-100'] },
        ])
        // A way that reached none is left out, and none at all says nothing.
        expect(epicReachedWays({ stale: [], held: [], told: ['ABC-100'] }).map(({ what }) => what)).toEqual([
            'Left as they are, each told at its next plan',
        ])
        expect(epicReachedWays({ stale: [], held: [], told: [] })).toEqual([])
    })

    it('says what a reply to an epic starts, as `canopy reply epic:N` does', () => {
        const replied = { message_id: 21, new: true, running_run: null, plan_runs: 2, max_plan_attempts: 3 }
        expect(epicRepliedText(2, replied)).toBe(
            'Recorded message 21 on epic:2. The next tick starts its next plan run, which reads your reply.',
        )
        expect(epicRepliedText(2, { ...replied, running_run: 5, new: false })).toBe(
            'Message 21 on epic:2 already says this; nothing new recorded. Its plan run is still working; the first ' +
                'tick after it ends starts the next, with your reply.',
        )
        expect(epicRepliedText(2, { ...replied, plan_runs: 3 })).toBe(
            'Recorded message 21 on epic:2. It has had 3 plan runs, its limit; none starts for this reply ' +
                'until you allow another with `canopy grant epic:2 plan`.',
        )
    })

    it('says what a stop did to an epic, as `canopy stop epic:N` does', () => {
        const stopped = { already: false, running_run: null, ended: false, kept: false }
        expect(epicStoppedText(4, stopped, false)).toBe(
            'epic:4 is stopped; no plan run of it starts again. Its members are left as they are.',
        )
        expect(epicStoppedText(4, { ...stopped, already: true }, true)).toBe('epic:4 was already stopped.')
        expect(epicStoppedText(3, { ...stopped, already: true, running_run: 4 }, true)).toBe(
            'epic:3 was already stopped. Its plan run 4 had already ended.',
        )
        expect(epicStoppedText(3, { ...stopped, already: true, running_run: 4, ended: true, kept: true }, true)).toBe(
            'epic:3 was already stopped. Its plan run 4 was ended, but a slot it held was not returned; the next ' +
                'tick returns it, or one canopy could not tidy stays leased for you: canopy.log says which',
        )
    })

    it('says what adding a ticket to an epic did, as `canopy epic add` does', () => {
        expect(epicMemberAddedText(1, { key: 'ABC-105', added: true, entries: ['B3'] })).toBe(
            'Added ABC-105 to epic:1. Registered ABC-105 against B3.',
        )
        // Registered again: its entries replaced, or none.
        expect(epicMemberAddedText(1, { key: 'ABC-103', added: false, entries: ['B1', 'B3'] })).toBe(
            'Already a member: ABC-103. Registered ABC-103 against B1, B3.',
        )
        expect(epicMemberAddedText(2, { key: 'ABC-140', added: true, entries: [] })).toBe(
            'Added ABC-140 to epic:2. Registered ABC-140 against no entry.',
        )
        expect(epicMemberRemovedText(1, { key: 'ABC-104' })).toBe('Removed ABC-104 from epic:1.')
    })

    it('says what a word on a plan did, as `canopy plan` does', () => {
        expect(planText('PROJ-1', { action: 'approve', plan: 3, superseded: null, already: false, split: false })).toBe(
            'Plan 3 of PROJ-1 is approved as its file stands now. The next tick can implement it.',
        )
        expect(planText('PROJ-1', { action: 'skip', plan: null, superseded: 3, already: false, split: false })).toBe(
            "Plan 3 of PROJ-1 is superseded; its file stays. PROJ-1's plan is skipped: its implement goes ahead " +
                'without one.',
        )
        expect(
            planText('PROJ-1', { action: 'request', plan: null, superseded: null, already: true, split: false }),
        ).toBe('PROJ-1 already waits on a plan: the next tick dispatches a planner if none is running.')
        expect(
            planText('PROJ-1', { action: 'request', plan: null, superseded: null, already: false, split: false }),
        ).toContain('PROJ-1 is planned first')
    })

    it("says an approval of a plan's split, as `canopy plan --approve --split` does", () => {
        expect(planText('PROJ-1', { action: 'approve', plan: 3, superseded: null, already: false, split: true })).toBe(
            'Plan 3 of PROJ-1 is approved as its file stands now. The next tick can implement it. Its split is ' +
                'approved: its implement does the first piece, and files the others as follow-ups, in order, each ' +
                'waiting on you to label or start it.',
        )
    })

    it('says what a verb on memory did, as `canopy memory` does', () => {
        const lesson = {
            id: 9,
            scope: 'lesson',
            ticket_key: null,
            repo: 'web',
            key: 'web-tests',
            text: 'Run the tests once.',
            status: 'active',
            why: null,
            run_id: null,
            head: null,
            created_at: '2026-10-08T12:00:00Z',
            read_count: 0,
            last_read_at: null,
            use_count: 0,
            used_by: [] as number[],
            last_used_at: null,
            review_at: '2027-01-06T12:00:00Z',
            pinned_at: null,
            wrong_at: null,
            wrong_run_id: null,
            promoted_from: 2,
            origin: null,
            version: 1,
            edited: false,
            private: false,
        } as const
        const note = { ...lesson, id: 2, scope: 'ticket', ticket_key: 'ABC-1', repo: null, review_at: null } as const
        const due = localTime('2027-01-06T12:00:00Z', DEFAULT_CLOCK)
        expect(promotedText({ lesson, source: note, superseded: null, served: true, private: false })).toBe(
            `Note 2 is lesson 9 (\`web-tests\`) for web, due for review at ${due}. Every run dispatched from now on ` +
                'reads it.',
        )
        const recorded = promotedText({ lesson, source: note, superseded: 8, served: false, private: true })
        expect(recorded).toContain('It replaces lesson 8, under the same key.')
        expect(recorded).toContain("Warning: its text is from a private ticket's run")
        expect(recorded).toMatch(
            /It is recorded, not served: memory\.proposals is record, so no run reads it until it is use\.$/u,
        )
        const edit = {
            lesson: { ...lesson, id: 10, promoted_from: 9, version: 3, edited: true },
            replaced: { ...lesson, status: 'superseded' as const, why: 'edited into lesson 10' },
            served: true,
        }
        expect(editedText(edit)).toBe(
            `Lesson 9 is edited into lesson 10 (\`web-tests\`) for web, version 3, due for review at ${due}. ` +
                'Lesson 9 stays in its history. Every run dispatched from now on reads the new version.',
        )
        expect(editedText({ ...edit, served: false })).toMatch(
            /It is recorded, not served: memory\.proposals is record/u,
        )
        expect(rejectedText(5)).toBe('Proposal 5 is rejected.')
        expect(renewedText({ id: 9, review_at: '2027-01-06T12:00:00Z' })).toBe(
            `Lesson 9 is renewed: due for review at ${due}.`,
        )
        const pinnedEdit = { ...edit, lesson: { ...edit.lesson, review_at: null, pinned_at: '2026-10-08T12:00:00Z' } }
        expect(editedText(pinnedEdit)).toContain('version 3, pinned, never due for review. Lesson 9 stays')
        expect(renewedText({ id: 9, review_at: null })).toBe(
            'Lesson 9 is renewed: any report that it is wrong is cleared. Pinned, it is never due.',
        )
        expect(pinnedText({ id: 9, pinned_at: '2026-10-08T12:00:00Z' })).toBe(
            'Lesson 9 is pinned: never due for review, and served before every lesson not pinned.',
        )
        expect(unpinnedText({ id: 9, review_at: '2027-01-06T12:00:00Z' })).toBe(
            `Lesson 9 is unpinned: due for review at ${due}.`,
        )
        const forgot = { id: 9, scope: 'lesson', key: 'web-tests', checkpointed: true } as const
        expect(memoryForgottenText(forgot)).toBe('Memory 9 (lesson `web-tests`) is forgotten: its text is deleted.')
        expect(memoryForgottenText({ ...forgot, checkpointed: false })).toContain('may stay in the log')
    })
})

// A feedback plan's item `number`, its observed id 500 more.
function item(number: number) {
    return { number, item_id: 500 + number }
}

describe('itemNames', () => {
    it("names a feedback plan's items by number and id, as canopy/core/prompts.py item_names does", () => {
        expect(itemNames([item(2)])).toBe('item 2 (id 502)')
        expect(itemNames([item(1), item(3)])).toBe('items 1 (id 501) and 3 (id 503)')
        expect(itemNames([item(1), item(3), item(5)])).toBe('items 1 (id 501), 3 (id 503), and 5 (id 505)')
    })
})

describe('reviewDraftPublishedToast', () => {
    const pr = 'https://github.com/acme/api/pull/14'
    const published = (status: 'published' | 'unconfirmed') => ({
        draft: reviewDraft({ status, published_url: status === 'published' ? `${pr}#pullrequestreview-9` : null }),
        published: 2,
        failed: null,
        joined: false,
    })

    it('says where a publish went, and crosses one whose outcome a read of the PR settles', () => {
        expect(reviewDraftPublishedToast(5, pr, published('published'))).toEqual({
            title: "Published version 2 of review run 5's draft",
            detail: `${pr}#pullrequestreview-9`,
            tone: 'done',
        })
        expect(reviewDraftPublishedToast(5, pr, published('unconfirmed'))).toEqual({
            title: "Version 2 of review run 5's draft may have been posted",
            tone: 'failed',
        })
    })

    it('says a stage went into your own pending review on GitHub when it joined one', () => {
        const staged = { draft: reviewDraft({ status: 'staged' }), published: 2, failed: null }
        expect(reviewDraftPublishedToast(5, pr, { ...staged, joined: false })).toEqual({
            title: "Staged version 2 of review run 5's draft in a review on GitHub",
            detail: `${pr}/files`,
            tone: 'done',
        })
        expect(reviewDraftPublishedToast(5, pr, { ...staged, joined: true })).toEqual({
            title: "Added version 2 of review run 5's draft to your pending review on GitHub, keeping what it held",
            detail: `${pr}/files`,
            tone: 'done',
        })
    })

    it('leaves the panel no line of its own for a publish its linked line says', () => {
        expect(reviewDraftPublishedText(5, published('published'))).toBeNull()
        expect(reviewDraftPublishedText(5, published('unconfirmed'))).toContain('A read of the PR settles it')
    })
})
