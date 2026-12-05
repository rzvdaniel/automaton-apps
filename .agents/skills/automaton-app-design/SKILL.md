---
name: automaton-app-design
description: Use before building or changing the user interface of any app in this repository, so every catalog app looks the same and uses the Automaton UI kit.
license: Apache-2.0
---

# Automaton app design

Every app page is built from `design/automaton-app-ui/` and nothing else: no other CSS framework, no CDN, no web fonts. Read `design/automaton-app-ui/README.md` for the component list.

Colours, status rules and the mark: `design/THEME.md` (open `design/theme.html` for swatches). Apps keep the UI kit's own fonts.

## Rules

1. **Vendor, do not link.** An app is installed from its own folder, so copy `app.css` and `app.js` from the kit into the app's `ui/` folder, unchanged, and serve them from the app.
2. **Never edit a vendored copy.** To change the look, change the kit (bump its version in both header comments), then copy it again into every app that uses it. `python tools/check_vendored_ui.py` fails when a copy differs.
3. **Use the existing component for the job:** cards for topics, pills for status (`ok`, `warning`, `critical`, always with words), stat tiles for headline numbers, meters and `AutomatonUI.sparkline` for trends, `a-table` for tables, `a-list` for name and value rows, `a-waiting` for "needs setup or approval" states, `a-empty` when there is nothing yet, `a-form` for inputs. If nothing fits, add a component to the kit first. App-specific CSS goes in the app's own file and may only use the kit's custom properties.
4. **Colours** come from the tokens; never hard-code a colour in an app. Status uses the kit pills (`a-pill--ok`, `--warning`, `--critical`, `--running`, plain `a-pill` for unknown), which follow "Status colours and history" below.
5. **Copyable text** (a command, a key) is an `a-copy` box (`AutomatonUI.copyBox(text)`), never a custom copy button or a prompt.
6. **Escape** every dynamic value before it goes into `innerHTML` (`AutomatonUI.escapeHtml`).

## Page layout (owner, 2026-12-05)

Games and wallpapers are exempt.

- **Tabs.** Split a page into tabs (`a-tabs`, `a-tab`, `a-panel` in the top bar) when it holds different jobs or is much longer than one screen. A simple app stays on one page.
- **Alignment.** Header content lines up with the page's content column (`a-topbar__inner` and `a-page` share one width).
- **Headline values** are stat tiles (`a-stats--tiles`), not label and value rows across a wide card.
- **Actions.** A card's main action sits at the top right of the card head; a Save button sits next to its fields.
- **Footer.** Every app page ends with `a-foot`: the mark with "Built with Automaton" (https://automaton.monster) and the GitHub icon with "Source on GitHub" linking to the app's own folder; both open in a new tab.
- **Waiting for data** says what to do ("Press Back up now and send off-site").

## Status colours and history (owner, 2026-11-21)

The Studio Home language. It applies to the system look (`data-look="system"`); default-look apps follow the same rules with their own `--accent` in place of orange; games are exempt.

| State | Look |
|---|---|
| Normal (passed, ok, running fine) | quiet: ink or grey, a dark bar like Home's meters. **No green.** |
| Needs attention (failed, needs you, waiting for approval) | the accent orange: orange pill with words, orange bar |
| In progress | orange outline, not a fill |
| No data yet | the light line colour |
| Destructive (delete, data loss) | the only place for red |

- Status always has **words**, never colour alone: a pill or bar in cards and strips, a coloured dot and words in table rows.
- **History belongs to its item.** Runs, checks or deployments of one plan, site or job sit under that item, newest
  first (the last 10, then "Show older"). Never one list that mixes items. The last 10 also show as small bars in the
  item's row; clicking a bar opens that run.
- Details open in place (expandable rows), not in a side panel, so several can be open at once.
- Reference: the Studio Home mosaic (`https://claude.ai/artifact/K7rrcK35wWQoimNfPazJvH`), private; its rules are the ones above.

## Checks

- Before the pull request: `python tools/check_vendored_ui.py` and the app's tests pass.
- On the test server, in a real browser (no headless browser): light and dark both look right, and at 390 px wide
  nothing scrolls sideways or is cut off. The screenshots go in the issue's proof.
