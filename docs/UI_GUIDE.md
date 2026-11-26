# UI guide

## Languages and direction
Arabic is the default (RTL). English is LTR, Persian RTL. `<html lang dir>` follows the choice; numbers and dates use
`Intl` for the active language. Code, URLs, ids, model names and selectors are LTR islands (`<Ltr>`).

## Themes
`data-theme="dark|light"` switches the `--nx-*` tokens in `packages/ui/tokens.css`. Both themes pass axe (WCAG 2.1 AA) in the test suite.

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
`docs/screenshots/`: Phase 1 screens (Connection Manager, wizard, live panel, Electron) and, for Phase 2, `page-<name>-<ar|en>.png` for the Command Center, Agents, agent form, Chat, Runs, run timeline, Approvals and Settings, plus `setup-<ar|en>.png`. Each page is checked with axe in both languages.
