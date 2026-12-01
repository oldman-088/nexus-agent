# Adapters

An adapter is a YAML file that describes one site's page. Nothing else changes when a site is redesigned: edit the
YAML in the app (**Connections → Site adapters → Edit**), press **Test selectors**, then **Save and apply**. The bridge
validates it against `packages/contracts/adapter.schema.json` and pushes it to every connected tab immediately.

Shipped adapters: `integrations/userscript/adapters/*.yaml`. Your edits are stored separately in
`~/.nexus/bridge/adapters/` and can be reset to the shipped file at any time.

## Fields

| Field | Meaning |
|---|---|
| `id`, `name`, `schema_version: 1`, `description` | identity |
| `enabled` | master switch |
| `real_provider` | `true` for third-party sites. Needs a per-provider **terms confirmation** (stored with a timestamp) before the adapter is usable |
| `origins` | exact origins (`https://host[:port]`) where the userscript may run. The bridge refuses any other page |
| `selectors.input / send / reply_container` | required: message box, send button, assistant message |
| `selectors.stop / generating / reply_exclude / user_message` | optional: stop button, "still writing" indicator, text to leave out of replies, user messages |
| `selectors.keep_working / create_pr / pr_ready / pr_link / repo_selector / new_session / tool_call_limit / feedback_close / agent_marker` | agent-mode controls |
| selector text filter | any selector may end with `>> text=/regex/flags`, for example `button, [role='button'] >> text=/^keep\s*working$/i`. Only elements whose visible text (spaces collapsed) matches are kept. Use it when a button has a label but no stable class or id |
| `stop_rules` | selectors and phrases that mean "a person is needed" (CAPTCHA, verification, login wall, terms prompt). The script **stops** and waits; it never solves them |
| `error_rules` | `session_expired`, `rate_limited`, `provider_error` selectors and phrases |
| `completion` | `stable_ms`, `timeout_ms`, `start_timeout_ms`, `idle_ms`, `tool_limit_settle_ms` |
| `capabilities` | what the site supports (`supported / partial / unsupported / not_verified`); `max_concurrency` is always 1 |

A reply is complete when the "generating" indicator is gone **and** the text stayed unchanged for `stable_ms`, or the
hard timeout is reached (then the bridge sends `stop` and fails the request).

## Rules for adapter authors

- Select what a person sees. Never target hidden fields, cookies, storage or private endpoints.
- Prefer stable attributes (`data-testid`, `aria-label`, roles) over generated class names.
- `generic.yaml` is a template with `origins: []` and `not_verified` capabilities: copy it for a new site.
- Never claim a capability you did not verify. Unknown stays `not_verified`.
- A real-provider adapter is off by default. Use it only where that provider's terms allow it.

## Testing an adapter

Open the site in a tab with the userscript, then **Test selectors**. Each selector shows `visible / found`. Required
ones at `0/0` are the reason requests fail with `SELECTOR_NOT_FOUND`.
