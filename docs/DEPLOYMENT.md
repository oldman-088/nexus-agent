# Deployment

Phase 1 is a **single-user, local** system. Nothing listens on a public interface.

- The bridge binds `127.0.0.1` and refuses foreign `Host` headers. Do not put it behind a reverse proxy or expose the port.
- State lives in `~/.nexus/bridge` (mode 0600 files): device hashes, terms confirmations, saved connections, the API token and adapter overrides. Back it up like a credentials file.
- The Electron shell serves the UI from `app://nexus` with a Content-Security-Policy (`default-src 'self'`, `connect-src` only to the bridge address), `contextIsolation`, `sandbox`, no Node in the page, and blocks external navigation.
- Packaging installers (code signing, auto-update, bundled Python) is Phase 7. For now run from a checkout.
- CI (`.github/workflows/ci.yml`) runs `scripts/check.sh` under `xvfb-run` on Ubuntu 24.04.
- **Backend:** `python -m app` on `127.0.0.1:4318`, SQLite (WAL) in `~/.nexus/backend` by default. PostgreSQL 16 is supported through `NEXUS_DATABASE_URL=postgresql+psycopg://…` (the same migrations run on both; `check.sh` verifies up, `down -1`, up). Back up the database **and** `secret.key` together: stored API keys cannot be decrypted without it.
- The desktop shell starts and supervises the bridge and the backend (restart with backoff) and stops both on quit.
- **`docker compose` is not provided yet**: the supported way to run the MVP is `npm run desktop` or the dev commands. A server/multi-user deployment (Redis queue, invitations, TLS) is later work.

## Docker Compose (Linux)

```bash
POSTGRES_PASSWORD='choose-one' docker compose up -d --build
# web http://127.0.0.1:4173 · backend http://127.0.0.1:4318 · PostgreSQL 127.0.0.1:55432
docker compose down            # keeps data; add -v to delete it
```
Host networking keeps every service on 127.0.0.1. In this profile the **sandbox is unavailable** (no Docker socket is
given to the backend), the browser bridge runs on the host, optional adapters are not installed, and there is no TLS:
it is not a setup for exposing NEXUS to a network.

## Desktop installers (not provided)

Signed builds for Windows, macOS and Linux and auto-update are **not built**: they need code-signing certificates,
those operating systems and a release server, and the Python backend would have to be bundled. Run from a checkout
with `npm run desktop`.
