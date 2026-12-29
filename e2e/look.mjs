// Pictures of every page at five sizes, plus automatic checks for sideways scrolling, cut-off text and small buttons.
//   node look.mjs [farmer|officer|all] [name filter]
import { mkdirSync } from "node:fs";
import { chromium } from "@playwright/test";
import { measure } from "./layout.mjs";
import { demoLogins } from "./logins.mjs";

const base = process.env.BASE_URL ?? "http://127.0.0.1:8080";
const [which = "all", filter = ""] = process.argv.slice(2);
const sizes = (process.env.SIZES ?? "360,390,768,1024,1440").split(",").map(Number);
const logins = demoLogins();
const headers = { "x-crop-app": "1" };
const browser = await chromium.launch();

async function session(area) {
  const context = await browser.newContext({ baseURL: base });
  const data = area === "farmer" ? { phone: "5550001006", password: logins.farmer } : { officer_id: "OFF-001", password: logins.officer };
  const answer = await context.request.post(`/api/${area}/login`, { data, headers });
  if (!answer.ok()) throw new Error(`${area} login: ${answer.status()} ${await answer.text()}`);
  const list = await (await context.request.get(`/api/${area}/claims${area === "officer" ? "?status=all" : ""}`, { headers })).json();
  const state = await context.storageState();
  await context.close();
  return { state, claims: list.claims };
}
const find = (claims, test) => claims.find(test)?.code;

const jobs = [];
if (which !== "officer") {
  const { state, claims } = await session("farmer");
  const home = await (async () => { const c = await browser.newContext({ baseURL: base, storageState: state }); const h = await (await c.request.get("/api/farmer/home", { headers })).json(); await c.close(); return h; })();
  jobs.push(["farmer-login", "/login"], ["farmer-register", "/register"]);
  for (const [name, path] of [["home", "/"], ["claims", "/claims"], ["alerts", "/alerts"], ["account", "/account"], ["policy", `/policies/${home.policies[0].id}`], ["add-field", "/fields/new"], ["add-policy", `/policies/new?plot=${home.plots[1].id}`],
    ["approved", `/claims/${find(claims, (c) => c.status === "approved")}`], ["rejected", `/claims/${find(claims, (c) => c.status === "rejected")}`], ["pending", `/claims/${find(claims, (c) => c.status === "pending")}`], ["report", "/claims/new"], ["missing", "/claims/CLM-0"]]) jobs.push(["farmer-" + name, path, state]);
}
if (which !== "farmer") {
  const { state, claims } = await session("officer");
  jobs.push(["officer-login", "/officer/login"]);
  for (const [name, path] of [["policies", "/officer/"], ["product", "/officer/policies/FLOOD-SHIELD"], ["farmer", "/officer/farmers/FRM-0006"], ["claims", "/officer/claims"], ["claims-all", "/officer/claims?status=all"], ["news", "/officer/news"],
    ["flood", `/officer/claims/${find(claims, (c) => c.status === "pending" && c.damage_percent != null)}`], ["manual", `/officer/claims/${find(claims, (c) => c.status === "pending" && c.cause === "drought")}`], ["approved", `/officer/claims/${find(claims, (c) => c.status === "approved")}`], ["rejected", `/officer/claims/${find(claims, (c) => c.status === "rejected")}`]]) jobs.push(["officer-" + name, path, state]);
}

mkdirSync("shots", { recursive: true });
let problems = 0;
const tasks = jobs.filter(([name]) => name.includes(filter)).flatMap(([name, path, state]) => sizes.map((width) => ({ name, path, state, width })));
async function worker() {
  for (let t; (t = tasks.shift()); ) {
    const context = await browser.newContext({ baseURL: base, storageState: t.state, viewport: { width: t.width, height: t.width < 700 ? 780 : 900 }, deviceScaleFactor: 1, isMobile: t.width < 700, hasTouch: t.width < 1000, serviceWorkers: "block" });
    const page = await context.newPage();
    const errors = [];
    page.on("console", (m) => m.type() === "error" && !/404|401/.test(m.text()) && errors.push(m.text()));
    page.on("pageerror", (e) => errors.push(String(e)));
    await page.goto(t.path);
    await page.waitForLoadState("networkidle").catch(() => {});
    await page.waitForFunction(() => !document.querySelector(".skeleton, .spin") && [...document.images].every((i) => i.complete || i.loading === "lazy"), null, { timeout: 8000 }).catch(() => errors.push("still loading"));
    errors.push(...(await page.evaluate(measure)));
    await page.screenshot({ path: `shots/${t.name}-${t.width}.png`, fullPage: true });
    if (errors.length) { problems += errors.length; console.log(`${t.name} ${t.width}:\n   ` + [...new Set(errors)].slice(0, 8).join("\n   ")); }
    await context.close();
  }
}
await Promise.all(Array.from({ length: 5 }, worker));
await browser.close();
console.log(problems ? `${problems} things to look at` : "no layout problems found");
