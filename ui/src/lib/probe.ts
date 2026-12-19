/** Probe for issue 2740, not to be merged: adds a line to the e2e probe's log, where a test set one up. */
export function probe(message: string): void {
    const w = globalThis as unknown as { __log?: string[] }
    w.__log?.push(`${performance.now().toFixed(1)} ${message}`)
}
