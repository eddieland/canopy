import { useState } from 'react'

import { inPage } from '@/lib/in-page'

/**
 * How a transcript is shown: By call, Thinking only, or every event in order, its search, and the row last shown. A
 * page holds it to show a row from outside the panel, as the Run panel's `ended on` does; else the panel holds its own.
 */
export interface TranscriptView {
    /** Whether By call is on. */
    grouped: boolean
    /** Turns By call on or off; on, it turns Thinking off, as the two are different views of the same events. */
    setGrouped: (grouped: boolean) => void
    /** Whether Thinking is on: the events in order, but only the agent's thinking among them. */
    thinking: boolean
    /** Turns Thinking on or off; on, it turns By call off. */
    setThinking: (thinking: boolean) => void
    /** The search as typed. */
    typed: string
    /**
     * The search the rows are drawn for: `typed`, set in a transition after it (`inPage`), so a long transcript is
     * searched behind the field and typing never waits on it.
     */
    found: string
    /** Sets the search, and then, behind it, what the rows are drawn for. */
    setTyped: (typed: string) => void
    /** The row last shown, by its place in the log; each showing a round, so showing it again scrolls again. */
    target: { i: number; round: number } | null
    /**
     * Shows the entry at place `i`: in order, unfiltered, and unsearched, where every row is, opened, scrolled to, and
     * marked.
     */
    show: (i: number) => void
}

/** A transcript's view, held where it is called: by the page to show a row from outside the panel. */
export function useTranscriptView(): TranscriptView {
    const [grouped, setGroupedNow] = useState(false)
    const [thinking, setThinkingNow] = useState(false)
    const [typed, setTypedNow] = useState('')
    const [found, setFound] = useState('')
    const [target, setTarget] = useState<{ i: number; round: number } | null>(null)
    const setGrouped = (next: boolean) => {
        setGroupedNow(next)
        if (next) {
            setThinkingNow(false)
        }
    }
    const setThinking = (next: boolean) => {
        setThinkingNow(next)
        if (next) {
            setGroupedNow(false)
        }
    }
    const setTyped = (next: string) => {
        setTypedNow(next)
        inPage(() => setFound(next))
    }
    const show = (i: number) => {
        setGroupedNow(false)
        setThinkingNow(false)
        setTypedNow('')
        setFound('')
        setTarget((t) => ({ i, round: (t?.round ?? 0) + 1 }))
    }
    return { grouped, setGrouped, thinking, setThinking, typed, found, setTyped, target, show }
}
