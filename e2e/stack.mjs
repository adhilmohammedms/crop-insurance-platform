// A separate installation for the browser tests, with its own database and blockchain, on port 8090:
//   node stack.mjs up      start it (built from the current code) with a stand-in flood model
//   node stack.mjs stop    stop it, the data stays
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

export const project = process.env.COMPOSE_PROJECT ?? "crop-e2e";
export const base = process.env.BASE_URL ?? "http://127.0.0.1:8090";
const root = fileURLToPath(new URL("..", import.meta.url));
const env = { ...process.env, PORT: "8090", BIND_ADDRESS: "127.0.0.1", MODELS_DIR: "./e2e/.models", MSYS_NO_PATHCONV: "1" };
const run = (args, options = {}) => execFileSync("docker", args, { cwd: root, env, encoding: "utf8", stdio: ["ignore", "pipe", "inherit"], ...options });
export const compose = (...args) => run(["compose", "-p", project, "-f", "docker-compose.yml", "-f", "e2e/test-settings.yml", ...args]);
export const sql = (query) => compose("exec", "-T", "db", "psql", "-U", "crop", "-tAc", query).trim();

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  if (process.argv[2] === "stop") compose("stop");
  else {
    const models = root + "e2e/.models";
    compose("build", "setup", "model", "web");
    if (!existsSync(models + "/flood_infrared.onnx")) {
      mkdirSync(models, { recursive: true });
      run(["run", "--rm", "--user", "0:0", "-v", `${models}:/out`, "crop-insurance/model", "python", "make_test_model.py", "/out"]);
    }
    compose("up", "-d");
    console.log(`running at ${base}`);
  }
}
