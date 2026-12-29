// The demo logins of a running installation. They are random for each one and are never written into the repo.
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
const folder = fileURLToPath(new URL("..", import.meta.url));
export function demoLogins(project = process.env.COMPOSE_PROJECT ?? "crop-insurance") {
  return JSON.parse(execFileSync("docker", ["compose", "-p", project, "exec", "-T", "api", "python", "-m", "app.cli", "demo-logins", "--json"], { cwd: folder, encoding: "utf8" }));
}
