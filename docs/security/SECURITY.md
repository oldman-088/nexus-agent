# Security model (Phase 1: bridge, userscript, live view)

## Assets and trust
The owner's provider sessions (cookies and sign-in live in the owner's browser and are **never** read by NEXUS),
the bridge API token, device credentials, and the owner's prompts and replies. One owner, one computer.

## Hard rules (enforced in code and tests)
| Rule | Where / test |
|---|---|
| Bridge binds `127.0.0.1` only; the bind host is a constant, not a setting | `config.BIND_HOST`; startup check in `check.sh` |
| `Host` must be `127.0.0.1`/`localhost` (DNS rebinding) | `TrustedHostMiddleware`; pytest + e2e "unauthorized origins and tokens" |
| WebSocket `Origin` checked on every handshake; only enabled provider origins may open the userscript socket, only app origins the app/live sockets | close code 4403; pytest + e2e |
| API needs a bearer token (file mode 0600); the browser socket needs a paired credential | `api.py`, `pairing.py` |
| Pairing code: 8 chars, single use, 5 min, 5 attempts. Credentials stored only as hashes (HMAC compare); session tokens short-lived | `pairing.py`; pytest |
| Device revocation closes its sockets at once (4410) and the script forgets the credential | pytest + e2e |
| Real-provider adapters disabled by default; need a stored per-provider terms confirmation (with timestamp) | `adapters.terms_ok`; pytest |
| Interact only through the visible page. No cookies, storage, passwords, tokens, hidden or private endpoints | userscript design; `PERMISSIONS.md` |
| Human checks (CAPTCHA, verification, login), rate limits and expired sessions **stop** the tab; only the owner's Resume continues. While blocked only `read_last_reply`, `selector_test`, `stop` run | `hub.py`, userscript; e2e takeover, rate limited, session expired |
| One in-flight request per tab; idempotency keys; an interrupted request is `UNCERTAIN_SUBMISSION` and is never resent | pytest + e2e |
| No account, fingerprint, IP or user-agent rotation; no silent provider/connection switching | not implemented, by design |
| Logs contain ids, lengths, durations and states only | bridge JSON logger; userscript logger |
| `usage` for browser sessions is `null` (no invented numbers) | `hub.normalized()`; e2e checks it |
| Adapter and protocol messages validated (Ajv standalone in the script, jsonschema in the bridge); Zod in the web app | contracts tests |
| No `eval`/`new Function` in product code (ESLint) and a strict CSP in Electron | `eslint.config.mjs`, `main.ts` |

## Threats and mitigations
- **A malicious web page tries to talk to the bridge.** It cannot pass the `Host` check, has the wrong `Origin`, and has no token. CORS allows only the app origins.
- **A malicious page on an enabled provider origin.** The script keeps the credential in `GM_*` storage, not in page-readable storage. A page can still observe what it itself renders, which is inherent to automating a page; do not enable origins you do not trust.
- **Another local user or process.** The API token and state files are 0600. A local process running as the same user can read them; this is the limit of a single-user local design.
- **Stolen pairing code.** Single use, short, attempt-limited; only a paired device can open the session.
- **Prompt/response leakage through logs.** Not logged.
- **XSS in the app.** React escapes text; no `dangerouslySetInnerHTML` (lint rule). Model/provider HTML will go through DOMPurify (`lib/sanitize` arrives with rendering in Phase 2); Phase 1 renders replies as text only. Electron: `contextIsolation`, `sandbox`, no Node in the page, CSP, blocked navigation and permission requests.

## Live view and the debugging port
The managed browser is started with `--remote-debugging-port` and `--remote-debugging-address=127.0.0.1` on its own profile directory (mode 0700).
**Risk:** any process on this computer can reach that port and control that browser profile; web pages cannot read it (the `/json` endpoints send no CORS headers) and Chrome rejects browser WebSocket connections whose `Origin` is not on its allowlist.
**Mitigations / guidance:**
- It is a *separate profile*, not your everyday browser. Sign in there only to the providers you use with NEXUS.
- Close it when you are not using NEXUS. The port exists only while it runs.
- The bridge uses CDP only to (1) find the tab by its `data-nexus-tab` marker, (2) stream frames, (3) relay the **owner's** input. It does not drive pages itself.
- If you prefer, do not use the managed browser: the live view then reports "unavailable" and **Focus the real tab** flashes the tab title instead.

## Known limitations (honest list)
- A same-user local process can read `~/.nexus/bridge/api-token` and the CDP port.
- The real Tampermonkey extension was **not** exercised by the automated tests (shims stand in for `GM_*`); see `DEVELOPMENT_LOG.md` for the manual check status.
- The userscript trusts the adapter its own paired bridge sends; a compromised bridge could change selectors. The bridge is local and token-protected.
- No encryption at rest for `~/.nexus/bridge` beyond file permissions.
