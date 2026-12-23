// The pages under Reports, as the nav lists them and the reports page's cards open them: one name and one hint each.

/** A page under Reports: where it is, its name, and what it holds, the nav's tooltip and its card's on the home. */
export interface ReportPage {
    /** Its route. */
    to:
        | '/reports/spend'
        | '/reports/checklist'
        | '/reports/health'
        | '/reports/ci'
        | '/reports/connectors'
        | '/reports/reviews'
        | '/reports/plans'
        | '/reports/trials'
        | '/reports/skills'
        | '/reports/tools'
        | '/reports/changes'
    /** Its name. */
    label: string
    /** What it holds, for an operator who does not know it yet. */
    hint: string
}

/** The pages under Reports, in the nav's order. */
export const REPORT_PAGES = [
    {
        to: '/reports/spend',
        label: 'Spend',
        hint: 'What agent runs cost over the last 24 hours, 7 days, or 30 days',
    },
    {
        to: '/reports/checklist',
        label: 'Checklist',
        hint: "How workers answered each repository's checklist, item by item, over the last days",
    },
    {
        to: '/reports/health',
        label: 'Health',
        hint: "How the last days' runs ended, the newest failures, and what the guards refused",
    },
    {
        to: '/reports/ci',
        label: 'CI',
        hint: 'Which checks fail, what fixing them cost, and whether flaky kicks worked',
    },
    {
        to: '/reports/connectors',
        label: 'Connectors',
        hint: "How each source's runs ended, how long they took, and how fresh what it read is",
    },
    {
        to: '/reports/reviews',
        label: 'Reviews',
        hint: "Who reviews, how soon first reviews come, the feedback rounds, and canopy's reviewer",
    },
    {
        to: '/reports/plans',
        label: 'Plans',
        hint: 'How plans were approved, by the planner or by you, and whether their PRs needed a resume',
    },
    {
        to: '/reports/trials',
        label: 'Trials',
        hint: "A model trial's arms against its control: runs, resumes, failed runs, and cost per ticket, by plan size",
    },
    {
        to: '/reports/skills',
        label: 'Skills',
        hint: 'Which skills each agent is offered, which it loads, and what their front matter costs every call',
    },
    {
        to: '/reports/tools',
        label: 'Tools',
        hint: 'Which MCP servers and tools each agent is offered, which it calls, and what their calls return',
    },
    {
        to: '/reports/changes',
        label: 'Changes',
        hint: 'What changed of the settings, models, and definitions, and the figures before a day against those after',
    },
] as const satisfies readonly ReportPage[]
