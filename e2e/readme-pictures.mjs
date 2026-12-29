// Takes the pictures for the README from the running demo (computer-drawn photos, fictional people):  node readme-pictures.mjs
import { chromium } from "@playwright/test";
import { demoLogins } from "./logins.mjs";
process.env.COMPOSE_PROJECT ??= "crop-insurance";
const { sql } = await import("./stack.mjs");
const claim = (number) => sql(`select code from claims where number = ${number}`), who = (number) => sql(`select f.phone from claims c join farmers f on f.user_id = c.farmer_id where c.number = ${number}`);
const base = process.env.BASE_URL ?? "http://127.0.0.1:8080", words = demoLogins("crop-insurance"), browser = await chromium.launch();
async function login(path, field, name, word, size) {
  const page = await (await browser.newContext({ baseURL: base, viewport: size, deviceScaleFactor: 1.5, serviceWorkers: "block", locale: "en-IN", timezoneId: "Asia/Kolkata" })).newPage();
  await page.goto(path); await page.getByLabel(field).fill(name); await page.getByLabel("Password", { exact: true }).fill(word); await page.getByRole("button", { name: "Log in" }).click();
  await page.getByRole("heading", { name: /Hello|Policies/ }).waitFor();
  return page;
}
const phone = { width: 390, height: 800 };
async function shot(page, name, path, before) {
  await page.goto(path); await page.locator("h1").waitFor(); await page.waitForLoadState("networkidle");
  await before?.(page); await page.waitForTimeout(500); await page.screenshot({ path: `shots/readme-${name}.png` });
}
const top = (text, up) => async (p) => { await p.getByRole("heading", { name: text }).first().evaluate((e, u) => scrollTo(0, e.getBoundingClientRect().top + scrollY - u), up); };
const [lakshmi, ravi, officer] = await Promise.all([login("/login", "Mobile number", who(2), words.farmer, phone), login("/login", "Mobile number", who(1), words.farmer, phone), login("/officer/login", "Officer ID", "OFF-001", words.officer, { width: 1360, height: 860 })]);
await shot(ravi, "home", "/"); await shot(ravi, "paid", `/claims/${claim(1)}`);
await shot(lakshmi, "flood", `/claims/${claim(2)}`, top("Flood check", 90));
await shot(officer, "case", `/officer/claims/${claim(2)}`, async (p) => { await p.getByRole("radio", { name: "Approve" }).check(); await p.getByLabel("Amount to pay").fill("50000"); await top("Flood check", 60)(p); });
await browser.close();
