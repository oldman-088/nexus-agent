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
