Shipped adapters (see `docs/ADAPTERS.md`).

- `mock.yaml` — the local test site (`integrations/mock-provider`). Always usable; used by every test.
- `generic.yaml` — a template for a new site. Disabled, `real_provider: true`, no origins, capabilities `not_verified`.

A real-provider adapter becomes usable only after you enable it and confirm, in the app, that the provider's terms allow this use.
