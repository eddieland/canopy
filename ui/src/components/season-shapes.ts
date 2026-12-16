/**
 * Shapes more than one of the seasons' drawings share (src/components/season-scenes.tsx,
 * src/components/season-logo.tsx): a wire hung in swags, and a snowflake.
 */

/** A point in a drawing, across and down. */
export type Point = readonly [x: number, y: number]

/** A wire's swag: its two ends and the point it sags toward. */
export type Swag = readonly [from: Point, bend: Point, to: Point]

/** A point on a swag, `t` of the way along the curve from its first end to its second. */
export function along([from, bend, to]: Swag, t: number): Point {
    const u = 1 - t
    return [
        u * u * from[0] + 2 * u * t * bend[0] + t * t * to[0],
        u * u * from[1] + 2 * u * t * bend[1] + t * t * to[1],
    ]
}

/** The path of a wire hung in swags, end to end. */
export function wire(swags: readonly Swag[]): string {
    return swags.map(([from, bend, to]) => `M${from.join(' ')} Q${bend.join(' ')} ${to.join(' ')}`).join(' ')
}

/** A six-armed snowflake, centered on 0 0, a unit from its center to each arm's tip. */
export const FLAKE = [
    'M0 -1 L0 1 M-0.87 -0.5 L0.87 0.5 M-0.87 0.5 L0.87 -0.5',
    'M-0.3 -0.8 L0 -0.55 L0.3 -0.8 M-0.3 0.8 L0 0.55 L0.3 0.8',
].join(' ')
