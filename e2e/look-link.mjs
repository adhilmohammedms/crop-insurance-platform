// Checks a public link the way a phone sees it, without logging in:  node look-link.mjs https://….trycloudflare.com
import { chromium, devices } from "@playwright/test";
import { measure } from "./layout.mjs";
const base = process.argv[2];
const browser = await chromium.launch();
const context = await browser.newContext({ ...devices["Pixel 7"], baseURL: base });
const page = await context.newPage();
const problems = [];
page.on("console", (m) => m.type() === "error" && !/401/.test(m.text()) && problems.push(m.text()));
page.on("pageerror", (e) => problems.push(String(e)));
const start = Date.now();
await page.goto("/"); await page.getByRole("heading", { name: "Who are you?" }).waitFor(); await page.screenshot({ path: "shots/link-home.png" });
console.log("home page after", Date.now() - start, "ms");
await page.getByRole("link", { name: "Farmer" }).click(); await page.getByRole("heading", { name: "Farmer login" }).waitFor();
console.log("login page after", Date.now() - start, "ms, https:", page.url().startsWith("https"), "secure:", await page.evaluate(() => isSecureContext));
console.log("service worker:", await page.evaluate(async () => (await navigator.serviceWorker.ready).active?.state));
const manifest = await (await context.request.get("/manifest.webmanifest")).json();
console.log("app name:", manifest.name, "| display:", manifest.display, "| icons:", (await Promise.all(manifest.icons.map(async (i) => (await context.request.get(i.src)).status()))).join(","));
console.log("camera, place, push:", await page.evaluate(() => [!!navigator.mediaDevices, !!navigator.geolocation, "PushManager" in window]));
console.log("layout:", await page.evaluate(measure));
await page.screenshot({ path: "shots/link-farmer.png" });
await page.goto("/officer/"); await page.getByRole("heading", { name: "Officer login" }).waitFor(); await page.screenshot({ path: "shots/link-officer.png" });
for (const path of ["/api/farmer/home", "/api/officer/overview", "/api/public/health", "/docs", "/openapi.json", "/.env"]) { const r = await context.request.get(path); console.log(path, r.status(), (r.headers()["content-type"] ?? "").split(";")[0], (await r.text()).slice(0, 90).replaceAll("\n", " ")); }
console.log("problems:", problems);
await browser.close();
