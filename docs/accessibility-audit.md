# Accessibility audit (Milestone K)

Target: WCAG 2.2 level AA (RGAA 4 follows it). Date: 2026-12-09. Screens: every
route of the web app in English, light and dark themes, at 1280 px and 320 px wide.

## Automated, on every CI run

- `e2e/accessibility.spec.ts` (Playwright) visits the main screens as an admin, and
  the sign-in, sign-up and password reset pages signed out. It checks:
  one `h1` and no skipped heading levels (1.3.1, 2.4.6), an accessible name for every
  control (4.1.2), target size or spacing of 24 px (2.5.8), images with text
  alternatives (1.1.1), the page language (3.1.1), and no horizontal page scrolling at
  320 px (1.4.10).
- `src/lib/contrast.test.ts` checks every text colour pair at 4.5:1 and focus rings,
  input borders and the chart colour at 3:1, in both themes (1.4.3, 1.4.11).
- Component tests use roles and labels (Testing Library), so unlabelled controls fail
  them; the skip link, focus management in the transcript editor and live regions are
  covered there.

## Other criteria

| Criterion                                                                                   | How it was checked                                                           | Result       |
| ------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------- | ------------ |
| 2.1.1 Keyboard: recording, correcting a line, publishing, rating a card, switching language | Component tests drive these with the keyboard; code review of custom widgets | Pass         |
| 2.4.1 Bypass blocks: skip link first                                                        | Component test                                                               | Pass         |
| 2.4.7 Focus visible: 2 px outline, 3:1 in both themes                                       | Contrast test, code review                                                   | Pass         |
| 2.4.11 Focus not obscured: no sticky header or overlay over content                         | Code review                                                                  | Pass         |
| 2.5.7 Dragging: no action needs dragging                                                    | Code review                                                                  | Pass         |
| 3.3.8 Accessible authentication: no puzzles; password fields allow paste and managers       | Code review                                                                  | Pass         |
| 1.4.4 / 1.4.10 Resize and reflow (400 % zoom equals 320 px)                                 | Automated spec                                                               | Pass (fixed) |
| 4.1.3 Status messages: live lines, saves and errors use `role=status`/`alert`               | Component tests                                                              | Pass         |
| 1.2 Media: lecture audio is shown only to staff next to its transcript                      | Code review                                                                  | Pass         |
| Charts: each bar has a text label; every chart has a table view                             | Component tests                                                              | Pass         |

## Fixed in this milestone

- Pages scrolled sideways when a table was wide (the main area lacked `min-width: 0`).
- Below 768 px the sidebar was hidden with no other way to navigate: a Menu button now
  opens it (Escape closes it; it closes after navigation).
- Sidebar links to screens that do not exist yet were removed.

## Not yet done

- Hands-on sessions with a screen reader (NVDA, VoiceOver) and with keyboard-only
  users, planned for the pilot.
- An RGAA conformance statement, which a French university needs to publish.
