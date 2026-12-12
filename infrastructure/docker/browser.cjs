// Reads ONE web page in a new, empty browser and prints what is on it as JSON.
//
// Two programs, each in its own container:
//   node browse.cjs proxy   the only way out. Config from NEXUS_PROXY_CONFIG = {"allowed": [...]}.
//   node browse.cjs         the browser. It sits on an internal network and can reach nothing but that proxy.
//
// Browser input (stdin): {"url": "...", "allowed": [...], "proxy": "http://host:port", "maxChars": 20000,
// "timeoutMs": 30000}
//
// The proxy enforces the allowlist on every connection: pages, sub-resources, redirects and sockets alike. It reaches
// only listed hosts at public addresses, connects to the very address it checked, and only reads (GET/HEAD). No
// cookies or credentials are sent or kept; nothing survives the two containers.
/* eslint-disable @typescript-eslint/no-require-imports -- a CommonJS script that node runs as it is, in the container */
"use strict";

const dns = require("node:dns").promises;
const http = require("node:http");
const net = require("node:net");

const PRIVATE = new net.BlockList();
for (const [address, bits] of [
  ["0.0.0.0", 8], ["10.0.0.0", 8], ["100.64.0.0", 10], ["127.0.0.0", 8], ["169.254.0.0", 16], ["172.16.0.0", 12],
  ["192.0.0.0", 24], ["192.168.0.0", 16], ["198.18.0.0", 15], ["224.0.0.0", 4], ["240.0.0.0", 4],
]) PRIVATE.addSubnet(address, bits, "ipv4");
for (const [address, bits] of [
  ["::", 96], // unspecified, loopback and the old "IPv4-compatible" form
  ["fc00::", 7], ["fe80::", 10], ["fec0::", 10], ["ff00::", 8], ["100::", 64],
  // forms that carry an IPv4 address inside them, which could be a private one
  ["64:ff9b::", 96], ["64:ff9b:1::", 48], ["2001::", 32], ["2002::", 16],
]) PRIVATE.addSubnet(address, bits, "ipv6");

// Tests only: names that stand for a local server. Read from the environment, which the container is never given.
const TEST_HOSTS = JSON.parse(process.env.NEXUS_BROWSER_TEST_HOSTS || "{}");

function listed(allowed, host, port) {
  return allowed.includes(`${host}:${port}`) || (allowed.includes(host) && (port === 80 || port === 443));
}

// One per proxy, so per page: a name is looked up once, checked, and from then on only that address is used. A name
// that answers differently a moment later (DNS rebinding) changes nothing.
function resolver(lookup = (host) => dns.lookup(host, { all: true })) {
  const pins = new Map();
  const check = async (host) => {
    const found = await lookup(host);
    for (const { address, family } of found) {
      if (PRIVATE.check(address, family === 6 ? "ipv6" : "ipv4")) throw new Error("the name points at a private address");
    }
    return found[0].address;
  };
  return async (host) => {
    if (Object.hasOwn(TEST_HOSTS, host)) return TEST_HOSTS[host];
    if (net.isIP(host)) throw new Error("an address in place of a name is not allowed");
    if (!pins.has(host)) pins.set(host, check(host));
    return pins.get(host);
  };
}

function proxy(allowed, addressOf = resolver()) {
  const refused = [];
  const refuse = (host, port, why) => refused.push({ host, port, reason: why });
  const server = http.createServer(async (req, res) => {
    if (req.url === "/refused") {
      // a path without a host is no proxy request: only the browser program asks this, never a page
      res.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify(refused.slice(0, 50)));
      return;
    }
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
      res.writeHead(403, { "content-type": "text/plain", "x-nexus-refused": "1" }).end("refused");
      return;
    }
    const headers = { ...req.headers, host: target.host };
    for (const name of ["cookie", "authorization", "proxy-authorization", "proxy-connection"]) delete headers[name];
    const upstream = http.request(
      { host: address, port, method: req.method, path: target.pathname + target.search, headers },
      (answer) => {
        const out = { ...answer.headers };
        delete out["set-cookie"];
        delete out["x-nexus-refused"];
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
  return server;
}

function refusedBy(address) {
  return new Promise((resolve, reject) => {
    const req = http.get(`${address}/refused`, { agent: false, timeout: 1000 }, (res) => {
      let body = "";
      res.on("data", (chunk) => (body += chunk));
      res.on("end", () => resolve(JSON.parse(body)));
    });
    req.on("timeout", () => req.destroy(new Error("no answer")));
    req.on("error", reject);
  });
}

// The proxy's container may still be starting.
async function waitFor(address) {
  for (let tries = 0; ; tries++) {
    try {
      return await refusedBy(address);
    } catch (error) {
      if (tries >= 50) throw error;
      await new Promise((resolve) => setTimeout(resolve, 200));
    }
  }
}

async function read(input) {
  const allowed = input.allowed.map((entry) => String(entry).toLowerCase());
  const refused = [];
  await waitFor(input.proxy);
  const everything = async () => [...refused, ...(await refusedBy(input.proxy).catch(() => []))];
  const { chromium } = require("playwright-core");
  const browser = await chromium.launch({
    proxy: { server: input.proxy, bypass: "<-loopback>" },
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
      const why = await everything();
      if (why.length) return { ok: false, code: "not_allowed", message: "The page leads outside the allowed domains.", refused: why };
      const code = /Timeout/i.test(error.message) ? "timeout" : "request_failed";
      return { ok: false, code, message: "The page could not be opened.", refused: why };
    }
    // Asked of the page itself: after a refused form post the "load" event never comes, though the page is complete.
    // A page still loading after 10 seconds is read as far as it got.
    await page
      .waitForFunction(() => document.readyState === "complete", null, { timeout: Math.min(input.timeoutMs, 10_000) })
      .catch(() => {});
    await page.waitForTimeout(300); // what the page does on load is part of what it is
    const final = new URL(page.url());
    if (!allowedUrl(final) || response.headers()["x-nexus-refused"])
      return { ok: false, code: "not_allowed", message: "The page leads outside the allowed domains.", refused: await everything() };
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
      refused: (await everything()).slice(0, 20),
    };
  } finally {
    await browser.close();
  }
}

async function serve() {
  const config = JSON.parse(process.env.NEXUS_PROXY_CONFIG);
  const server = proxy(config.allowed.map((entry) => String(entry).toLowerCase()));
  // in its container it listens on every interface: the internal network is where the browser is
  server.listen(Number(config.port ?? 3128), config.host ?? "0.0.0.0", () => process.stdout.write(`listening ${server.address().port}\n`));
  setTimeout(() => process.exit(0), 120_000).unref(); // never outlives a page by long, even if nobody removes it
}

async function main() {
  let raw = "";
  for await (const chunk of process.stdin) raw += chunk;
  const input = JSON.parse(raw);
  setTimeout(() => process.exit(3), input.timeoutMs + 10_000).unref(); // a page that will not let go
  process.stdout.write(JSON.stringify(await read(input)));
}

module.exports = { resolver, proxy };

if (require.main === module) {
  const run = process.argv[2] === "proxy" ? serve() : main().then(() => process.exit(0));
  run.catch((error) => {
    process.stderr.write(String(error && error.message));
    process.exit(1);
  });
}
