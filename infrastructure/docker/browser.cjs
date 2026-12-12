// Reads ONE web page in a new, empty browser and prints what is on it as JSON. Runs inside the browser container.
//
// Input (stdin): {"url": "...", "allowed": ["docs.example.com", "host:8443"], "maxChars": 20000, "timeoutMs": 30000}
//
// Every connection the browser makes goes through the proxy below, which is where the allowlist is enforced: pages,
// sub-resources, redirects and sockets alike. It only reaches listed hosts at public addresses, and only reads
// (GET/HEAD). No cookies or credentials are sent or kept; nothing survives the process.
"use strict";

const dns = require("node:dns").promises;
const http = require("node:http");
const net = require("node:net");
const { chromium } = require("playwright-core");

const PRIVATE = new net.BlockList();
for (const [address, bits] of [
  ["0.0.0.0", 8], ["10.0.0.0", 8], ["100.64.0.0", 10], ["127.0.0.0", 8], ["169.254.0.0", 16], ["172.16.0.0", 12],
  ["192.0.0.0", 24], ["192.168.0.0", 16], ["198.18.0.0", 15], ["224.0.0.0", 4], ["240.0.0.0", 4],
]) PRIVATE.addSubnet(address, bits, "ipv4");
for (const [address, bits] of [["::", 128], ["::1", 128], ["fc00::", 7], ["fe80::", 10], ["ff00::", 8], ["64:ff9b::", 96]])
  PRIVATE.addSubnet(address, bits, "ipv6");

// Tests only: names that stand for a local server. Read from the environment, which the container is never given.
const TEST_HOSTS = JSON.parse(process.env.NEXUS_BROWSER_TEST_HOSTS || "{}");

function listed(allowed, host, port) {
  return allowed.includes(`${host}:${port}`) || (allowed.includes(host) && (port === 80 || port === 443));
}

async function addressOf(host) {
  if (Object.hasOwn(TEST_HOSTS, host)) return TEST_HOSTS[host];
  if (net.isIP(host)) throw new Error("an address in place of a name is not allowed");
  const found = await dns.lookup(host, { all: true });
  for (const { address, family } of found) {
    if (PRIVATE.check(address, family === 6 ? "ipv6" : "ipv4")) throw new Error("the name points at a private address");
  }
  return found[0].address; // connected to directly, so the name cannot point elsewhere a moment later
}

function proxy(allowed, refused) {
  const refuse = (host, port, why) => refused.push({ host, port, reason: why });
  const server = http.createServer(async (req, res) => {
    let target;
    try {
      target = new URL(req.url);
    } catch {
      res.writeHead(400).end();
      return;
    }
    const host = target.hostname.toLowerCase();
    const port = Number(target.port || 80);
    let address;
    try {
      if (!["GET", "HEAD"].includes(req.method)) throw new Error(`${req.method} requests are not sent`);
      if (target.protocol !== "http:" || !listed(allowed, host, port)) throw new Error("not in the allowed domains");
      address = await addressOf(host);
    } catch (error) {
      refuse(host, port, error.message);
      res.writeHead(403, { "content-type": "text/plain" }).end("refused");
      return;
    }
    const headers = { ...req.headers, host: target.host };
    for (const name of ["cookie", "authorization", "proxy-authorization", "proxy-connection"]) delete headers[name];
    const upstream = http.request(
      { host: address, port, method: req.method, path: target.pathname + target.search, headers },
      (answer) => {
        const out = { ...answer.headers };
        delete out["set-cookie"];
        res.writeHead(answer.statusCode, out);
        answer.pipe(res);
      },
    );
    upstream.on("error", () => res.destroy());
    upstream.end();
  });
  server.on("connect", async (req, client, head) => {
    client.on("error", () => {});
    const [name, port] = [req.url.slice(0, req.url.lastIndexOf(":")), Number(req.url.slice(req.url.lastIndexOf(":") + 1))];
    const host = name.replace(/^\[|\]$/g, "").toLowerCase();
    let address;
    try {
      if (!listed(allowed, host, port)) throw new Error("not in the allowed domains");
      address = await addressOf(host);
    } catch (error) {
      refuse(host, port, error.message);
      client.end("HTTP/1.1 403 Forbidden\r\n\r\n");
      return;
    }
    const upstream = net.connect(port, address, () => {
      client.write("HTTP/1.1 200 Connection Established\r\n\r\n");
      upstream.write(head);
      upstream.pipe(client);
      client.pipe(upstream);
    });
    upstream.on("error", () => client.destroy());
  });
  server.on("upgrade", (_req, socket) => socket.destroy());
  return new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve(server)));
}

async function read(input) {
  const allowed = input.allowed.map((entry) => String(entry).toLowerCase());
  const refused = [];
  const server = await proxy(allowed, refused);
  const browser = await chromium.launch({
    proxy: { server: `http://127.0.0.1:${server.address().port}`, bypass: "<-loopback>" },
    args: ["--force-webrtc-ip-handling-policy=disable_non_proxied_udp", "--disable-quic"],
  });
  const allowedUrl = (url) =>
    ["http:", "https:"].includes(url.protocol) &&
    listed(allowed, url.hostname.toLowerCase(), Number(url.port || (url.protocol === "https:" ? 443 : 80)));
  try {
    const context = await browser.newContext({ serviceWorkers: "block", acceptDownloads: false });
    await context.routeWebSocket(/.*/, (socket) => socket.close());
    await context.route("**/*", (route) => {
      const url = new URL(route.request().url());
      const method = route.request().method();
      if (!["GET", "HEAD"].includes(method) || !allowedUrl(url)) {
        refused.push({
          host: url.hostname, port: Number(url.port) || null,
          reason: allowedUrl(url) ? `${method} requests are not sent` : "not in the allowed domains",
        });
        // a page sending the browser elsewhere gets "nothing to show", so what was being read stays
        return route.request().isNavigationRequest() ? route.fulfill({ status: 204 }) : route.abort();
      }
      return route.continue();
    });
    const page = await context.newPage();
    let response;
    try {
      response = await page.goto(input.url, { waitUntil: "commit", timeout: input.timeoutMs });
    } catch (error) {
      if (refused.length) return { ok: false, code: "not_allowed", message: "The page leads outside the allowed domains.", refused };
      const code = /Timeout/i.test(error.message) ? "timeout" : "request_failed";
      return { ok: false, code, message: "The page could not be opened.", refused };
    }
    // a page that interrupts its own loading is read as far as it got
    await page.waitForLoadState("load", { timeout: input.timeoutMs }).catch(() => {});
    await page.waitForTimeout(300); // what the page does on load is part of what it is
    const final = new URL(page.url());
    if (!allowedUrl(final) || (response.status() === 403 && refused.some((r) => r.host === final.hostname)))
      return { ok: false, code: "not_allowed", message: "The page leads outside the allowed domains.", refused };
    const seen = await page.evaluate(() => ({
      title: document.title,
      text: document.body ? document.body.innerText : "",
      links: [...document.querySelectorAll("a[href]")].slice(0, 200).map((a) => ({ text: a.innerText, url: a.href })),
    }));
    return {
      ok: true,
      url: page.url(),
      status: response.status(),
      title: String(seen.title).slice(0, 300),
      text: String(seen.text).slice(0, input.maxChars),
      truncated: seen.text.length > input.maxChars,
      links: seen.links
        .filter((l) => /^https?:/.test(l.url) && allowedUrl(new URL(l.url)))
        .slice(0, 40)
        .map((l) => ({ text: String(l.text).trim().slice(0, 120), url: String(l.url).slice(0, 500) })),
      refused: refused.slice(0, 20),
    };
  } finally {
    await browser.close();
    server.close();
    server.closeAllConnections();
  }
}

async function main() {
  let raw = "";
  for await (const chunk of process.stdin) raw += chunk;
  const input = JSON.parse(raw);
  setTimeout(() => process.exit(3), input.timeoutMs + 10_000).unref(); // a page that will not let go
  process.stdout.write(JSON.stringify(await read(input)));
}

main().then(
  () => process.exit(0),
  (error) => {
    process.stderr.write(String(error && error.message));
    process.exit(1);
  },
);
