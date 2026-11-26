import { build } from "esbuild";

const common = { bundle: true, platform: "node", format: "cjs", target: "node22", external: ["electron"], sourcemap: false, logLevel: "info" };
await build({ ...common, entryPoints: ["src/main.ts"], outfile: "out/main.cjs" });
await build({ ...common, entryPoints: ["src/preload.ts"], outfile: "out/preload.cjs" });
