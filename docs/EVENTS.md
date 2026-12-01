# Events

Source of truth: `packages/event-schemas/events.json`. `uv run python scripts/gen-event-types.py` generates the Pydantic models
(`apps/backend/app/events/generated.py`) and the Zod schemas (`apps/web/src/features/events/generated.ts`); `check.sh` fails if they are stale.
An event type is listed only when the feature that emits it exists.

Envelope: `event_id, event_version, organization_id, run_id, task_id, agent_id, correlation_id, sequence, event_type, timestamp, source_runtime, payload`
plus `seq` (the replay cursor, `null` for live-only stream chunks). `sequence` is monotonic **per run** (an atomic `UPDATE … RETURNING`, so it has no gaps).

## Guarantees
- **Outbox:** the event row is written in the same transaction as the state change. If the transaction rolls back, nothing is stored and nothing is published
  (tested). Events reach the in-process bus only after the commit.
- **Replay:** reconnecting with the last `seq` returns only newer events, never duplicates (the socket subscribes first, replays from the database, then dedupes).
- **Payloads** are validated against the schema (unknown fields refused) and secret-redacted (keys such as `password`, `token`, `api_key`, `authorization`; bearer tokens and `sk-…` strings in text).
- **Streams:** `agent.stream` chunks are not stored one by one; the final text is in the persisted `agent.message` event.

## Types in this version (Phase 3 adds plan.*, task.*, pr.*, agent.delegated, emergency_stop.*, message.sent)
`run.created|started|paused|resumed|completed|failed|cancelled`, `agent.started|message|stream|waiting|completed|failed`,
`tool.execution.started|completed|failed`, `approval.requested|approved|rejected`, `checkpoint.created`, `connection.state_changed`,
`browser.connected|disconnected|session.expired|waiting_for_user|resumed`, `provider.response.received`, `system.health`.
Not yet (their features do not exist): `plan.*`, `task.*`, `pr.*`, `artifact.created`, `memory.updated`, `emergency_stop.*`, `agent.code`, `agent.delegated`.

### Added in Phase 3
`plan.proposed|approved|rejected`, `task.created|assigned|started|completed|failed`, `agent.delegated`, `pr.opened|reviewed|merged|closed`, `emergency_stop.engaged|cleared`.
A mission is a run: its events carry the mission run's `run_id`, the worker's `agent_id`, the task's `task_id` and `source_runtime = "software_team"`.
**Extension beyond the specification's list:** `message.sent` (message bus) is announced so the Command Bridge and the agent flow can update live.
Still not emitted (no feature yet): `agent.code`, `artifact.created`, `memory.updated`.


## Workflow events (Phase 4, extensions to the spec list)

`workflow.node.started`, `workflow.node.completed` (`branch`, `duration_ms`, `output_preview`), `workflow.node.failed` (`code`, `message`), `workflow.node.waiting` (`reason`: `approval` or `mission`), `workflow.node.skipped`. All carry `node_id`, `node_type`, `label` and `source_runtime = "langgraph"`. In `run.created`, `agent_version` is now optional and `workflow_id` / `workflow_version` were added.
