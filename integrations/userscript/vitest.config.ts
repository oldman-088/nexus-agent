import { defineConfig } from "vitest/config";

export default defineConfig({
  define: { __NEXUS_VERSION__: JSON.stringify("0.3.0"), __NEXUS_BRIDGE_URL__: JSON.stringify("ws://127.0.0.1:4317/v1/userscript") },
  test: { environment: "jsdom", include: ["test/**/*.test.ts"] },
});
