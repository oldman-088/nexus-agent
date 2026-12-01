"""Serves the userscript with a metadata block generated from the usable adapters (no secret inside)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .hub import Hub

SCRIPT_VERSION_FILE_MARKER = "__NEXUS_SCRIPT_VERSION__"
BRIDGE_URL_PLACEHOLDER = "__NEXUS_BRIDGE_WS_URL__"


ARENA_ORIGINS = ["https://arena.ai"]


def metadata_block(
    version: str,
    origins: list[str],
    base_url: str,
    name: str = "NEXUS Browser Connector",
    path: str = "nexus.user.js",
) -> str:
    lines = [
        "// ==UserScript==",
        f"// @name         {name}",
        "// @namespace    nexus.agent.os",
        f"// @version      {version}",
        "// @description  Connects this provider tab to the local NEXUS bridge. Runs one request at a time through the "
        "visible page and stops on any human check.",
        "// @author       NEXUS AGENT OS",
        *[f"// @match        {origin}/*" for origin in sorted(origins)],
        "// @grant        GM_getValue",
        "// @grant        GM_setValue",
        "// @grant        GM_deleteValue",
        "// @grant        GM_xmlhttpRequest",
        "// @connect      127.0.0.1",
        "// @run-at       document-idle",
        "// @noframes",
        f"// @downloadURL  {base_url}/userscript/{path}",
        f"// @updateURL    {base_url}/userscript/{path}",
        "// ==/UserScript==",
    ]
    return "\n".join(lines)


def build_userscript(
    hub: Hub,
    base_url: str,
    origins: list[str] | None = None,
    name: str = "NEXUS Browser Connector",
    path: str = "nexus.user.js",
) -> str:
    body = hub.settings.userscript_bundle.read_text(encoding="utf-8")
    version = "0.0.0"
    for line in body.splitlines()[:5]:
        if line.startswith("// nexus-userscript-version:"):
            version = line.split(":", 1)[1].strip()
    ws_url = base_url.replace("http://", "ws://", 1) + "/v1/userscript"
    body = body.replace(BRIDGE_URL_PLACEHOLDER, ws_url)
    chosen = origins if origins is not None else sorted(hub.adapters.allowed_page_origins())
    return metadata_block(version, chosen, base_url, name, path) + "\n\n" + body
