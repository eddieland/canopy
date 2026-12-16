import { describe, expect, it } from 'vitest'

import type { RunWorktree, TranscriptEntry, TranscriptStep, TranscriptTool } from '@/api/types'
import { textOf } from '@/lib/rich-text'
import type { Line } from '@/lib/rich-text'

import {
    cardOf,
    heardOf,
    resultOf,
    byCall,
    contextShape,
    callLine,
    decisionsOf,
    drawnRows,
    duration,
    elapsed,
    endedOn,
    findQueryOf,
    foldThought,
    hitsIn,
    moreLabel,
    namedModels,
    outcome,
    pretty,
    runTokens,
    sentTokens,
    settingSets,
    settingsOf,
    shellCall,
    shownDir,
    shownOutput,
    signed,
    startOf,
    summary,
    summaryTitle,
    tally,
    tokenCount,
    tokensCell,
    toolKind,
    TRANSCRIPT_BUDGET,
    wroteTokens,
} from './transcript'

describe('elapsed', () => {
    it('counts from the start, with hours only when there are some', () => {
        const start = '2026-10-08T10:30:00Z'
        expect(elapsed('2026-10-08T10:30:42Z', start)).toBe('+0:42')
        expect(elapsed('2026-10-08T10:42:05Z', start)).toBe('+12:05')
        expect(elapsed('2026-10-08T11:32:09Z', start)).toBe('+1:02:09')
    })

    it('is empty without a time, and never negative', () => {
        expect(elapsed(null, '2026-10-08T10:30:00Z')).toBe('')
        expect(elapsed('2026-10-08T10:30:00Z', null)).toBe('')
        expect(elapsed('2026-10-08T10:29:00Z', '2026-10-08T10:30:00Z')).toBe('+0:00')
    })
})

describe('duration and tokenCount', () => {
    it('read as the CLI says them', () => {
        expect([duration(840), duration(14_000), duration(185_000)]).toEqual(['840ms', '14s', '3m 05s'])
        expect([signed(4310), signed(-2000), signed(0)]).toEqual(['+4.3k', '-2.0k', '+0'])
        expect([tokenCount(950), tokenCount(12_340), tokenCount(1_240_000)]).toEqual(['950', '12.3k', '1.2M'])
    })
})

describe('runTokens', () => {
    it('reads as the CLI says it, the peak only when it was recorded', () => {
        expect(runTokens(3460, 9000)).toBe(', 3.5k tokens, 9.0k peak context')
        expect(runTokens(3460, null)).toBe(', 3.5k tokens')
        expect(runTokens(null, null)).toBe('')
    })
})

describe('tokensCell', () => {
    it('names what it counts, and is a dash when nothing reported one', () => {
        expect([tokensCell(3460, 'tokens'), tokensCell(9000, 'peak')]).toEqual(['3.5k tokens', '9.0k peak'])
        expect(tokensCell(null, 'peak')).toBe('–')
    })
})

const tool = (status: 'completed' | 'error', fields: Partial<TranscriptTool> = {}): TranscriptTool => ({
    kind: 'tool',
    at: '2026-10-08T10:31:00Z',
    tool: 'bash',
    status,
    title: null,
    input: '{}',
    output: '',
    duration_ms: null,
    cut: false,
    call: 1,
    ...fields,
})

const shell = (command: string, output: string): TranscriptTool =>
    tool('completed', { input: JSON.stringify({ command, description: 'what the agent said' }), output })
const shellIn = (workdir: unknown, command: string): TranscriptTool =>
    tool('completed', { input: JSON.stringify({ command, workdir }) })

describe('tally and startOf', () => {
    const entries: TranscriptEntry[] = [
        { kind: 'text', at: null, text: 'hi', reasoning: false, cut: false, call: 1 },
        tool('completed'),
        tool('error'),
        shell('canopy dispatch ABC-1', 'Error: dispatch refused (capacity): 2 of 2 running'),
        {
            kind: 'step',
            at: '2026-10-08T10:32:00Z',
            reason: 'stop',
            cost_usd: 0.1,
            tokens: 10,
            split: null,
            call: 1,
            model: null,
        },
        { kind: 'error', at: null, name: 'APIError', message: '', call: 1 },
    ]

    it('counts tool calls, failed and refused ones, model calls, and errors', () => {
        expect(tally(entries)).toEqual({ tools: 3, failed: 1, refused: 1, calls: 1, errors: 1 })
    })

    it('starts at the first entry with a time', () => {
        expect(startOf(entries)).toBe('2026-10-08T10:31:00Z')
        expect(startOf([])).toBeNull()
    })
})

const runtimeError = (message: string): TranscriptEntry => ({
    kind: 'error',
    at: '2026-10-08T10:33:00Z',
    name: 'APIError',
    message,
    call: 2,
})

describe('summaryTitle', () => {
    it("is a shell call's whole line, its directory as written, then what the agent said it was for", () => {
        const push = tool('completed', {
            title: 'Push the branch',
            input: JSON.stringify({ command: 'git push', workdir: WEB.absolute }),
        })
        expect(summaryTitle(push)).toBe(`${WEB.absolute} $ git push\nPush the branch`)
        expect(summaryTitle(shellIn(WEB.absolute, 'ls'))).toBe(`${WEB.absolute} $ ls`)
    })

    it("is any other call's runtime title, else its line", () => {
        expect(summaryTitle(tool('completed', { title: 'src/a.ts', input: '{"filePath": "/r/src/a.ts"}' }))).toBe(
            'src/a.ts',
        )
        expect(summaryTitle(tool('completed', { input: '{"repo": "web"}' }))).toBe('repo=web')
    })
})

describe('endedOn', () => {
    const refused = shell('canopy decide ABC-1 implement', 'Error: decide refused (capacity): every slot is taken')

    it("is the last runtime error, its message's first line, over any failed call after it", () => {
        const entries = [
            runtimeError('first'),
            tool('error', { output: 'ENOENT' }),
            runtimeError('Rate limited: retry after 60s\n    at fetch (provider.ts:12)'),
        ]
        expect(endedOn(entries)).toEqual({ i: 2, entry: entries[2], line: 'Rate limited: retry after 60s' })
        expect(endedOn([runtimeError('stopped'), tool('error', { output: 'ENOENT' })])?.i).toBe(0)
    })

    it('is else the last failed or refused tool call, with how it ended, else what it did', () => {
        const failed = tool('error', { output: 'ENOENT: no such file\nat open' })
        expect(endedOn([failed, tool('completed')])).toEqual({ i: 0, entry: failed, line: 'ENOENT: no such file' })
        expect(endedOn([failed, refused])?.line).toBe('decide refused (capacity): every slot is taken')
        expect(endedOn([tool('error', { title: 'Runs the tests' })])?.line).toBe('Runs the tests')
    })

    it('is null for a session that holds neither', () => {
        expect(endedOn([tool('completed'), shell('ls', 'a\nb')])).toBeNull()
        expect(endedOn([])).toBeNull()
    })
})

// A run's slot of `repo`'s pool, as the server sends it.
const slotOf = (repo: string, n: number): RunWorktree => ({
    repo,
    path: `.treehouse/${repo}-3f9c2a1b/${n}/${repo}`,
    absolute: `/home/op/acme/.treehouse/${repo}-3f9c2a1b/${n}/${repo}`,
})
const WEB = slotOf('web', 3)
const MOBILE = slotOf('mobile', 1)

describe('shownDir', () => {
    it("names a run's worktree by its repository, and a directory under it from there", () => {
        expect(shownDir(WEB.absolute, [WEB])).toBe('web')
        expect(shownDir(`${WEB.absolute}/`, [WEB])).toBe('web')
        expect(shownDir(`${WEB.absolute}/src/search`, [WEB])).toBe('web/src/search')
        expect(shownDir(MOBILE.absolute, [MOBILE, WEB])).toBe('mobile')
        expect(shownDir(`${WEB.absolute}/src`, [MOBILE, WEB])).toBe('web/src')
    })

    it('is null for any other directory, a sibling whose name starts the same included', () => {
        expect(shownDir('/tmp', [WEB])).toBeNull()
        expect(shownDir(`${WEB.absolute}-old/src`, [WEB])).toBeNull()
        expect(shownDir('src', [WEB])).toBeNull()
        expect(shownDir(WEB.absolute, [])).toBeNull()
    })
})

// The kind of a tool call given `input`.
const kind = (input: unknown) => toolKind(tool('completed', { input: JSON.stringify(input) }))

describe('toolKind', () => {
    it('reads a call’s kind from its input’s keys, whatever the tool is named', () => {
        expect(kind({ command: 'npm test' })).toBe('shell')
        expect(kind({ filePath: 'a.ts' })).toBe('read')
        expect(kind({ filePath: 'a.ts', content: 'x' })).toBe('write')
        expect(kind({ filePath: 'a.ts', oldString: 'x', newString: 'y' })).toBe('write')
        expect(kind({ pattern: 'TODO', path: 'src' })).toBe('search')
        expect(kind({ query: 'debounce' })).toBe('search')
        expect(kind({ url: 'https://example.com' })).toBe('web')
        expect(kind({ decisions: [{ key: 'ABC-1', action: 'wait', rationale: 'ci' }] })).toBe('canopy')
    })

    it('is other for anything else, an input that is no object among it', () => {
        expect(kind({ issue_key: 'ABC-1' })).toBe('other')
        expect(kind(['a'])).toBe('other')
        expect(toolKind(tool('completed', { input: 'not json' }))).toBe('other')
    })
})

// A call of canopy's `status` tool with `input`.
const status = (input: unknown) => tool('completed', { tool: 'canopy_run_status', input: JSON.stringify(input) })

// What a call of canopy's `messages` tool that answered `output` heard.
const heard = (output: string) => heardOf(tool('completed', { tool: 'canopy_run_messages', input: '{}', output }))

// A progress update that asks a question of two options and recommends the one `recommend` names.
const asks = (recommend: string) => ({ summary: 'x', now: 'y', question: { ask: 'q', options: ['a', 'b'], recommend } })

describe('cardOf, resultOf, and heardOf', () => {
    it('reads a progress update as the card it posted, its question apart', () => {
        const entry = status({
            summary: 'Callback in.',
            now: 'wiring the button',
            done: [{ step: 'add the callback', proof: 'tests pass: 12/12' }],
            next: 'push',
            steps: [{ title: 'Wire the button', status: 'working' }],
            question: { ask: 'Keep the form?', options: ['keep', 'hide'], recommend: 'B' },
        })
        const found = cardOf(entry)
        expect(found?.card).toMatchObject({
            summary: 'Callback in.',
            now: 'wiring the button',
            done: [{ step: 'add the callback', proof: 'tests pass: 12/12' }],
            next: ['push'],
            steps: [{ title: 'Wire the button', status: 'working', stage: null }],
            question: null,
            stale: false,
        })
        expect(found?.question).toEqual({ ask: 'Keep the form?', options: ['keep', 'hide'], recommend: 'B' })
        expect(summary(entry)).toBe('Callback in.')
        expect(toolKind(entry)).toBe('canopy')
    })

    it('reads no card from an input the tool would refuse, or another tool’s', () => {
        expect(cardOf(status({ summary: 'x' }))).toBeNull()
        expect(cardOf(status({ summary: 'x', now: 'y', priority: 'high' }))).toBeNull()
        const card = JSON.stringify({ summary: 'x', now: 'y' })
        expect(cardOf(tool('completed', { tool: 'canopy_run_status', input: card }))).not.toBeNull()
        expect(cardOf(tool('completed', { tool: 'notes_add', input: card }))).toBeNull()
        // A call the tool refused posted nothing.
        expect(cardOf(tool('error', { tool: 'canopy_run_status', input: card }))).toBeNull()
        expect(cardOf(status(asks('B')))).not.toBeNull()
        expect(cardOf(status(asks('C')))).toBeNull()
        expect(cardOf(status({ summary: 'x', now: 'y', steps: [{ title: 't', status: 'soon' }] }))).toBeNull()
    })

    it('reads a result from canopy’s result tool alone: its status, summary, question, and PRs', () => {
        const input = JSON.stringify({
            status: 'blocked',
            summary: 'Pushed the fix.\nCI is red.',
            question: 'Rerun CI?',
            prs: { web: 'https://github.com/acme/web/pull/88', api: null },
        })
        const entry = tool('completed', { tool: 'canopy_run_result', input })
        expect(resultOf(entry)).toEqual({
            status: 'blocked',
            summary: 'Pushed the fix.\nCI is red.',
            question: 'Rerun CI?',
            prs: [
                ['web', 'https://github.com/acme/web/pull/88'],
                ['api', null],
            ],
        })
        expect(summary(entry)).toBe('Pushed the fix.')
        expect(resultOf(tool('completed', { tool: 'jira_update_issue', input }))).toBeNull()
        expect(resultOf(tool('error', { tool: 'canopy_run_result', input }))).toBeNull()
    })

    it('says how many of the operator’s messages a messages call heard', () => {
        expect(heard('2 messages from the operator to this run, oldest first.')).toBe('2 messages from the operator')
        expect(heard('1 message from the operator to this run, oldest first.')).toBe('1 message from the operator')
        expect(heard('No message from the operator has been sent to this run.')).toBe('no message from the operator')
        expect(heard('something else')).toBeNull()
    })
})

describe('shellCall', () => {
    it("is a shell call's directory and command, the directory marked when it is outside the run's worktrees", () => {
        expect(shellCall(shellIn(WEB.absolute, 'git push'), [WEB])).toEqual({
            dir: 'web',
            outside: false,
            command: 'git push',
        })
        expect(shellCall(shellIn('/tmp/scratch', 'ls'), [WEB])).toEqual({
            dir: '/tmp/scratch',
            outside: true,
            command: 'ls',
        })
    })

    it('keeps a directory whole and unmarked with no worktrees, and names none when the call names none', () => {
        expect(shellCall(shellIn('/tmp/scratch', 'ls'))).toEqual({ dir: '/tmp/scratch', outside: false, command: 'ls' })
        expect(shellCall(shellIn('', 'ls'), [WEB])).toEqual({ dir: null, outside: false, command: 'ls' })
    })

    it('is null for any other call', () => {
        expect(shellCall(tool('completed', { input: '{"filePath": "/r/a.ts"}' }), [WEB])).toBeNull()
    })
})

describe('summary', () => {
    it("is a shell call's command, on one line, whatever its title says", () => {
        const call = shell('canopy decide ABC-1 wait\n  --rationale "PR 8 waits"', '')
        expect(summary({ ...call, title: 'Record wait on ABC-1' })).toBe(
            'canopy decide ABC-1 wait --rationale "PR 8 waits"',
        )
    })

    it('puts the directory a shell call ran in before its command, when the call names one', () => {
        expect(summary(shellIn('repo/app', 'make test'))).toBe('repo/app $ make test')
        expect(summary(shellIn('', 'ls'))).toBe('ls')
        expect(summary(shellIn(7, 'ls'))).toBe('ls')
    })

    it("reads the directory against the run's worktrees when given them, and keeps it whole without", () => {
        const push = shellIn(WEB.absolute, 'git push')
        expect(summary(push, [WEB])).toBe('web $ git push')
        expect(summary(push)).toBe(`${WEB.absolute} $ git push`)
        expect(summary(shellIn(`${WEB.absolute}/src`, 'ls'), [WEB])).toBe('web/src $ ls')
        expect(summary(shellIn(MOBILE.absolute, 'make test'), [MOBILE, WEB])).toBe('mobile $ make test')
        expect(summary(shellIn('/tmp', 'ls'), [WEB])).toBe('/tmp $ ls')
    })

    it("is the runtime's title for any other call that has one", () => {
        expect(summary(tool('completed', { title: 'src/a.ts', input: '{"filePath": "/repo/src/a.ts"}' }))).toBe(
            'src/a.ts',
        )
    })

    it("is an untitled call's short values, as key=value, quoted when they hold a space", () => {
        const input = JSON.stringify({
            method: 'get_status',
            owner: 'acme',
            pullNumber: 88,
            draft: false,
            jql: 'project = ABC',
            fields: ['summary'],
            body: 'x'.repeat(81),
        })
        expect(summary(tool('completed', { input }))).toBe(
            'method=get_status owner=acme pullNumber=88 draft=false jql="project = ABC"',
        )
    })

    it("is a decide call's decisions, each its ticket and action, over any title", () => {
        const decisions = [
            { key: 'ABC-1', action: 'wait', rationale: 'PR 8 waits on CI' },
            { key: 'ABC-2', action: 'done', rationale: 'merged' },
        ]
        const call = tool('completed', { tool: 'canopy_decide', title: 'decide', input: JSON.stringify({ decisions }) })
        expect(summary(call)).toBe('ABC-1 wait, ABC-2 done')
        const tickWide = JSON.stringify({ decisions: [{ action: 'skip', rationale: 'mcp_unavailable: jira' }] })
        expect(summary(tool('completed', { input: tickWide }))).toBe('this tick skip')
    })

    it("is a ticket-set call's settings, each its ticket or unit and what it sets, over any title", () => {
        const tickets = [
            { key: 'ABC-1', phase: 'approved' },
            { key: 'ABC-2', repo: 'web', phase: 'merged', done: true },
            { key: 'ABC-3', cursors: { comment: '12' }, title: 'Fix login' },
        ]
        const call = tool('completed', {
            tool: 'canopy_ticket-set',
            title: 'ticket-set',
            input: JSON.stringify({ tickets }),
        })
        expect(summary(call)).toBe('ABC-1 approved, ABC-2 (web) merged done, ABC-3 cursors title')
    })

    it('is empty for an input with nothing short, or one cut short', () => {
        expect(summary(tool('completed', { input: '{"fields": []}' }))).toBe('')
        expect(summary(tool('completed', { input: '{"command": "np' }))).toBe('')
        expect(summary(tool('completed', { input: '[]' }))).toBe('')
    })
})

describe('decisionsOf', () => {
    it("reads a decide call's decisions in order, a tick-wide skip's key as null, a missing rationale empty", () => {
        const input = JSON.stringify({
            decisions: [
                { key: 'ABC-2', action: 'skip', rationale: 'blocked' },
                { key: 'ABC-1', action: 'wait' },
            ],
        })
        expect(decisionsOf(tool('completed', { input }))).toEqual([
            { key: 'ABC-2', action: 'skip', rationale: 'blocked' },
            { key: 'ABC-1', action: 'wait', rationale: '' },
        ])
        expect(decisionsOf(tool('completed', { input: '{"decisions": [{"key": null, "action": "skip"}]}' }))).toEqual([
            { key: null, action: 'skip', rationale: '' },
        ])
    })

    it('is null for any other call, a list that is not decisions, or an input cut short', () => {
        expect(decisionsOf(shell('canopy decide ABC-1 wait --rationale x', 'recorded wait for ABC-1'))).toBeNull()
        expect(decisionsOf(tool('completed', { input: '{"decisions": []}' }))).toBeNull()
        expect(decisionsOf(tool('completed', { input: '{"decisions": ["ABC-1 wait"]}' }))).toBeNull()
        expect(decisionsOf(tool('completed', { input: '{"decisions": [{"key": "ABC-1"}]}' }))).toBeNull()
        expect(decisionsOf(tool('completed', { input: '{"decisions": [{"key": "ABC-1", "act' }))).toBeNull()
    })
})

describe('settingsOf', () => {
    it("reads a ticket-set call's settings in order, a field left out or null as none", () => {
        const input = JSON.stringify({
            tickets: [
                { key: 'ABC-2', repo: 'web', phase: 'merged', cursors: { review: '4', ci: '9' }, done: true },
                { key: 'ABC-1', repo: null, phase: null, cursors: null, done: null, title: 'Fix login' },
            ],
        })
        expect(settingsOf(tool('completed', { input }))).toEqual([
            {
                key: 'ABC-2',
                repo: 'web',
                phase: 'merged',
                cursors: [
                    ['review', '4'],
                    ['ci', '9'],
                ],
                done: true,
                title: null,
            },
            { key: 'ABC-1', repo: null, phase: null, cursors: [], done: false, title: 'Fix login' },
        ])
    })

    it('is null for any other call, a list that is not settings, or an input cut short', () => {
        expect(settingsOf(shell('canopy ticket set ABC-1 --phase approved', 'updated ABC-1'))).toBeNull()
        expect(settingsOf(tool('completed', { input: '{"tickets": []}' }))).toBeNull()
        expect(settingsOf(tool('completed', { input: '{"tickets": ["ABC-1"]}' }))).toBeNull()
        expect(settingsOf(tool('completed', { input: '{"tickets": [{"phase": "approved"}]}' }))).toBeNull()
        expect(settingsOf(tool('completed', { input: '{"tickets": [{"key": "ABC-1", "summary": "x"}]}' }))).toBeNull()
        expect(
            settingsOf(tool('completed', { input: '{"tickets": [{"key": "ABC-1", "cursors": ["ci"]}]}' })),
        ).toBeNull()
        expect(settingsOf(tool('completed', { input: '{"tickets": [{"key": "ABC-1", "pha' }))).toBeNull()
    })
})

describe('settingSets', () => {
    it('names what a setting sets, or nothing', () => {
        const none = { key: 'ABC-1', repo: null, phase: null, cursors: [], done: false, title: null }
        expect(settingSets(none)).toEqual(['nothing'])
        expect(settingSets({ ...none, phase: 'merged', done: true, cursors: [['ci', '9']], title: 'x' })).toEqual([
            'merged',
            'done',
            'cursors',
            'title',
        ])
    })
})

describe('outcome', () => {
    it('names the guard of a canopy command the harness refused, though the runtime says it completed', () => {
        const refused = shell('canopy dispatch ABC-1 --kind implement', 'Error: dispatch refused (capacity): 2 of 2')
        expect(outcome(refused)).toEqual({
            verdict: 'refused',
            guard: 'capacity',
            line: 'dispatch refused (capacity): 2 of 2',
        })
    })

    it('fails a canopy command that printed any other error, and a call the runtime says failed', () => {
        expect(outcome(shell('canopy decide ABC-1 wait', 'Error: no ticket ABC-1'))).toEqual({
            verdict: 'failed',
            guard: null,
            line: 'no ticket ABC-1',
        })
        expect(outcome(tool('error', { output: '\nFile not found: /a.ts\nat read' }))).toEqual({
            verdict: 'failed',
            guard: null,
            line: 'File not found: /a.ts',
        })
    })

    it("reads only canopy's own errors: another command's output is what it printed", () => {
        expect(outcome(shell('grep Error: log', 'Error: x')).verdict).toBe('done')
    })

    it('shows an output of one short line, and no line for a longer one or for JSON', () => {
        expect(outcome(shell('canopy decide ABC-1 wait', 'recorded decision 8\n')).line).toBe('recorded decision 8')
        expect(outcome(shell('git push', 'To github.com:a/b.git\n * [new branch]')).line).toBeNull()
        expect(outcome(tool('completed', { output: 'x'.repeat(201) })).line).toBeNull()
        expect(outcome(tool('completed', { output: '{"number": 88}' })).line).toBeNull()
        expect(outcome(tool('completed')).line).toBeNull()
    })
})

describe('pretty', () => {
    it('indents JSON, and leaves anything else, a cut JSON included, as printed', () => {
        expect(pretty('{"a": [1]}')).toBe('{\n  "a": [\n    1\n  ]\n}')
        expect(pretty('{"a": [1')).toBe('{"a": [1')
        expect(pretty('42')).toBe('42')
        expect(pretty('PASS  2 tests')).toBe('PASS  2 tests')
    })

    it('keeps every value as written: a number past a double, an escape, an output already indented', () => {
        expect(pretty('{"id":12345678901234567890,"n":1.10}')).toBe('{\n  "id": 12345678901234567890,\n  "n": 1.10\n}')
        expect(pretty('["caf\\u00e9"]')).toBe('[\n  "caf\\u00e9"\n]')
        expect(pretty('{\n    "a": {}\n}')).toBe('{\n  "a": {}\n}')
    })
})

describe('findQueryOf', () => {
    it('trims the ends, keeping what is between them as typed', () => {
        expect(findQueryOf('  gh pr  view ')).toBe('gh pr  view')
        expect(findQueryOf(' \t ')).toBeNull()
        expect(findQueryOf('')).toBeNull()
    })
})

describe('hitsIn', () => {
    it('counts the lines of a row that hold the query, in either case, each line once', () => {
        const said = text('Reading the box.\nthe BOX and the box\nnothing here', null)
        expect(hitsIn(said, 'box')).toEqual({ row: 2, body: 0 })
        expect(hitsIn(said, 'box.\nthe')).toEqual({ row: 0, body: 0 })
    })

    it('reads thinking as it reads, its markers gone, and what an agent said as written', () => {
        expect(hitsIn(text('**fix** the `box` now', null, true), 'fix the box')).toEqual({ row: 1, body: 0 })
        expect(hitsIn(text('**fix** the box', null, true), '**fix')).toEqual({ row: 0, body: 0 })
        expect(hitsIn(text('**fix** the box', null), '**fix')).toEqual({ row: 1, body: 0 })
    })

    it("reads a tool call's row as shown, and its input and output as it opens to them", () => {
        const call = shell('gh pr view 88', '{"number": 88,\n"title": "Debounce search"}')
        // The row's command, and the output's pretty lines.
        expect(hitsIn(call, 'gh pr')).toEqual({ row: 1, body: 1 })
        expect(hitsIn(call, 'debounce')).toEqual({ row: 0, body: 1 })
        expect(hitsIn(call, '"number": 88')).toEqual({ row: 0, body: 1 })
        expect(hitsIn(tool('completed', { tool: 'github_get_pr' }), 'GET_PR')).toEqual({ row: 1, body: 0 })
        expect(hitsIn(tool('completed'), 'no output')).toEqual({ row: 0, body: 1 })
    })

    it('takes regex characters literally, and finds nothing in a model call', () => {
        const error: TranscriptEntry = {
            kind: 'error',
            at: null,
            name: 'APIError',
            message: 'retry (after 60s)',
            call: null,
        }
        expect(hitsIn(error, '(after')).toEqual({ row: 1, body: 0 })
        expect(hitsIn(error, 'a.i')).toEqual({ row: 0, body: 0 })
        expect(hitsIn(step(1, 'stop'), 'stop')).toEqual({ row: 0, body: 0 })
    })
})

describe('foldThought', () => {
    it('shows text up to one line over its lines whole, without the blank lines it ends on', () => {
        expect(readsAs(foldThought('a\nb\nc\nd\ne', 4).shown)).toBe('a\nb\nc\nd\ne')
        const line = [{ kind: 'text', text: 'one line' }]
        expect(foldThought('one line\n\n', 4)).toEqual({ lines: [line], shown: [line], hidden: 0 })
    })

    it('keeps the first lines of longer text, and counts the rest, without a blank line it ends the fold on', () => {
        expect(foldThought('a\nb\nc\nd\ne\nf', 4).hidden).toBe(2)
        expect(readsAs(foldThought('a\nb\nc\n\ne\nf', 4).shown)).toBe('a\nb\nc')
    })

    it('counts a long line as the lines it wraps to, and cuts it where a word ends', () => {
        const { shown, hidden } = foldThought('word '.repeat(200).trim(), 4)
        expect(hidden).toBe(6)
        expect(readsAs(shown).endsWith('word…')).toBe(true)
        expect(readsAs(shown).length).toBeLessThanOrEqual(400)
    })

    it('reads a line before it cuts it, so a run cut short keeps its setting and shows no marker', () => {
        const { shown } = foldThought(`**${'bold '.repeat(100).trim()}**`, 2)
        expect(shown[0]?.[0]?.kind).toBe('strong')
        expect(readsAs(shown)).not.toContain('*')
    })
})

describe('shownOutput', () => {
    it('is the output laid out, or says there is none', () => {
        expect(shownOutput(tool('completed', { output: '{"a":1}' }))).toBe(pretty('{"a":1}'))
        expect(shownOutput(tool('completed'))).toBe('no output')
    })
})

// What thinking's folded lines read as, a cut line's ellipsis among it.
const readsAs = (lines: readonly Line[]) => lines.map((line) => textOf(line)).join('\n')

const text = (value: string, call: number | null, reasoning = false): TranscriptEntry => ({
    kind: 'text',
    at: null,
    text: value,
    reasoning,
    cut: false,
    call,
})

const step = (call: number, reason = 'tool-calls', model: string | null = null): TranscriptStep => ({
    kind: 'step',
    at: null,
    reason,
    cost_usd: 0.1,
    tokens: 10,
    split: null,
    call,
    model,
})

describe('byCall', () => {
    it('gives each call after the first what its tools returned to the call before, and keeps its end apart', () => {
        const read = tool('completed', { tool: 'read', output: 'file', call: 1 })
        const failed = tool('error', { tool: 'read', output: 'not found', call: 1 })
        const early: TranscriptEntry = { kind: 'error', at: null, name: 'early', message: '', call: null }
        const { before, calls } = byCall([
            early,
            text('reading', 1),
            read,
            failed,
            step(1),
            text('done', 2),
            step(2, 'stop'),
        ])
        expect(before).toEqual([early])
        expect(calls).toEqual([
            { n: 1, returned: [], output: [text('reading', 1), read, failed], end: step(1) },
            { n: 2, returned: [read, failed], output: [text('done', 2)], end: step(2, 'stop') },
        ])
    })

    it('leaves a call the session ended in without an end', () => {
        const { calls } = byCall([text('one', 1), step(1), text('two', 2)])
        expect(calls.map((c) => [c.n, c.end])).toEqual([
            [1, step(1)],
            [2, null],
        ])
        expect(byCall([text('no calls marked', null)]).calls).toEqual([])
    })
})

describe('namedModels', () => {
    it('names a split run’s first call’s model, then each call’s whose model is not the call before’s', () => {
        const opus = 'anthropic/claude-opus-4-1'
        const sonnet = 'anthropic/claude-sonnet-4-5'
        const named = namedModels([
            text('reading', 1),
            step(1, 'tool-calls', opus),
            step(2, 'tool-calls', opus),
            // A call the session's record named no model for leaves the one before standing.
            step(3),
            step(4, 'tool-calls', sonnet),
            step(5, 'tool-calls', sonnet),
            step(6, 'stop', opus),
        ])
        expect([...named]).toEqual([
            [1, opus],
            [4, sonnet],
            [6, opus],
        ])
    })

    it('names none for a run one model served, whose calls the API names no model for', () => {
        expect(namedModels([text('one', 1), step(1), step(2, 'stop')]).size).toBe(0)
    })
})

describe('callLine', () => {
    it("is a call's first text, then its tools by name, counted, then its errors", () => {
        const [call] = byCall([
            text('thinking it over', 1, true),
            text('I will read\nboth files.', 1),
            tool('completed', { tool: 'read' }),
            tool('completed', { tool: 'read' }),
            tool('completed', { tool: 'bash' }),
            { kind: 'error', at: null, name: 'APIError', message: '', call: 1 },
        ]).calls
        expect(call && callLine(call)).toBe('I will read both files. · read ×2, bash · 1 runtime error')
    })
})

describe('sentTokens and wroteTokens', () => {
    it('count what a call was sent, cached or not, and what it wrote, reasoning included', () => {
        const split = { input: 10, cache_read: 300, cache_write: 20, output: 5, reasoning: 2 }
        expect([sentTokens(split), wroteTokens(split)]).toEqual([330, 7])
    })
})

// A call's end, sent `n` tokens: a quarter fresh, the rest read from the cache.
const sent = (call: number, n: number): TranscriptStep => ({
    ...step(call),
    split: { input: n / 4, cache_read: n - n / 4, cache_write: 0, output: 100, reasoning: 0 },
})

describe('contextShape', () => {
    const prompt = { text: 'x'.repeat(4000), truncated: false }

    it("splits the first call into canopy's prompt and the runtime's own, and shares a step up by characters", () => {
        const big = tool('completed', { input: '{}', output: 'y'.repeat(2998), call: 1 })
        const small = tool('completed', { input: '{}', output: 'y'.repeat(998), call: 1 })
        const entries = [text('ab', 1), small, big, sent(1, 12_000), text('done', 2), sent(2, 15_000)]
        const shape = contextShape(entries, prompt)
        expect(shape.prompt).toBe(1000)
        expect(shape.calls.map((c) => [c.n, c.sent, c.carried, c.added, c.step])).toEqual([
            [1, 12_000, 11_000, 1000, null],
            [2, 15_000, 12_000, 3000, 3000],
        ])
        // Largest first, each the share of the step its characters hold, linked by its place in the transcript.
        expect(shape.calls[1]?.additions.map((a) => [a.i, a.chars, a.tokens])).toEqual([
            [2, 3000, 2249],
            [1, 1000, 750],
            [0, 2, 1],
        ])
        expect(shape.peak?.n).toBe(2)
        expect(shape.largest?.call.n).toBe(2)
        expect(shape.largest?.addition.entry).toBe(big)
    })

    it('finds the largest addition across steps, not in the largest step', () => {
        const one = tool('completed', { output: 'a'.repeat(1000), call: 1 })
        const two = tool('completed', { output: 'b'.repeat(1000), call: 1 })
        const three = tool('completed', { output: 'c'.repeat(1000), call: 2 })
        const shape = contextShape([one, two, sent(1, 1000), three, sent(2, 5000), sent(3, 8000)], null)
        expect(shape.calls.map((c) => c.step)).toEqual([null, 4000, 3000])
        expect(shape.largest?.addition.entry).toBe(three)
        expect(shape.largest?.addition.tokens).toBe(3000)
    })

    it('adds nothing where the context shrank, and leaves a call the runtime counted none of empty', () => {
        const read = tool('completed', { output: 'file', call: 1 })
        const shape = contextShape([read, sent(1, 9000), sent(2, 7000), step(3), sent(4, 8000)], null)
        expect(shape.calls.map((c) => [c.sent, c.carried, c.added, c.step, c.additions.length])).toEqual([
            [9000, 9000, 0, null, 0],
            [7000, 7000, 0, -2000, 0],
            [null, 0, 0, null, 0],
            [8000, 8000, 0, null, 0],
        ])
        expect(shape.peak?.n).toBe(1)
        expect(shape.largest).toBeNull()
    })

    it('never sets the prompt above what the first call was sent, and has no peak without counts', () => {
        expect(contextShape([sent(1, 400)], prompt).calls[0]).toMatchObject({ carried: 0, added: 400 })
        expect(contextShape([text('hi', 1), step(1)], prompt).peak).toBeNull()
        expect(contextShape([text('before any call', null)], null).calls).toEqual([])
    })
})

describe('drawnRows', () => {
    const budget = { page: 100, step: 100 }

    it('draws every row of a transcript within a page, and a page of a longer one', () => {
        expect(drawnRows(12, 0, 0, budget)).toBe(12)
        expect(drawnRows(2000, 0, 0, budget)).toBe(100)
        expect(drawnRows(2000, 0, 0, TRANSCRIPT_BUDGET)).toBe(1000)
    })

    it('draws the rows a fold asked for, never more than there are', () => {
        expect(drawnRows(2000, 200, 0, budget)).toBe(200)
        expect(drawnRows(110, 200, 0, budget)).toBe(110)
    })

    it('draws on through a row the page was asked to show, past the rows asked for', () => {
        expect(drawnRows(2000, 0, 1500, budget)).toBe(1500)
        expect(drawnRows(2000, 200, 10, budget)).toBe(200)
    })
})

describe('moreLabel', () => {
    it("says how many rows or calls a fold holds back, and how many its step draws, in the diff's words", () => {
        expect(moreLabel(1, 'rows', TRANSCRIPT_BUDGET)).toBe('Show 1 more row')
        expect(moreLabel(60, 'calls', TRANSCRIPT_BUDGET)).toBe('Show 60 more calls')
        expect(moreLabel(1000, 'rows', TRANSCRIPT_BUDGET)).toBe('Show 1,000 more rows')
        expect(moreLabel(1800, 'rows', TRANSCRIPT_BUDGET)).toBe('Show 1,000 of 1,800 more rows')
    })
})
