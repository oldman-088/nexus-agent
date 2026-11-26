# UI guide

## Languages and direction
Arabic is the default (RTL). English is LTR, Persian RTL. `<html lang dir>` follows the choice; numbers and dates use
`Intl` for the active language. Code, URLs, ids, model names and selectors are LTR islands (`<Ltr>`).

## Themes
`data-theme="dark|light"` switches the `--nx-*` tokens in `packages/ui/tokens.css`. Both themes pass axe (WCAG 2.1 AA) in the test suite.

## Screens
- **Connections:** the recommended card "Connect through your browser" (a disabled "Local model" card is marked *Not available yet*), connected tabs with state badges, queue and events, saved connections, paired browsers (rotate / revoke), site adapters (edit YAML, terms), and requests whose outcome is unknown.
- **Wizard (9 steps):** Tampermonkey → userscript → bridge → provider and tab → pair → select tab → selector test → test message → save. Every check is real; **Next** stays disabled until the step's check passes.
- **Live Browser:** opens by itself when a tab needs the owner. Banner "This agent needs you", **Resume**, **Focus the real tab**, address bar, back/forward, tab switcher. Your clicks and keys go to the real page.
- **Command palette:** Ctrl/Cmd+K.
- **Settings:** language, theme, bridge address (loopback only).

## Accessibility
Skip link, landmarks, focus-trapped dialogs that close on Escape (Escape inside the YAML editor only closes the editor's own widgets), `aria-live` toasts, reduced-motion support, visible focus, labels for every control.

## Screenshots
`docs/screenshots/`: Connection Manager in Arabic dark/light, English dark, Persian dark; wizard and live panel in Arabic and English; the Electron window.
