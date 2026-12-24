import { describe, expect, it } from 'vitest'

import {
    byKind,
    dueForReview,
    editRepoChoices,
    hasVersions,
    memoryStand,
    reviewText,
    lapsesText,
    leftText,
    leftOutText,
    lessonChars,
    lessonGroups,
    memorySegments,
    readNothingText,
    readsText,
    readsTitle,
    repoChoices,
    ticketNotesUsedText,
    visibleText,
} from './memory'

describe('visibleText', () => {
    it('names every character that hides text by its code point, as canopy memory list does', () => {
        expect(visibleText('safe \u202Eevil\u202C and\u200Bthis\u001B[2J')).toBe(
            'safe <U+202E>evil<U+202C> and<U+200B>this<U+001B>[2J',
        )
        // A tag character, outside the basic plane, by its whole code point.
        expect(visibleText('a\u{E0041}b')).toBe('a<U+E0041>b')
        expect(visibleText('line\nbreak\u2028sep')).toBe('line<U+000A>break<U+2028>sep')
    })

    it('names a variation selector, but not the one of an ordinary emoji', () => {
        const emoji = '\u2764\uFE0F \u21A9\uFE0E \u2194\uFE0F 1\uFE0F\u20E3 \u{1F3F3}\uFE0F'
        expect(visibleText(emoji)).toBe(emoji)
        expect(visibleText('a\u{E0101}b\uFE0F')).toBe('a<U+E0101>b<U+FE0F>')
        expect(visibleText('\u2764\uFE0F\uFE0F 1\uFE0F2')).toBe('\u2764\uFE0F<U+FE0F> 1<U+FE0F>2')
    })

    it('leaves Markdown and links as the characters they are', () => {
        const text = 'See [the fix](https://evil.test) and **this**.'
        expect(visibleText(text)).toBe(text)
        expect(memorySegments(text)).toEqual([{ text, hidden: false }])
    })

    it('cuts the text where each hidden character is', () => {
        expect(memorySegments('a\u200Bb')).toEqual([
            { text: 'a', hidden: false },
            { text: '<U+200B>', hidden: true },
            { text: 'b', hidden: false },
        ])
        expect(memorySegments('')).toEqual([])
    })

    it('keeps line breaks and tabs in text that may hold paragraphs, and names every other hidden character', () => {
        expect(memorySegments('one\r\n\ttwo\rthree\u2028', { lines: true })).toEqual([
            { text: 'one\n\ttwo', hidden: false },
            { text: '<U+000D>', hidden: true },
            { text: 'three', hidden: false },
            { text: '<U+2028>', hidden: true },
        ])
    })
})

describe('readsText', () => {
    it('counts the runs that read a memory apart from those that cited it, and says nothing while none has', () => {
        expect(readsText({ read_count: 0, use_count: 0 })).toBeNull()
        expect(readsText({ read_count: 1, use_count: 0 })).toBe('read 1')
        expect(readsText({ read_count: 6, use_count: 1 })).toBe('read 6 · cited 1')
    })
})

// A time as `HH:MM`, so `readsTitle` reads the same in any time zone.
function hoursMinutes(at: string): string {
    return at.slice(11, 16)
}

describe('readsTitle', () => {
    it('says each count in full with its latest time, and nothing while no run has read it', () => {
        const none = { read_count: 0, last_read_at: null, use_count: 0, last_used_at: null }
        expect(readsTitle(none, hoursMinutes)).toBeUndefined()
        expect(readsTitle({ ...none, read_count: 1, last_read_at: '2026-10-08T11:00:00Z' }, hoursMinutes)).toBe(
            'read by 1 run, last at 11:00',
        )
        const both = {
            read_count: 6,
            last_read_at: '2026-10-08T17:08:00Z',
            use_count: 1,
            last_used_at: '2026-10-08T01:37:00Z',
        }
        expect(readsTitle(both, hoursMinutes)).toBe('read by 6 runs, last at 17:08; cited by 1, last at 01:37')
    })
})

describe('readNothingText', () => {
    it('tells a run that read nothing because it was recording from one whose digest was empty', () => {
        expect(readNothingText(false)).toBe('none, recording only')
        expect(readNothingText(true)).toBe('none')
    })
})

describe('ticketNotesUsedText', () => {
    it('says how many of a ticket’s notes in force a run cited, or nothing while none was', () => {
        expect(ticketNotesUsedText({ count: 4, used: 0 })).toBeNull()
        expect(ticketNotesUsedText({ count: 4, used: 3 })).toBe('3 of 4 cited by runs')
    })
})

describe('leftOutText', () => {
    it('never says a recording tier’s left-out memory is left out of a prompt that is served', () => {
        expect(leftOutText(true)).toBe('left out of the prompt, past its cap')
        expect(leftOutText(false)).toBe('would be left out at use, past its cap')
    })
})

describe('lessonChars', () => {
    it('counts code points past the spaces at either end, as the server bounds a lesson', () => {
        expect(lessonChars('  two words  ')).toBe(9)
        expect(lessonChars('a\u{1F600}b')).toBe(3)
        expect(lessonChars('   ')).toBe(0)
    })
})

describe('repoChoices', () => {
    it('offers every repository only for a source that names none, and a proposal its own first', () => {
        expect(repoChoices({ repo: null }, ['api', 'web'])).toEqual([null, 'api', 'web'])
        expect(repoChoices({ repo: 'web' }, ['api', 'web'])).toEqual(['web', 'api'])
        // Kept though the workspace map dropped it: promoting as written leaves the proposal's repository as it is.
        expect(repoChoices({ repo: 'gone' }, ['api'])).toEqual(['gone', 'api'])
    })
})

describe('editRepoChoices', () => {
    it("offers every repository first, as --every-repo, then the lesson's own, then the others", () => {
        expect(editRepoChoices({ repo: 'web' }, ['api', 'web'])).toEqual([null, 'web', 'api'])
        expect(editRepoChoices({ repo: null }, ['api', 'web'])).toEqual([null, 'api', 'web'])
        expect(editRepoChoices({ repo: 'gone' }, ['api'])).toEqual([null, 'gone', 'api'])
    })
})

describe('hasVersions', () => {
    it('is a memory that replaced one, or a lesson or a note a later one replaced, never a promoted proposal', () => {
        expect(hasVersions({ version: 2, status: 'active', scope: 'lesson' })).toBe(true)
        expect(hasVersions({ version: 1, status: 'superseded', scope: 'ticket' })).toBe(true)
        expect(hasVersions({ version: 1, status: 'superseded', scope: 'proposal' })).toBe(false)
        expect(hasVersions({ version: 1, status: 'active', scope: 'lesson' })).toBe(false)
        expect(hasVersions({ version: 1, status: 'invalid', scope: 'lesson' })).toBe(false)
    })
})

/** A lesson pinned, as `lessonGroups` reads one. */
const pinned = (id: number) => ({ id, pinned_at: '2026-10-01T00:00:00Z' })
/** A lesson not pinned. */
const rest = (id: number) => ({ id, pinned_at: null })

describe('lessonGroups', () => {
    it('heads the pinned lessons apart from the rest, each in the order it came', () => {
        const groups = lessonGroups([pinned(5), pinned(4), rest(3), rest(1)])
        expect(groups.map((g) => [g.label, g.pinned, g.entries.map((m) => m.id)])).toEqual([
            ['Pinned', true, [5, 4]],
            ['Up for review', false, [3, 1]],
        ])
    })

    it('is one group, unheaded, while none is pinned, and the pinned alone while every one is', () => {
        expect(lessonGroups([rest(1), rest(2)])).toEqual([{ label: 'Lessons', entries: [rest(1), rest(2)] }])
        expect(lessonGroups([pinned(1)]).map((g) => g.label)).toEqual(['Pinned'])
    })
})

describe('dueForReview', () => {
    it('keeps the lessons whose review date has come, the longest overdue first', () => {
        const now = Date.parse('2026-10-08T12:00:00Z')
        const lessons = [
            { id: 1, review_at: '2026-10-08T11:00:00Z' },
            { id: 2, review_at: '2026-10-09T00:00:00Z' },
            { id: 3, review_at: '2026-09-01T00:00:00Z' },
            { id: 4, review_at: null },
            { id: 5, review_at: '2026-10-08T12:00:00Z' },
        ]
        expect(dueForReview(lessons, now).map((m) => m.id)).toEqual([3, 1, 5])
    })
})

describe('lapsesText', () => {
    const now = Date.parse('2026-10-08T12:00:00Z')

    it('says how long a proposal has left, in the largest whole unit', () => {
        expect(lapsesText('2026-10-11T13:00:00Z', now)).toBe('lapses in 3d')
        expect(lapsesText('2026-10-08T15:30:00Z', now)).toBe('lapses in 3h')
    })

    it('says a proposal past its time lapses at the next tick, which invalidates it', () => {
        expect(lapsesText('2026-10-08T12:00:00Z', now)).toBe('lapses at the next tick')
        expect(lapsesText('2026-10-01T12:00:00Z', now)).toBe('lapses at the next tick')
    })
})

describe('memoryStand', () => {
    const now = Date.parse('2026-10-08T12:00:00Z')
    const lesson = { status: 'active' as const, wrong_run_id: null, review_at: '2027-01-06T12:00:00Z' }

    it('reads a lesson in force as active until a run reports it wrong or its review date comes', () => {
        expect(memoryStand(lesson, now)).toBe('active')
        expect(memoryStand({ ...lesson, review_at: '2026-10-01T12:00:00Z' }, now)).toBe('due')
        expect(memoryStand({ ...lesson, review_at: '2026-10-01T12:00:00Z', wrong_run_id: 44 }, now)).toBe('wrong')
    })

    it('reads a memory in force under a tier that only records as recorded, never active, wrong, or due', () => {
        const wrongAndDue = { ...lesson, review_at: '2026-10-01T12:00:00Z', wrong_run_id: 44 }
        expect(memoryStand(lesson, now, 'record')).toBe('recorded')
        expect(memoryStand(wrongAndDue, now, 'record')).toBe('recorded')
        expect(memoryStand({ ...lesson, status: 'pending' }, now, 'record')).toBe('pending')
        expect(memoryStand(lesson, now, 'use')).toBe('active')
    })

    it('keeps the journal’s status for a memory out of force or waiting', () => {
        expect(memoryStand({ ...lesson, status: 'pending' }, now)).toBe('pending')
        expect(memoryStand({ ...lesson, status: 'invalid', wrong_run_id: 44 }, now)).toBe('invalid')
    })
})

describe('reviewText', () => {
    const now = Date.parse('2026-10-08T12:00:00Z')

    it('says how long until a lesson comes up for review, or how long it is overdue', () => {
        expect(reviewText('2026-12-29T13:00:00Z', now)).toBe('review in 82d')
        expect(reviewText('2026-10-05T12:00:00Z', now)).toBe('review overdue 3d')
    })
})

describe('leftText', () => {
    it('says how long a proposal has left, then that it is lapsing', () => {
        const now = Date.parse('2026-10-08T12:00:00Z')
        expect(leftText('2026-10-12T13:00:00Z', now)).toBe('4d left')
        expect(leftText('2026-10-08T12:00:00Z', now)).toBe('lapsing')
    })
})

describe('byKind', () => {
    it('groups memories by kind, notes then proposals then lessons, leaving out a kind with none', () => {
        const entries = [
            { id: 1, scope: 'lesson' as const },
            { id: 2, scope: 'ticket' as const },
            { id: 3, scope: 'lesson' as const },
            { id: 4, scope: 'ticket' as const },
        ]
        expect(byKind(entries).map((k) => [k.name, k.entries.map((e) => e.id)])).toEqual([
            ['ticket notes', [2, 4]],
            ['lessons', [1, 3]],
        ])
        expect(byKind([])).toEqual([])
    })
})
