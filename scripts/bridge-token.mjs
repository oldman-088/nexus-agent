#!/usr/bin/env node
// Prints the local bridge API token (for pasting into the web app in a normal browser).
// The token file is created by the bridge with 0600 permissions.
import { readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const dir = process.env.NEXUS_BRIDGE_STATE_DIR ?? join(homedir(), ".nexus", "bridge");
try {
  process.stdout.write(`${readFileSync(join(dir, "api-token"), "utf8").trim()}\n`);
} catch {
  console.error(`No token yet in ${dir}. Start the bridge once (npm run dev:bridge).`);
  process.exit(1);
}
