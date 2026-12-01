# Security review checklist (Phase 7, 2026-12-01)

This is a **self-review by the implementer**, backed by automated tests where a test is named. It is not an
independent audit or a penetration test.

Status: ✅ checked · ⚠️ accepted limitation or open item.

## Network exposure
| Item | Status | Evidence |
|---|---|---|
| Backend and bridge listen on 127.0.0.1 only | ✅ | `core/config.py` `BIND_HOST`; compose uses host networking and published ports bind 127.0.0.1 |
| Host header and browser origins are restricted | ✅ | TrustedHost + CORS in `main.py`; WebSocket origin check; e2e "unauthorized origins and tokens are refused" |
| Bridge requires pairing; credentials hashed and revocable | ✅ | bridge tests; e2e revocation |
| Request rate limit | ✅ | `core/ratelimit.py`; `test_too_many_requests_get_429…`. In memory, per process, 3000/min by default |

## Authentication and authorization
| Item | Status | Evidence |
|---|---|---|
| argon2id passwords, rotating sessions, login throttle | ✅ | `test_auth.py` |
| RBAC checked in services; tenant isolation per feature | ✅ | `test_isolation_rbac.py`, isolation tests in teams, workflows, sandbox, platform |
| Refresh token in `localStorage` | ⚠️ | TD-023 |
| No multi-factor authentication, no invitation flow | ⚠️ | not built |

## Agent actions
| Item | Status | Evidence |
|---|---|---|
| Every tool call goes through the gateway (schema, allow-list, approval, audit) | ✅ | `test_tools.py`, workflow and MCP tests |
| Merges, HTTP requests and MCP tools need approval | ✅ | mission, workflow and MCP tests |
| Emergency stop covers chats, missions, workflows and schedules | ✅ | tests named in the Phase 3, 4 and 6 sections of `SECURITY.md` |
| Sandbox tools run without approval unless configured | ⚠️ | TD-040 |
| Prompt injection from pages, documents, memory or MCP results | ⚠️ | not preventable here; approvals are the control |

## Code execution
| Item | Status | Evidence |
|---|---|---|
| Agent code only in the restricted container; escape attempts blocked | ✅ | `test_sandbox.py` |
| Container isolation is not a VM boundary; backend Docker access is root-equivalent | ⚠️ | `SECURITY.md` Phase 5 |
| AutoGen adapter runs in a separate process without NEXUS settings or credentials | ✅ | `runtimes/adapters/autogen.py` |
| That adapter process is **not** sandboxed (it is third-party code with the user's file access) | ⚠️ | install only if wanted |

## Data
| Item | Status | Evidence |
|---|---|---|
| API keys encrypted; logs and events redacted | ✅ | `test_connections.py`, `test_events.py` |
| Database, memory, documents, artifacts unencrypted at rest | ⚠️ | use disk encryption |
| Backups include the secret key; created with mode 600; foreign archives refused | ✅ | `test_hardening.py` |
| Telemetry off by default and without content | ✅ | `test_spans_carry_ids_and_durations_never_content` |
| No automatic expiry of runs, artifacts or audit entries | ⚠️ | only memory has retention |

## Web and desktop
| Item | Status | Evidence |
|---|---|---|
| No raw HTML except the DOMPurify-sanitized Markdown component | ✅ | ESLint rule; `sanitize` tests |
| Electron: context isolation, sandbox, no Node integration, strict CSP, permissions denied | ✅ | `apps/desktop/src/main.ts`, desktop e2e |
| CSP is set by the desktop shell only; the compose web server sends no CSP | ⚠️ | open |

## Dependencies (scanned 2026-12-01)
| Scan | Result |
|---|---|
| `npm audit` | 0 vulnerabilities (the earlier `cross-spawn` advisory was fixed by updating to 7.1.2) |
| `pip-audit` on the locked Python packages | no known vulnerabilities |
| `pip-audit` on the AutoGen adapter environment | no known vulnerabilities |
| Container images | ⚠️ **not scanned** |

## Not reviewed
The userscript in a real Tampermonkey installation, real AI providers, Windows and macOS.
