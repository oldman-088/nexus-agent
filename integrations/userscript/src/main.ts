// NEXUS Browser Connector (userscript entry). Interacts with the provider page only through its visible UI.
// It never reads cookies, storage, passwords or tokens of the page, and never solves or bypasses human checks.
import { Connector } from "./core/connector";

declare const __NEXUS_VERSION__: string;
declare const __NEXUS_BRIDGE_URL__: string;

declare global {
  interface Window {
    __nexusConnector?: Connector;
  }
}

/** The NEXUS app and its local services: a provider script must never run (or show its panel) on them. */
const NEXUS_OWN_PORTS = new Set(["5173", "4173", "4317", "4318"]);

export function isNexusOwnPage(loc: Pick<Location, "hostname" | "port">): boolean {
  return (loc.hostname === "127.0.0.1" || loc.hostname === "localhost") && NEXUS_OWN_PORTS.has(loc.port);
}

function boot(): void {
  if (window.top !== window.self) return; // main frame only
  if (isNexusOwnPage(window.location)) return; // the NEXUS app itself is not a provider page
  if (window.__nexusConnector) return; // single instance
  const connector = new Connector({ bridgeUrl: __NEXUS_BRIDGE_URL__, version: __NEXUS_VERSION__ });
  window.__nexusConnector = connector;
  connector.start();
}

boot();
