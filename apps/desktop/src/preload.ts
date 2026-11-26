import { contextBridge, ipcRenderer } from "electron";

// Exposes only the bridge address and its API token (read from the bridge's 0600 file by the main
// process). No Node APIs reach the page.
const info = ipcRenderer.sendSync("nexus:bridge-info") as { url: string; token: string | null; status: string };

contextBridge.exposeInMainWorld("nexusDesktop", {
  bridge: { url: info.url, token: info.token },
  getHealth: () => ipcRenderer.invoke("nexus:bridge-health"),
  onBridgeStatus: (cb: (status: string) => void) => {
    const listener = (_e: unknown, status: string): void => cb(status);
    ipcRenderer.on("nexus:bridge-status", listener);
    return () => ipcRenderer.removeListener("nexus:bridge-status", listener);
  },
});
