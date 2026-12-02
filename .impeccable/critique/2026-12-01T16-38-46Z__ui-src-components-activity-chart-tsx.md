---
target: Who did what by day panel on the Reviews report
total_score: 27
max_score: 40
na_heuristics: 
p0_count: 0
p1_count: 2
target_identity: "file:/workspace/canopy/ui/src/components/activity-chart.tsx"
target_fingerprint: "sha256:06209a612fdd652b182a9b458bd6d6c17a5d21ee61582fbd4cd3b2cdfc582d7c"
target_path: /workspace/canopy/ui/src/components/activity-chart.tsx
timestamp: 2026-12-01T16-38-46Z
slug: ui-src-components-activity-chart-tsx
---

Method: dual-agent (A: design review · B: detector and browser evidence)

## Design Health Score: 27/40 (Acceptable)

| # | Heuristic | Score | Key issue |
|---|---|---|---|
| 1 | Visibility of system status | 3 | Toasts confirm each save with the file name. |
| 2 | Match with the real world | 3 | "commented" and "reviewed with comments" are near-twins. |
| 3 | User control and freedom | 3 | Escape closes the menu and returns focus. |
| 4 | Consistency and standards | 2 | Day axis does not line up with "First reviews by day" above; no peak readout; exported bars square. |
| 5 | Error prevention | 3 | Copy hidden where the clipboard is unavailable. |
| 6 | Recognition rather than recall | 2 | Scale is a sentence in the far corner; totals column has no heading. |
| 7 | Flexibility and efficiency | 2 | Bars and names are dead ends. |
| 8 | Aesthetic and minimalist design | 3 | At 7 days a wide empty field with a few blocks at the right edge. |
| 9 | Error recovery | 3 | Raw error in the toast; adequate. |
| 10 | Help and documentation | 3 | Nothing explains "N others". |

## Design Specificity Verdict

Authored for this product. Weakest where it departs from DayChart's promises: the scale is a sentence in a corner and
the exported picture is a plainer cousin of the page. Detector: zero findings in activity-chart.tsx, chart-export.tsx,
reports.reviews.tsx. Overlay injection blocked by the page's CSP. Contrast, text size, bar size, axis overlap, and
keyboard checks pass in both themes; answer-na on light has the thinnest margin (3.87:1).

## Priority Issues

- [P1] One busy day flattens the whole chart: a 41-comment day turns every other bar into a 2px line. Fix: floor of
  about 4px a unit and cap the scale near the 95th percentile with a break mark and number, in activity-chart.tsx and
  activitySvg. Command: /impeccable harden
- [P1] The scale is not legible where it is read: the "tallest bar" sentence is bottom-right, and the export omits it.
  Fix: a readout over the peak bar as DayChart does, and add it to activityCaption. Command: /impeccable clarify
- [P2] The two stacked day charts do not share an x-axis at 7 days. Fix: cap and centre the lane plot by DayChart's
  rule. Command: /impeccable layout
- [P2] Accessibility: a clipped lane name (Clipped in Lane) is a focus stop inside the aria-hidden chart; the sr-only
  copy of the table in ChartTable has no accessible name while closed (shared component, other charts unchecked).
  Command: /impeccable audit
- [P3] Polish: "1 other" lane with nine reviewers; export legend gaps uneven, square bars, "Oct 8" overhangs, totals
  unheaded, tiny segments can outgrow BAR_ROOM; lane names indented 12px past the legend. Command: /impeccable polish

## Persona Red Flags

Alex: bars and names lead nowhere; no direct copy; table scrolls inside a scroll; table newest first, chart oldest first.
Sam: stray focus stop; unnamed table; approved vs asked-for-changes by hue alone; bar values only in a mouse title.

## Minor Observations

Lane total is the only bright ink; empty cells have a hover wash; Export button is 24px tall; the shell scrolls
sideways at 420px on every page.

## Questions to Consider

Is red right for a coworker asking for changes? Would PRs per lane serve better than counts? Does a 30-column lane
earn its width over the "Who reviews" table?
