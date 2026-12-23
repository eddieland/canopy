// The side nav's sections, each with a color of its own (ui/DESIGN.md, "Tokens"). A section's color is identity,
// never state: it marks the nav's icons, its highlight and active label, and the trail over each page, and nothing in
// the data.

/**
 * Every section, by its path, in the nav's order: by how often the operator opens it, so what they work in is at the
 * top and what they check now and then is lower down. Settings is last and out of the nav: the rail's foot opens it.
 * Tickets, Tasks, Epics, and Chores open under Work in the nav (`shell/nav.tsx`), and keep their names, colors, and
 * trails on their own pages; Explorations, beside them there, is a page of Tasks'. Work wears Tickets' color, as most
 * of what it lists is one.
 * The header's aurora (`index.css`) runs through the sections' colors in this order: a change here changes it too.
 */
export const SECTIONS = [
    '/attention',
    '/work',
    '/tickets',
    '/tasks',
    '/epics',
    '/pull-requests',
    '/workspace',
    '/chores',
    '/reports',
    '/memory',
    '/settings',
] as const

/** One section of the nav, by its path. */
export type Section = (typeof SECTIONS)[number]

/** Each section's name: its nav item's label and the first step of the trail over its pages. */
export const SECTION_LABEL: Record<Section, string> = {
    '/attention': 'Attention',
    '/work': 'Work',
    '/workspace': 'Workspace',
    '/tickets': 'Tickets',
    '/tasks': 'Tasks',
    '/epics': 'Epics',
    '/pull-requests': 'Pull requests',
    '/chores': 'Chores',
    '/reports': 'Reports',
    '/memory': 'Memory',
    '/settings': 'Settings',
}

// Full class names, written out, so Tailwind finds them. One entry per section; the types make a missing one an error.

/** Each section's color as text: its icon, its nav label while it is shown, and the label over its pages. */
export const SECTION_TEXT: Record<Section, string> = {
    '/attention': 'text-section-attention',
    '/work': 'text-section-tickets',
    '/workspace': 'text-section-workspace',
    '/tickets': 'text-section-tickets',
    '/tasks': 'text-section-tasks',
    '/epics': 'text-section-epics',
    '/pull-requests': 'text-section-pull-requests',
    '/chores': 'text-section-chores',
    '/reports': 'text-section-reports',
    '/memory': 'text-section-memory',
    '/settings': 'text-section-settings',
}

/** Each section's color as `--section-hue`, for what draws in it from a palette's token, such as a title's drop. */
export const SECTION_HUE: Record<Section, string> = {
    '/attention': '[--section-hue:var(--section-attention)]',
    '/work': '[--section-hue:var(--section-tickets)]',
    '/workspace': '[--section-hue:var(--section-workspace)]',
    '/tickets': '[--section-hue:var(--section-tickets)]',
    '/tasks': '[--section-hue:var(--section-tasks)]',
    '/epics': '[--section-hue:var(--section-epics)]',
    '/pull-requests': '[--section-hue:var(--section-pull-requests)]',
    '/chores': '[--section-hue:var(--section-chores)]',
    '/reports': '[--section-hue:var(--section-reports)]',
    '/memory': '[--section-hue:var(--section-memory)]',
    '/settings': '[--section-hue:var(--section-settings)]',
}

/** Each section's color as a tint: the nav's highlight on the section shown, under its label in that color. */
export const SECTION_TINT: Record<Section, string> = {
    '/attention': 'bg-section-attention/24',
    '/work': 'bg-section-tickets/24',
    '/workspace': 'bg-section-workspace/24',
    '/tickets': 'bg-section-tickets/24',
    '/tasks': 'bg-section-tasks/24',
    '/epics': 'bg-section-epics/24',
    '/pull-requests': 'bg-section-pull-requests/24',
    '/chores': 'bg-section-chores/24',
    '/reports': 'bg-section-reports/24',
    '/memory': 'bg-section-memory/24',
    '/settings': 'bg-section-settings/24',
}

/** Each section's color as a solid fill: the bar down the nav highlight's left edge. */
export const SECTION_FILL: Record<Section, string> = {
    '/attention': 'bg-section-attention',
    '/work': 'bg-section-tickets',
    '/workspace': 'bg-section-workspace',
    '/tickets': 'bg-section-tickets',
    '/tasks': 'bg-section-tasks',
    '/epics': 'bg-section-epics',
    '/pull-requests': 'bg-section-pull-requests',
    '/chores': 'bg-section-chores',
    '/reports': 'bg-section-reports',
    '/memory': 'bg-section-memory',
    '/settings': 'bg-section-settings',
}
