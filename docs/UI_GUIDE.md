# UI guide

## Languages and direction
Arabic is the default (RTL). English is LTR, Persian RTL. `<html lang dir>` follows the choice; numbers and dates use
`Intl` for the active language. Code, URLs, ids, model names and selectors are LTR islands (`<Ltr>`).

## Themes
`data-theme="dark|light"` switches the `--nx-*` tokens in `packages/ui/tokens.css`. Both themes pass axe (WCAG 2.1 AA) in the test suite.

## Phase 3 screens
- **Teams:** cards with pattern and readiness; the editor has name, pattern (with an explanation), limits, a member table (agent, role, capabilities) and a live checklist: manager, worker, reviewer.
- **Missions:** list with status; create dialog (team, title, objective, auto-approve with a note that merges still need you). The mission page has Overview (objective, summary, **plan approval with warnings**, clarification answer, pause/resume/cancel), **Task graph** (dependencies, parallel tasks side by side), **Board** (kanban), **Pull requests**, **Agent flow** (edges light up while two agents exchange messages; click an edge for the messages, a node for its configuration and Open in IDE; Export PNG) and **Messages**.
- **Command Bridge:** HUD chips (mission, crew, connection health, timer, live stream), plan → build → review → merge stage lights, a station per agent (robot in its avatar colour, state in words, task, branch, PR number, last lines of live output), the manager at the centre, and the commander console (directive, inline plan and merge approvals, emergency stop). Click a station for the Focus view (stop this agent, pause/resume, reassign, open workspace or live browser, usage only if reported). Narrow screens show a list of station cards.
- **Pull requests:** list with review verdicts; the dialog shows reviews and the diff (always left-to-right).
- **Org map:** teams → agents → connections.
- **Emergency stop:** a red button in the top bar (admin/owner); while engaged a banner appears on every screen.

## Screens (Phase 2 first)
- **First run / sign in:** owner creation or login, with translated, code-based error messages.
- **Command Center:** real counts (agents, connections, runs, approvals waiting), runs by status, and a "get started" card only while there is no connection or agent.
- **Agents:** cards with connection, version, tools; clone/enable/delete. **Edit** shows identity, connection, tools (risk, "always asks first", HTTP allowed hosts), limits, a version note, and the **version history** with a two-version diff.
- **Chat:** conversations (search, trash/restore, export), one block per run: your message, one card per tool call (calculator, time, HTTP and default renderers) with inline approve/reject, the streaming answer, and states for queue position, "the provider page needs you", paused (with *Continue* or a confirmed *Send it again*), failed and cancelled.
- **Runs / timeline:** table of runs with filters; per-run event timeline with group filters and an event detail panel.
- **Approvals:** inbox with a navigation badge, the exact tool input, optional reason, and recent decisions.
- **Connections:** model connections stored in the database (live health and capabilities) above the Phase 1 browser tools (tabs, paired browsers, adapters, wizard).
- **Settings:** account and sign-out, API-connections switch (admin/owner), appearance, bridge address.

## Phase 1 screens
- **Connections:** the recommended card "Connect through your browser" (a disabled "Local model" card is marked *Not available yet*), connected tabs with state badges, queue and events, saved connections, paired browsers (rotate / revoke), site adapters (edit YAML, terms), and requests whose outcome is unknown.
- **Wizard (9 steps):** Tampermonkey → userscript → bridge → provider and tab → pair → select tab → selector test → test message → save. Every check is real; **Next** stays disabled until the step's check passes.
- **Live Browser:** opens by itself when a tab needs the owner. Banner "This agent needs you", **Resume**, **Focus the real tab**, address bar, back/forward, tab switcher. Your clicks and keys go to the real page.
- **Command palette:** Ctrl/Cmd+K.
- **Settings:** language, theme, bridge address (loopback only).

## Accessibility
Skip link, landmarks, focus-trapped dialogs that close on Escape (Escape inside the YAML editor only closes the editor's own widgets), `aria-live` toasts, reduced-motion support, visible focus, labels for every control.

## Screenshots
`docs/screenshots/`: for Phase 3, `p3-<name>-<ar|en>.png` (Command Bridge while working and when done, Teams, Missions, mission overview/graph/board/PRs/flow/messages, Pull requests, PR dialog, Focus view, Org map, emergency banner); Phase 1 screens (Connection Manager, wizard, live panel, Electron) and, for Phase 2, `page-<name>-<ar|en>.png` for the Command Center, Agents, agent form, Chat, Runs, run timeline, Approvals and Settings, plus `setup-<ar|en>.png`. Each page is checked with axe in both languages.
