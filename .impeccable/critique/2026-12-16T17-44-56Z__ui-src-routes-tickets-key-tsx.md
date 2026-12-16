---
target: ticket page drafts
total_score: 21
max_score: 40
na_heuristics: 
p0_count: 1
p1_count: 1
target_identity: "file:/home/user/canopy/ui/src/routes/tickets.$key.tsx"
target_fingerprint: "sha256:5124f9fc28894eb553f32504a5c39fd10f1441c985cd97c2ed5e95fc6f5b1fa0"
target_path: /home/user/canopy/ui/src/routes/tickets.$key.tsx
timestamp: 2026-12-16T17-44-56Z
slug: ui-src-routes-tickets-key-tsx
---

Method: dual-agent (A: design review · B: detector and browser)

Target: "Drafts for the ticket" on the ticket page (TicketDrafts in tickets.$key.tsx), seen with three injected drafts
on mock ABC-099.

## Design Health Score: 21/40 (Acceptable)

| # | Heuristic | Score | Key Issue |
|---|---|---|---|
| 1 | Visibility of system status | 2 | Nothing at the top of the page says drafts wait; header count includes dropped drafts |
| 2 | Match system / real world | 3 | Send/Edit/Drop plain; "run:45 1" cryptic |
| 3 | User control and freedom | 2 | Undo on Drop; Send final while part of its text is hidden |
| 4 | Consistency and standards | 2 | Breaks the page's own "what waits leads" rule, the attention item's order, and the measure rule |
| 5 | Error prevention | 1 | Operator can Send text whose right half is covered by the sticky Conversation |
| 6 | Recognition rather than recall | 2 | Draft sits far from the question it answers |
| 7 | Flexibility and efficiency | 1 | 74 Tab stops to the first Send; no shortcut |
| 8 | Aesthetic and minimalist | 2 | Dropped draft is the panel's biggest block; lines run ~1035px |
| 9 | Error recovery | 3 | Notice plus toast in the CLI's words |
| 10 | Help and documentation | 3 | CLI command on hover; guide |

## Design Specificity

Card is canopy's own (blocked border, hash, "To <issue>" as text, CLI on hover). Placement is a generic "full-width row
at the bottom". Detector: 0 findings from the CLI (regex-only on .tsx, so an undercount). Overlay: blocked by the page's
CSP; a CSP-bypassed run found nested-cards x4 (draft cards in the panel) and dark-glow on primary buttons (design-system
glow, likely false positive); gradient-text and marquee are the shell's.

## Priority Issues

1. [P0] From 2xl (1536px), the sticky Conversation covers the drafts row: ~41% of the panel at 1720x1000 (822x563px),
   ~32% at 2560. No scroll position shows it whole at 1720. Buttons sit left and stay clear; the right half of each
   draft's text is hidden. Fix: take TicketDrafts out of the full-width last row (verified). /impeccable layout
2. [P1] Waiting drafts sit at the page's foot (67.8% down the scroll), with no sign at the top. Fix: while one waits,
   drafts lead the left column beside the Conversation, settled on load as planLeads is; description adds "N drafts
   waiting on you"; count is waiting ones in status-blocked. /impeccable layout
3. [P2] Draft text runs past 1000px, against DESIGN.md's max-w-3xl measure for prose in a panel. Fix: hold DraftCard's
   text to max-w-3xl (also fixes PR and drafts pages). /impeccable typeset
4. [P2] Dropped, sent, and superseded drafts show in full at equal weight. Fix: list waiting drafts; fold the rest into
   one quiet row. /impeccable distill
5. [P3] Each draft is an unnamed article with no heading; Send buttons are identical to a screen reader. Fix: h3 header,
   aria-labelledby, described Send. /impeccable harden

## Persona Red Flags

- Alex: 74 Tab stops to Send; no jump key; must scroll past history; must resize to read covered text.
- Sam: heading navigation skips every draft; identical "Send, Edit, Drop" repeated; panel last in reading order;
  strike-through carries no "deleted" meaning.
- Operator (1720px, dark, all day): opens the ticket to answer it and must hunt for drafts; wants the draft beside the
  question it answers.

## Minor Observations

- "run:45 1" reads as stray; "run:45 · draft 1".
- Label "Drafts for the ticket" names a cut; DESIGN.md asks for the noun, "Drafts".
- Issue URL and hash repeat per card; deliberate safety facts, could be quieter.

## Questions to Consider

- Should a draft answering a blocked question sit by that question, or link from it?
- Do sent and dropped drafts belong on this page at all, or on the run's page?
- If drafts lived behind a popup, what happens to one left unsent for three days?

## On the popup

- Centred Dialog: rejected. Hides the Conversation the draft answers; DESIGN.md keeps Dialog for key-started actions and
  "Leave this page?".
- Side Sheet from a chip: rejected as home; covers the Conversation column and hides what waits. Keep the chip idea as a
  signal.
- Outbox in the Conversation: rejected; that panel promises "never on the ticket", and drafts post on the ticket.
- Left column, leading while one waits: recommended.
- Out of the full-width row: ship now as the P0 floor.
