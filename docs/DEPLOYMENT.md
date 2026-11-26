# Deployment

Phase 1 is a **single-user, local** system. Nothing listens on a public interface.

- The bridge binds `127.0.0.1` and refuses foreign `Host` headers. Do not put it behind a reverse proxy or expose the port.
- State lives in `~/.nexus/bridge` (mode 0600 files): device hashes, terms confirmations, saved connections, the API token and adapter overrides. Back it up like a credentials file.
- The Electron shell serves the UI from `app://nexus` with a Content-Security-Policy (`default-src 'self'`, `connect-src` only to the bridge address), `contextIsolation`, `sandbox`, no Node in the page, and blocks external navigation.
- Packaging installers (code signing, auto-update, bundled Python) is Phase 7. For now run from a checkout.
- CI (`.github/workflows/ci.yml`) runs `scripts/check.sh` under `xvfb-run` on Ubuntu 24.04.
- A server deployment (PostgreSQL, API, workers) arrives with the Phase 2 backend; this file will be extended then.
