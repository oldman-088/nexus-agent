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

function boot(): void {
  if (window.top !== window.self) return; // main frame only
  if (window.__nexusConnector) return; // single instance
  const connector = new Connector({ bridgeUrl: __NEXUS_BRIDGE_URL__, version: __NEXUS_VERSION__ });
  window.__nexusConnector = connector;
  connector.start();
}

boot();
