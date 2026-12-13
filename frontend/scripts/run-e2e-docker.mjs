/**
 * Runs Playwright E2E inside Docker against the live Nginx container while
 * presenting https://localhost on loopback so SameSite/Secure cookies and
 * presigned /storage/uploads/ URLs match browser origin identically to host.
 */

import { spawn } from "node:child_process";
import net from "node:net";

const upstreamHost = process.env.NGINX_UPSTREAM_HOST || "nginx";
const upstreamPort = Number.parseInt(process.env.NGINX_UPSTREAM_PORT || "8443", 10);

const proxy = net.createServer((clientSocket) => {
  const upstreamSocket = net.connect(upstreamPort, upstreamHost);
  clientSocket.pipe(upstreamSocket);
  upstreamSocket.pipe(clientSocket);
  clientSocket.on("error", () => upstreamSocket.destroy());
  upstreamSocket.on("error", () => clientSocket.destroy());
});

proxy.listen(443, "127.0.0.1", () => {
  const extraArgs = process.argv.slice(2);
  const child = spawn("npx", ["playwright", "test", ...extraArgs], {
    stdio: "inherit",
    env: { ...process.env, E2E_BASE_URL: "https://localhost" },
  });
  child.on("exit", (code) => {
    proxy.close();
    process.exit(code ?? 1);
  });
});
