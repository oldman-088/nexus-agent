// Tiny static server for the mock provider. No dependencies. Binds 127.0.0.1 only.
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(fileURLToPath(new URL(".", import.meta.url)), "public");
const port = Number(process.env.MOCK_PORT || 4500);
const types = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8" };
const routes = { "/": "/index.html", "/chat": "/chat.html", "/agent": "/agent.html" };

const server = createServer(async (req, res) => {
  const url = new URL(req.url || "/", `http://127.0.0.1:${port}`);
  if (url.pathname.startsWith("/pr/")) {
    res.writeHead(200, { "content-type": types[".html"] });
    res.end(`<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Mock PR</title></head><body><main><h1>Mock pull request ${url.pathname.slice(4).replace(/[^0-9]/g, "")}</h1><p>Demo only.</p></main></body></html>`);
    return;
  }
  const path = normalize(routes[url.pathname] || url.pathname);
  if (path.includes("..")) {
    res.writeHead(400).end();
    return;
  }
  try {
    const body = await readFile(join(root, path));
    res.writeHead(200, { "content-type": types[extname(path)] || "application/octet-stream", "cache-control": "no-store" });
    res.end(body);
  } catch {
    res.writeHead(404, { "content-type": "text/plain" }).end("not found");
  }
});

server.listen(port, "127.0.0.1", () => {
  console.info(JSON.stringify({ event: "mock_provider_listening", url: `http://127.0.0.1:${port}` }));
});
