"""The browser tool in its real containers, on local pages only (needs Docker and the browser image, which NEXUS never
builds by itself: see docs/BROWSER_TOOL.md).

A small page server runs in its own container. The proxy is told, for this test only, that two made-up names stand
for it; one of them is in the allowed domains and the other is not."""

from __future__ import annotations

import asyncio
import json
import subprocess
import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest
from app.tools import browser
from app.tools.registry import ToolError


def _have_image() -> bool:
    try:
        done = subprocess.run(  # noqa: S603
            ["docker", "image", "inspect", browser.image_tag()],  # noqa: S607
            capture_output=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


pytestmark = pytest.mark.skipif(not _have_image(), reason="Docker or the built browser image is not available")

SERVER = """
import http.server
PAGE = '''<title>Local page</title><body><h1>HELLO-FROM-LOCAL</h1>
<a href="http://site.test:8000/next">next</a> <a href="http://blocked.test:8000/x">away</a>
<img src="http://blocked.test:8000/pixel">
<form id="f" method="post" action="/posted"><input name="a" value="b"></form>
<script>fetch('http://blocked.test:8000/fetched').catch(()=>{}); fetch('/posted',{method:'POST'}).catch(()=>{});
document.getElementById('f').submit();</script></body>'''
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        print('GOT', self.headers['host'], self.command, self.path, flush=True)
        if self.path == '/away':
            self.send_response(302); self.send_header('location', 'http://blocked.test:8000/landed'); self.end_headers()
            return
        self.send_response(200); self.send_header('content-type', 'text/html'); self.end_headers()
        self.wfile.write(PAGE.encode())
    do_POST = do_HEAD = do_GET
http.server.ThreadingHTTPServer(('0.0.0.0', 8000), H).serve_forever()
"""


def _docker(*args: str) -> str:
    done = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=60, check=False)  # noqa: S603,S607
    assert done.returncode == 0, done.stderr
    return done.stdout + (done.stderr if args[0] == "logs" else "")


@pytest.fixture
async def site(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[tuple[str, str]]:
    """(container name, its address) of the page server; the proxy of this test knows the two names for it."""
    name = "nexus-test-site-" + uuid.uuid4().hex[:8]
    _docker("run", "-d", "--rm", "--name", name, "python:3.12-slim", "python", "-u", "-c", SERVER)
    try:
        address = _docker("inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", name).strip()
        real = browser.proxy_args

        def proxy_args(proxy: str, allowed: list[str]) -> list[str]:
            args = real(proxy, allowed)
            at = args.index(browser.image_tag())
            names = json.dumps({"site.test": address, "blocked.test": address})
            return [*args[:at], "--env", f"NEXUS_BROWSER_TEST_HOSTS={names}", *args[at:]]

        monkeypatch.setattr(browser, "proxy_args", proxy_args)
        await asyncio.sleep(0.5)
        yield name, address
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60, check=False)  # noqa: S603,S607,ASYNC221


def _leftovers() -> str:
    return _docker("ps", "-aq", "--filter", "name=nexus-browser") + _docker(
        "network", "ls", "-q", "--filter", "name=nexus-browser-net"
    )


async def _read(url: str) -> dict[str, Any]:
    ctx: Any = SimpleNamespace(config={"allowed_domains": ["site.test:8000"]})
    return await browser.browser_read({"url": url}, ctx)


async def test_a_listed_page_is_read_and_nothing_else_is_reached(site: tuple[str, str]) -> None:
    page = await _read("http://site.test:8000/")
    assert page["title"] == "Local page" and "HELLO-FROM-LOCAL" in page["text"], page
    assert [link["url"] for link in page["links"]] == ["http://site.test:8000/next"]
    served = _docker("logs", site[0])
    assert "GOT site.test:8000 GET /" in served
    assert "blocked.test" not in served and "POST" not in served, served
    assert not _leftovers()


async def test_a_redirect_out_of_the_listed_domains_is_refused(site: tuple[str, str]) -> None:
    with pytest.raises(ToolError) as refused:
        await _read("http://site.test:8000/away")
    assert refused.value.code == "not_allowed"
    assert "blocked.test" not in _docker("logs", site[0])
    assert not _leftovers()


PROBE = """
const net = require('node:net'), dns = require('node:dns').promises, http = require('node:http');
const fs = require('node:fs'), os = require('node:os');
const tcp = (host, port) => new Promise((done) => {
  const s = net.connect({host, port, timeout: 2000});
  s.on('connect', () => done('CONNECTED')); s.on('error', (e) => done(e.code));
  s.on('timeout', () => { done('timeout'); s.destroy(); });
});
const viaProxy = (url) => new Promise((done) => {
  const req = http.request({host: 'nexus-proxy', port: 3128, path: url, timeout: 3000}, (r) => done(r.statusCode));
  req.on('error', (e) => done(e.code)); req.end();
});
(async () => {
  for (let i = 0; i < 50 && (await tcp('nexus-proxy', 3128)) !== 'CONNECTED'; i++) {
    await new Promise((r) => setTimeout(r, 200));
  }
  const addresses = Object.values(os.networkInterfaces()).flat().filter((a) => !a.internal);
  const [SITE, BRIDGE] = process.argv.slice(1);
  process.stdout.write(JSON.stringify({
    proxy: await tcp('nexus-proxy', 3128),
    defaultRoute: fs.readFileSync('/proc/net/route', 'utf8').split('\\n').some((l) => l.split('\\t')[1] === '00000000'),
    outside: await tcp('192.0.2.1', 443),
    site: await tcp(SITE, 8000),
    hostOnBridge: await tcp(BRIDGE, 1),
    ipv6: addresses.some((a) => a.family === 'IPv6'),
    name: await dns.lookup('example.com').then(() => 'resolved', (e) => e.code),
    listed: await viaProxy('http://site.test:8000/'),
    unlisted: await viaProxy('http://blocked.test:8000/'),
    byAddress: await viaProxy(`http://${SITE}:8000/`),
    host: await viaProxy(`http://${BRIDGE}:8000/`),
  }));
})();
"""


async def test_from_where_the_browser_sits_only_the_proxy_can_be_reached(
    site: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge = _docker("network", "inspect", "bridge", "-f", "{{(index .IPAM.Config 0).Gateway}}").strip()
    real = browser.browser_args
    on_host: list[str] = []

    def probe_instead(name: str, network: str) -> list[str]:
        # asked while the page's network exists: does the machine itself have an address on it?
        ids = _docker("network", "inspect", network, "-f", "{{.Id}}").strip()[:12]
        on_host.append(
            subprocess.run(  # noqa: S603
                ["ip", "-o", "addr", "show", "dev", f"br-{ids}", "scope", "global"],  # noqa: S607
                capture_output=True,
                text=True,
                timeout=20,
                check=True,
            ).stdout
        )
        args = real(name, network)  # the browser's own place and restrictions, another program
        return [*args[:-1], "-e", PROBE, site[1], bridge]

    monkeypatch.setattr(browser, "browser_args", probe_instead)
    payload = json.dumps({"allowed": ["site.test:8000"]}).encode()
    code, out, err = await browser.in_container(payload, 60)
    assert code == 0, err.decode()
    got = json.loads(out)
    assert got["proxy"] == "CONNECTED" and got["listed"] == 200, got
    assert got["defaultRoute"] is False, got
    assert on_host == [""], on_host  # the host has no address on the browser's network
    assert got["ipv6"] is False, got
    for way in ("outside", "site", "hostOnBridge"):
        # "refused" would mean the machine answered: only no route and silence count as not reachable
        assert got[way] in ("ENETUNREACH", "EHOSTUNREACH", "timeout"), got
    assert got["name"] != "resolved", got
    assert got["unlisted"] == got["byAddress"] == got["host"] == 403, got
    assert not _leftovers()
