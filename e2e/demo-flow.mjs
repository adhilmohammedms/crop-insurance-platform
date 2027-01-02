// Walks through the whole demo on any installation, like a person would: the farmer sends a flood claim, the officer pays, both verify.
//   BASE_URL=https://... LOGINS='{"farmer":"...","officer":"..."}' node demo-flow.mjs [<phone photo> <colour aerial image>]
// Without pictures it draws its own. It leaves one paid demo claim behind. LOGINS is the answer of:  python -m app.cli demo-logins --json
import { mkdirSync } from "node:fs";
import { chromium } from "@playwright/test";
import * as drawn from "./pictures.mjs";
const photo = process.argv[2] ?? drawn.photo(), aerial = process.argv[3] ?? drawn.aerial(0.4), words = JSON.parse(process.env.LOGINS), base = process.env.BASE_URL, began = Date.now();
const say = (...text) => console.log(`${((Date.now() - began) / 1000).toFixed(0).padStart(4)} s `, ...text);
const browser = await chromium.launch();
const window = await browser.newContext({ baseURL: base, ignoreHTTPSErrors: !!process.env.TEST_CERTIFICATE, viewport: { width: 1360, height: 860 }, locale: "en-IN", timezoneId: "Asia/Kolkata" });
window.setDefaultTimeout(40_000);
let page;
async function login(path, field, name, word) {                       // both portals in one window, in two tabs
  page = await window.newPage(); await page.goto(path); await page.getByLabel(field).fill(name); await page.getByLabel("Password", { exact: true }).fill(word);
  await page.getByRole("button", { name: "Log in" }).click(); await page.getByRole("heading", { name: /Hello|Policies/ }).waitFor(); return page;
}
try {
  const farmer = await login("/login", "Mobile number", process.env.FARMER ?? "5550001004", words.farmer);
  const officer = await login("/officer/login", "Officer ID", "OFF-001", words.officer);
  say("both are logged in");
  const next = () => farmer.getByRole("button", { name: "Next" }).click();
  page = farmer; await farmer.goto("/claims/new"); await farmer.getByRole("radio").first().check(); await next();
  await farmer.getByRole("radio", { name: "Flood" }).check(); await farmer.getByRole("button", { name: "Today" }).click(); await next();
  await farmer.getByLabel("Tell us what happened").fill("After heavy rain the field is under water and the plants are turning yellow.");
  await farmer.getByLabel("Choose photos").setInputFiles(photo); await next();
  await farmer.getByRole("radio", { name: /Normal colours/ }).check(); await farmer.getByLabel("Choose the image").setInputFiles(aerial);
  const scan = Date.now(); await farmer.getByRole("slider").waitFor({ timeout: 180_000 });
  say("flood check:", await farmer.locator(".big-number").first().innerText(), `after ${Math.round((Date.now() - scan) / 1000)} s`);
  await next(); await farmer.getByRole("button", { name: "Send claim" }).click(); await farmer.getByText("Your claim was sent.").waitFor();
  const code = await farmer.getByRole("heading", { level: 1 }).innerText(); say("sent as", code);
  await farmer.getByText("Recorded on the blockchain").waitFor(); say("recorded on the blockchain");
  page = officer; await officer.goto("/officer/claims/" + code);
  const box = officer.getByRole("complementary", { name: "Decision" });
  await box.getByRole("radio", { name: "Approve" }).check(); await box.getByLabel("Amount to pay").fill("2000"); await box.getByRole("button", { name: "Check the payment" }).click();
  await officer.getByRole("dialog").getByRole("button", { name: "Pay ₹2,000" }).click(); await box.getByRole("heading", { name: "Approved and paid" }).waitFor(); say("approved and paid");
  await officer.getByRole("button", { name: "Verify" }).click(); await officer.getByText("Nothing was changed.").waitFor(); say("the officer verified it");
  page = farmer; await farmer.getByRole("heading", { name: "You received" }).waitFor(); say("the farmer sees the money:", await farmer.getByText(/^TXN\d+$/).first().innerText());
  await farmer.getByRole("button", { name: "Verify" }).click(); await farmer.getByText("Nothing was changed.").waitFor(); say("the farmer verified it. Everything works.");
} catch (error) {
  console.log("FAILED:", String(error).slice(0, 700)); mkdirSync("test-results", { recursive: true }); await page?.screenshot({ path: "test-results/demo-flow-error.png" }); process.exitCode = 1;
}
await browser.close();
