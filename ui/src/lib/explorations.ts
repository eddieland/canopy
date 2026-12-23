import type { ExplorationStanding, ExplorationSummary, RunState } from '@/api/types'

/** Where an exploration stands as its pages show it: the run state it is colored as, and the word it reads. */
export interface ExplorationLook {
    /** The run state whose dot and color it wears. */
    state: RunState
    /** What the row says, in the operator's words. */
    word: string
}

/**
 * Each standing's look, written out so a new standing fails the type check until it has one. An open one is alive, so
 * it wears the running color; stuck and spent both wait on the operator, their advice or a larger budget, so they
 * wear the blocked color; done and stopped read as a run's are.
 */
export const EXPLORATION_LOOK: Record<ExplorationStanding, ExplorationLook> = {
    open: { state: 'running', word: 'open' },
    stuck: { state: 'blocked', word: 'stuck' },
    done: { state: 'done', word: 'done' },
    spent: { state: 'blocked', word: 'budget spent' },
    stopped: { state: 'stopped', word: 'stopped' },
}

/** The command that opens an exploration, which only the operator's shell does: it names paths on their machine. */
export const OPEN_COMMAND = 'canopy exploration open "QUESTION" --source NAME=PATH'

/** What an exploration used of its budget, `9 of 20 rounds`, with its dollars once any are known or bounded. */
export function budgetText(exploration: ExplorationSummary): string {
    const rounds = `${exploration.rounds} of ${exploration.max_rounds} rounds`
    if (exploration.max_cost_usd !== null) {
        return `${rounds}, $${exploration.cost_usd.toFixed(2)} of $${exploration.max_cost_usd.toFixed(2)}`
    }
    return exploration.cost_usd > 0 ? `${rounds}, $${exploration.cost_usd.toFixed(2)}` : rounds
}

/**
 * A brief's Markdown as its page lays it out: each heading one level up. canopy writes a brief's sections as second
 * headings, for a file read alone, and the page's panel already names the brief, so there they follow the panel's own
 * heading with no level skipped. canopy escapes what the model wrote, so only its own lines start with `##`.
 */
export function briefOnPage(markdown: string): string {
    return markdown.replaceAll(/^#(?=#{1,5} )/gmu, '')
}
