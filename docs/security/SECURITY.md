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

---

# Phase 2 additions: backend, accounts, agents, tools

## New rules (enforced in code and tests)
| Rule | Where / test |
|---|---|
| The backend binds `127.0.0.1` only, refuses foreign `Host` headers, and allows CORS only for the app origins | `app/core/config.BIND_HOST`, `app/main.py`; startup check in `check.sh` |
| Passwords are argon2id hashes; sessions are opaque tokens stored as SHA-256 hashes; refresh tokens rotate and reuse revokes the session; login is throttled | `test_auth.py` |
| **Tenant isolation:** every query is scoped by `organization_id`; another organization's ids answer 404 for agents, conversations, runs, events, approvals and connections; an agent cannot be pointed at another organization's connection | `test_isolation_rbac.py` |
| **RBAC in the service layer** (viewer/member/admin/owner), not only in the UI | `app/core/rbac.py`, `test_isolation_rbac.py` |
| An agent can use only the connection assigned to it, only if that connection is enabled and in its organization | `chat.start_run`, `ConnectionFactory.for_run` |
| API connections are off until an admin enables them; keys are Fernet-encrypted, never returned, never audited | `test_connections.py` |
| **Tool Gateway:** per-agent allow-list, JSON-Schema input validation, tools flagged `requires_approval` (or flagged by the agent) wait for a person, every call is audited | `test_runtime.py`, `test_tools.py` |
| `http_get` reaches only the agent's allowed hosts, http(s) only, **no redirects followed**, text only, body capped | `test_tools.py` |
| The calculator evaluates arithmetic only (an AST whitelist): no names, calls other than a fixed few, attributes or large exponents | `test_tools.py` |
| Approvals are decided only with `approvals:decide`; a decision cannot be repeated | `test_runtime.py` |
| Events are schema-validated and secret-redacted; the event row commits with the state change and is published only after the commit | `test_events.py` |
| Only plans and steps are shown in chat; no chain-of-thought is requested or displayed | `prompting.py` |
| Markdown from models is sanitized with DOMPurify (allow-listed tags, safe links only) and `dangerouslySetInnerHTML` exists in one component | `lib/sanitize.ts`, `chat.test.ts` |
| Browser requests that might have been delivered are never resent automatically | `test_runtime.py`, e2e reload test |

## Known limitations (Phase 2)
- The web app stores the refresh token in `localStorage` (see TD-023); a script injection would expose it.
- There is no invite flow: other users can exist (roles are enforced) but are added only directly in the database in this phase.
- Approvals do not expire; a run can wait for one indefinitely (its time limit does not run while it waits).
- The text action protocol relies on the provider page's model following instructions; prompt injection from fetched pages is mitigated only by the approval step and the host allow-list.
- Python dependency vulnerabilities were not scanned (no `pip-audit` here); `npm audit` is clean.
- Audit log has no tamper protection beyond database access control.

---

# Phase 3 additions: teams, missions, git, message bus, emergency stop

## New rules (enforced in code and tests)
| Rule | Where / test |
|---|---|
| **Nothing a model produces is executed.** Workers return file contents; NEXUS writes them with fixed git commands (no shell), hooks and global config disabled, no network | `software_team/gitrepo.py`; `test_plan_git.py` (hook never runs, hostile options neutralised) |
| File paths from a worker are validated: relative only, no `..`, nothing under `.git`, no odd characters; limits on file count and size | `safe_path`, `validate_files`; `test_unsafe_file_paths_from_a_worker_never_touch_the_repository` |
| **Merges into the protected `main` always need the owner's approval**, even when the plan is auto-approved; a rejected merge closes the PR and leaves `main` untouched | `test_nothing_is_merged_without_the_owners_approval`, `test_rejected_merge_…` |
| An unreadable reviewer verdict is escalated to the owner, never defaulted | `test_reviewer_that_never_returns_json_escalates_to_the_owner` |
| Plans (and replans) need the owner unless auto-approve is on; the plan is validated (cycles, unknown dependencies, roles, size) | `test_plan_git.py`, `test_missions.py` |
| Hard caps: 8 workers, 8 parallel tasks, 5 retries, 3 replans, 4 hours; missions need a manager, a worker and a reviewer, all enabled and with a connection | `clean_limits`, `check_ready`; `test_team_api.py` |
| **Message bus authorization:** agents only talk within a shared team; topics only for the mission's team; broadcasts need a mission; all scoped to the organization | `services/bus.py`; `test_bus_authorization_for_agents_and_users` |
| **Tenant isolation** for teams, missions, tasks, PRs, messages, the org map and every action endpoint (404, never 403) | `test_organizations_cannot_see_each_others_…` |
| RBAC: viewers read; members create and run missions; **only admin/owner can engage the emergency stop** | `test_roles_for_teams_missions_and_the_emergency_stop` |
| **Emergency stop** halts missions and chats immediately, blocks new ones (423), and clearing it never restarts anything | `test_emergency_stop_*`, e2e |
| A restart never loses merged work or merges twice; approvals nobody can answer expire | `test_mission_survives_a_restart…` |

## Known limitations (Phase 3)
- Because nothing is executed, the team's "code" is not run or tested; the reviewer reads a diff only. Execution arrives with the Phase 5 sandbox.
- The demo model is scripted, not an AI. Real-model quality (valid JSON plans, useful code) is untested here: only the demo model and fakes were exercised.
- A pull request lives in a NEXUS-owned local git repository; there is no remote, push or provider PR yet.
- A replan waits for running tasks to finish, and they may be waiting for the owner's merge approval.
- Branches of closed PRs are kept in the mission repository (they are small and local).
- Open-in-IDE links use the `vscode://` and `jetbrains://` URL schemes; they work only if the OS has registered a handler.

---

# Phase 4 additions: workflows

| Rule | Where / test |
|---|---|
| Templates are plain substitution: nothing in a workflow is evaluated or executed | `definition.render`; `test_rendering_substitutes_and_never_evaluates` |
| Tool and HTTP nodes go through the Tool Gateway (schema, allow-list, approval, audit) | `nodes.py`; `test_http_request_needs_approval_and_an_allowed_host` |
| Sub-workflows, agents and teams are resolved inside the caller's organization only | `services/workflows.py` |
| Cancel and the emergency stop end workflow runs and expire their approvals | `test_cancel_expires_the_approval_and_emergency_stop_blocks_new_runs` |

Known limitations: the allowed hosts of an HTTP or Tool node are chosen by whoever edits the workflow (the call still needs an approval); a Team node with automatic plan approval still requires approval for every merge; node outputs are stored in checkpoints and node state without encryption, like other run data.

---

# Phase 5 additions: sandbox

| Rule | Where / test |
|---|---|
| Agent code runs only in the container, never in the API process | `app/sandbox/` |
| No network, no host mounts, read-only root, no capabilities, non-root | `docker.run_args`; `test_network_is_off`, `test_host_files_are_not_reachable` |
| Fork bomb, memory, disk, time and output limits | `test_a_fork_bomb_is_contained…`, `test_time_memory_disk_and_output_limits` |
| Nothing keeps running between commands; cancel and emergency stop destroy the container | `test_background_processes_do_not_outlive…`, `test_cancel_kills_the_running_command` |
| Files from the sandbox are unpacked as regular files only | `mirror.py`; `test_links_from_the_sandbox_are_dropped`, `test_an_archive_that_escapes_is_rejected…` |
| Artifacts are served as downloads (`nosniff`, octet-stream); previews show text or bitmap images only | `routes_workspaces.py`, `ArtifactsTab.tsx` |
| Terminal output keeps colour codes only; other escape sequences are removed | `output.ts`, `output.test.ts` |

Limitations:
- A container is **not a virtual machine**: a kernel or Docker vulnerability could be used to escape. User-namespace remapping, gVisor and a custom seccomp profile are not configured (Docker's default seccomp and AppArmor apply).
- The backend needs permission to use Docker, which on a typical Linux installation is **equivalent to root** on the host. Only fixed argument lists are passed to it.
- Workspace copies and artifacts are stored unencrypted in the backend's state folder and are not expired automatically.
- A single huge workspace is held in memory while it is copied (bounded by the 128 MB workspace limit).

---

# Phase 6 additions

| Rule | Where / test |
|---|---|
| Memory is always searched inside named scopes taken from the run, never from model input; personal memory is private even inside an organization | `tools/platform.py`; `test_memory_scopes_are_isolated`, `test_personal_memory_is_private…` |
| Knowledge bases must be granted to an agent; retrieval is filtered by organization | `test_documents_are_retrieved…` |
| MCP tools always need approval; managing servers and the playground need `connections:write`; playground calls are audited | `test_http_mcp_server…` |
| stdio MCP servers have no network and no host files | `test_stdio_mcp_server_runs_inside_the_sandbox` |
| Scheduled runs use the creator's current role and respect the emergency stop | `test_the_emergency_stop_blocks_scheduled_runs…` |
| Guardrails: blocked terms stop a run; answers are not streamed while terms are configured | `test_guardrails_block_requests_and_answers` |

Limitations:
- **An HTTP MCP URL is requested by the backend as entered** (including private addresses): only administrators can add one.
- Retrieved documents, memory and MCP results are untrusted text that reaches the model (prompt injection); approvals on sensitive tools are the main mitigation.
- Guardrails are plain substring matching (after case and letter folding) and are easy to evade; they are not a safety system.
- Memory and documents are stored unencrypted.
