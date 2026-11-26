# Installing and connecting a browser

## 1. Run NEXUS

```bash
npm install && uv sync --all-packages && npm run build
npm run desktop        # starts the bridge for you and opens the app
```

Without Electron: run `npm run dev:bridge`, `npm run dev:web`, then paste the token printed by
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
