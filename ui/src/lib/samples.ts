// What a sample can say, as every report shows it: the rule is the server's (`canopy.core.samples`), and so is the
// threshold, so a page never reads a rate from three runs that another calls too few.

/** Under how many samples a median, a rate, or a difference says too little: `THIN_BELOW` in `canopy.core.samples`. */
export const THIN_BELOW = 10

/** Whether `n` samples are too few to say anything from. */
export function isThin(n: number): boolean {
    return n < THIN_BELOW
}

/** What stands in place of a figure of `n` samples, too few of them: `too few to say (3)`. */
export function thinText(n: number): string {
    return `too few to say (${n})`
}
