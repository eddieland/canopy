// A token's color as a file outside the page reads it (a saved chart, a saved diagram's surface). Tokens are written
// in oklch, which a saved SVG's other readers (an editor, a slide tool) may not read, so the color is painted on a
// pixel and read back.

/**
 * `token`, a custom property of the page's root such as `--surface`, in the theme the page shows now, as `#rrggbb`;
 * as written where the browser cannot paint it.
 */
export function tokenHex(token: string): string {
    const written = getComputedStyle(document.documentElement).getPropertyValue(token).trim()
    const context = document.createElement('canvas').getContext('2d', { willReadFrequently: true })
    if (context === null) {
        return written
    }
    context.fillStyle = written
    context.fillRect(0, 0, 1, 1)
    const [red = 0, green = 0, blue = 0] = context.getImageData(0, 0, 1, 1).data
    return `#${[red, green, blue].map((channel) => channel.toString(16).padStart(2, '0')).join('')}`
}
