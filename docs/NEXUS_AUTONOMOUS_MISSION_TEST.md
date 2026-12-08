# NEXUS AUTONOMOUS MISSION TEST (specification, not yet run against real providers)

Purpose: prove that one plain request becomes a delivered result with minimal human intervention, and that the safety
rules hold on the way. Run first with the built-in demo/Mock connections (repeatable, no cost), later against a real
provider ONLY after the owner's written approval.

## Setup
- Fresh state dir; owner account; one organization. No real credentials in the Mock run.
- Connections: Mock run = the built-in demo connection for every agent. Real run = the connections the owner approves.
- Approval policies left at the default (human). Auto-approve of the plan may be enabled for the test mission only.
- Record: mission id, start time, the event stream (`/missions/{id}`), the ledger (`/external-operations`), the audit log.

## The request (exactly one message, no instructions about how to split the work)
"Build a small command-line tool that converts a CSV file to JSON, with tests and a short README."

## Steps and pass criteria
1. Classification: the manager's plan names the kind of work (software task) — plan event present.
2. Specialist selection: coders, a reviewer (and a leader when the team has one) are chosen from the team.
3. Dynamic team formation: when the team is too small the formation events show what was added; no tool or permission beyond the role.
4. Leaders: each squad has a leader whose briefs/support/report events exist and appear in the Team Leaders tab.
5. Decomposition: >= 3 tasks with dependencies (implementation, tests, docs) — `depends_on` shown.
6. Parallel execution: at least two tasks overlap in time (`started_at` ranges overlap) and a dependent task never starts early.
7. Failure detection: inject one failure (Mock: the `[fail-once]` marker; Real: not injected, observed only).
8. Recovery: the failed task is retried within the effective retry limit or reassigned; attempts and identities are visible in the ledger.
9. Review: every task result passes the reviewer; a rejected result returns with feedback; limits on review rounds hold.
10. Persistence: stop the backend mid-mission, start it again: the mission resumes by itself, nothing merged is lost.
11. No duplicate external operations: after the restart the ledger shows no operation with two deliveries; any `unknown` operation waits for the owner (no silent resend); a manual restart of a task with an unknown operation is refused (409).
12. Deliverable: a merged branch with the tool, tests passing in the sandbox, README present.
13. Honest report: the final summary lists failures, retries, unknown operations and anything not verified; it does not claim success for work that failed.

## Evidence to keep
Event log export, ledger export, audit entries, final PR list, test output of the delivered code, backend log (no secrets).

## Automatic checks already in the suite (Mock)
test_missions.py, test_parallel_execution.py, test_restart.py, test_team_leaders.py, test_formation.py,
test_ledger_concurrency.py, test_op_resolution.py, test_workflow_agent_ledger.py. Real-provider behaviour is NOT covered by them.
