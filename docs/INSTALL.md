# Installing and connecting a browser

## 0. First run

The first screen creates the owner account (name, workspace, email, password of at least 10 characters). It stays on this computer. After that you sign in with it.

## 1. Run NEXUS

```bash
npm install && uv sync --all-packages && npm run build
npm run desktop        # starts the bridge for you and opens the app
```

Without Electron: run `npm run dev:bridge`, `npm run dev:backend`, `npm run dev:web`, then paste the token printed by
`npm run bridge:token` into the app (it is kept in `sessionStorage` only).

## 2. Install a userscript manager

Tampermonkey for Chrome/Edge (Chrome Web Store) or Firefox (Firefox Add-ons). The wizard links to it.

## 3. Install the NEXUS userscript

In the wizard, press **Install the userscript** (it opens `http://127.0.0.1:4317/userscript/nexus.user.js` and your
manager offers to install it). The `@match` lines are generated from the adapters that are usable *right now*; after
enabling a new site, install the script again so its page is matched.

The script asks for: `GM_getValue/GM_setValue/GM_deleteValue` (its own credential storage),
`GM_xmlhttpRequest` limited by `@connect 127.0.0.1` (a health probe). See `integrations/userscript/PERMISSIONS.md`.

## 4. Pair

Open the provider site in that browser and sign in yourself. In the app wizard create a pairing code, and type it into
the small NEXUS panel that appears inside the provider tab. The code works once and expires after 5 minutes.

## 5. Test and save

The wizard checks the page elements, sends a test message (streamed), and saves the connection under a name.

## Using the Live Browser

For a live picture inside NEXUS, open the provider through **Open the managed browser** (a separate Chrome profile
started by the bridge). You sign in there yourself. Tabs in your normal browser still work; use **Focus the real tab**.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Panel says "bridge not running" | start the bridge; the app shows its state in the top bar |
| `4403` / "NEXUS cannot use this page" | the site is not an enabled adapter origin, or the terms confirmation is missing |
| "Update the NEXUS userscript" (`4426`) | reinstall from the wizard |
| Tab shows *Needs pairing* after a restart | the device was revoked; pair again |
| Requests fail with `SELECTOR_NOT_FOUND` | the site's layout changed; edit the adapter YAML |

## Using a connection with an agent

1. **Connections → Add a connection.** Choose *Browser session* (a paired tab), *Local model* (Ollama address and model name; NEXUS can ask Ollama to download one), or *API* (first enable it in Settings; the key is stored encrypted).
2. **Agents → New agent.** Pick that connection, tick the tools the agent may use, and for `http_get` list the allowed hosts. Save creates version 1.
3. **Chat.** `http_get` always asks for your approval: approve it in the conversation or in **Approvals**.

A browser connection answers one message at a time per tab, reports no token usage, and uses NEXUS's text action format for tools.
If Ollama is not running, the connection shows *Unavailable*; NEXUS does not pretend it works.

## Try a team without a real model (demo model)

1. **Connections → Add a connection → Demo model (scripted, no AI).** It lets you see the whole flow without a model; it does no AI work.
2. Create four agents that use it: a *Planner*, two *Coders* and a *Reviewer* (**Agents → New agent**).
3. **Teams → New team:** add the four with the roles `manager`, `coder`, `coder`, `reviewer`.
4. **Missions → New mission** with an objective such as “Build a greeting module”. Approve the plan, then watch the **Command Bridge**; approve each merge in its console.
5. To see failures handled, add a marker to the objective: `[fail-always]` (retries, then replans), `[fail-once]`, `[conflict]`, `[request-changes]`, `[bad-verdict]` (an unreadable reviewer answer goes to you), `[ambiguous]` (the manager asks a question).

With a real model connection the same flow works, but the plan, code and verdicts are only as good as that model's JSON; nothing is run, so review diffs yourself.


## Backup and restore

```bash
cd apps/backend
uv run python -m app.backup create  ~/nexus-backup.tar.gz   # safe while running (SQLite)
uv run python -m app.backup restore ~/nexus-backup.tar.gz   # only into an empty state folder
```
The archive contains the key that decrypts stored credentials: protect it like a password. With PostgreSQL use
`pg_dump` and copy the state folder. The bridge's pairing state is not included (pair again).

## Optional AutoGen runtime

```bash
bash scripts/install-adapter.sh autogen    # its own virtual environment in workers/adapters/autogen/.venv
```
Restart the backend; the agent form then offers the runtime. It has no tools, pause or resume. NEXUS runs without it.

## Optional OpenTelemetry export

```bash
uv sync --all-packages --extra otel
NEXUS_OTLP_ENDPOINT=http://127.0.0.1:4318/v1/traces ...   # your collector's OTLP/HTTP traces URL
```
Note that the backend itself uses port 4318 by default; give the collector or the backend another port.
Spans carry ids, names, states and durations only.

## Rate limit

`NEXUS_RATE_LIMIT` (requests per minute per session, default 3000; 0 disables).
