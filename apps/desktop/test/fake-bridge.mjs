// A stand-in for the Python bridge: answers /health; exits after CRASH_AFTER_MS if set.
import { createServer } from "node:http";

const port = Number(process.env.FAKE_PORT);
const server = createServer((req, res) => {
  res.writeHead(req.url === "/health" ? 200 : 404, { "Content-Type": "application/json" });
  res.end(JSON.stringify({ ok: true }));
});
server.listen(port, "127.0.0.1");
if (process.env.CRASH_AFTER_MS) setTimeout(() => process.exit(3), Number(process.env.CRASH_AFTER_MS));
process.on("SIGTERM", () => server.close(() => process.exit(0)));
