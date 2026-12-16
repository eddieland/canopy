---
target: trial chip on a ticket page
total_score: 21
max_score: 36
na_heuristics: 9
p0_count: 0
p1_count: 1
target_identity: "file:/workspace/canopy/ui/src/components/ticket-trial.tsx"
target_fingerprint: "sha256:83a9b6da49cdf541af2851177a43ec5ddf9f94b01cd3d41ab246074ec97e167f"
target_path: /workspace/canopy/ui/src/components/ticket-trial.tsx
timestamp: 2026-12-16T21-03-22Z
slug: ui-src-components-ticket-trial-tsx
---

Method: dual-agent (A: design review · B: detector + browser)

## Design Health Score (trial chip, scoped to this feature)

| # | Heuristic | Score | Key Issue |
|---|-----------|-------|-----------|
| 1 | Visibility of System Status | 3 | Clear on the ticket page; absent on run pages and the tickets list |
| 2 | Match System / Real World | 2 | Tip opens with a config key; "the workers' model trial's control" |
| 3 | User Control and Freedom | 2 | Nothing leads from the chip to the report or the override |
| 4 | Consistency and Standards | 3 | Follows Chip/Tip; the sibling `private` chip uses title + sr-only, not a Tip |
| 5 | Error Prevention | 1 | Worker model picker says nothing of the draw; an override silently skews the trial |
| 6 | Recognition Rather Than Recall | 2 | `trial arm` names no model; control never names its baseline |
| 7 | Flexibility and Efficiency | 2 | Report command uncopyable, wraps mid-date; no filter by trial |
| 8 | Aesthetic and Minimalist Design | 3 | Chip right-sized; tip ~50 words |
| 9 | Error Recovery | n/a | The feature reports no errors |
| 10 | Help and Documentation | 3 | Guide section is plain and good |
| **Total** | | **21/36** | **Acceptable** |

## Priority Issues

- [P1] Override after a draw: self-contradicting tip, no warning in the picker where the override is set.
- [P2] Trial invisible on a run's page (MODEL field) and the tickets list.
- [P2] Tip's first line repeats the worker row's config path; meaning should lead; date wraps mid-token.
- [P3] Mock: arm model equals what the control's runtime default served; no override-after-draw ticket.

Detector: 0 findings. Overlay blocked by the app's CSP. Contrast passes (6.49:1 dark, 4.92:1 light).
