# Gap report: original requirements vs. the code (after the merge of `open-parallelism`)

Method: every row was checked in the code or by running it. "Mock" = scripted demo model or fakes; "real" = a real
provider. Nothing below is claimed to work with a real provider unless it says so.

## Acceptance criteria A-O (upgrade prompt, Part 15)

| | Requirement | State | Evidence / what is missing |
|---|---|---|---|
| A | General Manager receives a natural-language mission | **Partial** | Works from the chat through the "Distribute to team" button (browser-tested, mock). A plain chat message never starts a mission by itself. |
| B | Plans and distributes work | Complete (mock; one real serial Arena run) | `test_missions`, `test_formation` |
| C | Specialists chosen dynamically | Complete (mock) | 16 `test_formation` tests; only registered roles qualify. Quality with a real model not seen. |
| D | Agents use different providers | **Partial** | Missions use each worker's own `connection_id` (`workforce/context.py::call_role`), but no test mixes connection kinds, and the agent's `fallback_connection_ids` is applied in chats only, not in missions. |
| E | Local manager + Bridge workers | **Unverified** | No mixed-kind test. Real Ollama never run (not running here). |
| F, G | Parallel and ordered | Complete (mock, timed) | `test_parallel_execution` (6). Real Bridge parallelism **not tested**. |
| H | No repeated routine approvals | Complete | Policies (`auto`/`human`/`disabled`), default human. |
| I | Retry / reassign | Complete | Retry goes to another worker, recruit on failure. No back-off, no failure classes. |
| J | Survives restart | Complete (mock) | `test_restart`, `test_autonomy` |
| K, L | Review before completion, final report | Complete | report saved in the chat once |
| M | Chat shows execution | Complete | `MissionBlock`, browser-tested (mock) |
| N, O | Nothing broke, tests cover it | Complete | 342 backend, 62 web tests |

## Gaps by part

| Part | Requirement | State | Detail |
|---|---|---|---|
| 3 | Team Leader level (GM -> leaders -> specialists), several teams in one mission | **Missing** | One flat team per mission (manager, reviewer, workers). |
| 3 | Agent fields: specialization, skills, responsibilities, retry policy | **Partial** | `AgentSpec` has role, goal, instructions, tools, limits (steps, timeout). `permissions` is reserved and not enforced. Capabilities live on the team member. |
| 3 | Ready-made specialist teams (13 listed) | **Partial** | 8 role templates, 4 team profiles (software, research, analysis, automation). Frontend, backend, OSINT, security, UI/UX, QA, DevOps, writing, architecture are missing as templates. |
| 5 | Central provider service: availability, rate limits, request status | **Partial** | Health per connection and typed failures (`rate_limited`...) exist; no central view or history. |
| 5 | Fallback only by configured policy, never silent | **Partial** | Correct in chats (`FailoverConnection`); absent in missions. |
| 6 | Task states ready / waiting / retrying / blocked | **Missing** | Stored states: pending, running, completed, failed, replaced, cancelled. |
| 7 | Back-off, failure classification, decompose on failure | **Partial** | Retry count and replan exist; task retries wait 50 ms; no classes; no decompose. |
| 8 | Manager Chat as the primary entry | **Partial** | In the menu's first group, but `/` still opens the dashboard. |
| 12 | Provider-routing tests (local, API, bridge, mixed, failure, fallback) | **Missing** | Connection kinds are tested alone, never inside a mission. |
| - | Real providers | **Not done** | Ollama never run; API never called; Arena only a serial run. Needs the owner (Tampermonkey in worker profiles, password). |
| - | `docs/IMPLEMENTATION_STATUS.md` | Stale | Predates the six phases. |

## Remaining work, by priority and dependency

1. **Provider independence inside missions** (D, E, Part 5, Part 12): apply the configured fallback to mission calls, show it as an event, test mixed local/API/bridge kinds. Small, no dependencies. *Started.*
2. **Recovery and task states** (Part 6, 7): derived ready/waiting/retrying/blocked states, back-off, failure classes. Depends on 1 (provider failures are one class).
3. **Agent specialization and permissions** (Part 3): specialization/skills/responsibilities/retry policy fields, enforce `permissions`, add the missing role templates and team profiles. Independent.
4. **Team leaders and multi-team missions** (Part 3): depends on 3 (specialist templates) and 2 (states).
5. **Auto-delegation from a plain chat message, Manager Chat as home** (A, Part 8): depends on 4 being stable; needs a per-conversation switch so a normal question is not turned into a mission.
6. **Provider status view** (Part 5): depends on 1 and 2.
7. **Real-provider validation** (Ollama, API, Arena parallel): needs the owner; documented, not claimed.
