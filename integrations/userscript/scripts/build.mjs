// Bundles the userscript. Produces:
//   dist/nexus.body.js - the script body served by the bridge (which adds the @match metadata for usable adapters)
//   dist/nexus.user.js - a standalone copy with metadata for the local mock provider only (CI and manual tests)
import { build } from "esbuild";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..");
const pkg = JSON.parse(readFileSync(join(root, "package.json"), "utf8"));
const placeholder = "__NEXUS_BRIDGE_WS_URL__";

const result = await build({
  entryPoints: [join(root, "src", "main.ts")],
  bundle: true,
  format: "iife",
  target: "es2020",
  write: false,
  minify: false,
  legalComments: "inline",
  define: { __NEXUS_VERSION__: JSON.stringify(pkg.version), __NEXUS_BRIDGE_URL__: JSON.stringify(placeholder) },
});
const body = `// nexus-userscript-version: ${pkg.version}\n` + result.outputFiles[0].text;
mkdirSync(join(root, "dist"), { recursive: true });
writeFileSync(join(root, "dist", "nexus.body.js"), body);

const header = [
  "// ==UserScript==",
  "// @name         NEXUS Browser Connector",
  "// @namespace    nexus.agent.os",
  `// @version      ${pkg.version}`,
  "// @description  Connects this provider tab to the local NEXUS bridge. Runs one request at a time through the visible page and stops on any human check.",
  "// @author       NEXUS AGENT OS",
  "// @match        http://127.0.0.1:4500/*",
  "// @match        http://localhost:4500/*",
  "// @grant        GM_getValue",
  "// @grant        GM_setValue",
  "// @grant        GM_deleteValue",
  "// @grant        GM_xmlhttpRequest",
  "// @connect      127.0.0.1",
  "// @run-at       document-idle",
  "// @noframes",
  "// ==/UserScript==",
].join("\n");
writeFileSync(join(root, "dist", "nexus.user.js"), header + "\n\n" + body.replace(placeholder, "ws://127.0.0.1:4317/v1/userscript"));
console.info(`userscript ${pkg.version} built (${body.length} bytes)`);
