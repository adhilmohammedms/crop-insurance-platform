// Pictures of rarer states (test installation, stack.mjs up):  node look-changes.mjs [width]   → shots/rare-<name>-<width>.png
import { chromium } from "@playwright/test";
import { measure } from "./layout.mjs";
import { demoLogins } from "./logins.mjs";
import { photo, aerial } from "./pictures.mjs";
import { base, project, sql } from "./stack.mjs";
const logins = demoLogins(project), browser = await chromium.launch();
async function person(width, area) {
  const context = await browser.newContext({ baseURL: base, viewport: { width, height: width < 700 ? 780 : 900 }, serviceWorkers: "block", locale: "en-IN", timezoneId: "Asia/Kolkata" });
  const data = area === "farmer" ? { phone: "5550001006", password: logins.farmer } : { officer_id: "OFF-001", password: logins.officer };
  const answer = await context.request.post(`/api/${area}/login`, { data, headers: { "x-crop-app": "1" } });
  if (!answer.ok()) throw new Error(await answer.text());
  const page = await context.newPage();
  const shot = async (name) => {
    await page.waitForTimeout(400);
    for (const fault of await page.evaluate(measure)) console.log(`${name} ${width}: ${fault}`);
    await page.screenshot({ path: `shots/rare-${name}-${width}.png`, fullPage: !(await page.locator("dialog[open]").count()) });
  };
  /** Changes an answer of the server on its way to the page. */
  const change = (path, how) => page.route(path, async (r) => { const a = await r.fetch(); const j = await a.json(); how(j); await r.fulfill({ response: a, json: j }); });
  return { context, page, shot, change };
}
async function farmer(width) {
  const { page, shot, change, context } = await person(width, "farmer");
  await page.goto("/claims/new");
  await page.getByRole("radio").first().check(); await page.getByRole("button", { name: "Next" }).click();
  await page.getByRole("radio", { name: "Flood" }).check(); await page.getByRole("button", { name: "Today" }).click(); await page.getByRole("button", { name: "Next" }).click();
  await page.getByLabel("Tell us what happened").fill("The river came over the bank and half of the field is under water.");
  await page.getByLabel("Choose photos").setInputFiles(Array.from({ length: 10 }, photo)); await page.getByText(/Only 8 photos/).waitFor(); await page.waitForTimeout(3000); await shot("too-many");
  await change("**/api/farmer/files", (j) => { if (j.kind === "aerial") j.wrong_type = true; });
  await page.getByRole("button", { name: "Next" }).click(); await page.getByRole("radio", { name: /Normal colours/ }).check(); await page.getByLabel("Choose the image").setInputFiles(aerial(0.4)); await page.getByRole("slider").waitFor({ timeout: 30000 }); await shot("wrong-type");
  await page.getByRole("button", { name: "Next" }).click(); await shot("wrong-type-summary");
  const second = await context.newPage(); await second.goto("/claims/new"); await page.getByText("Open in another window").waitFor(); await shot("other-window"); await second.close();
  await page.getByRole("button", { name: "Continue here" }).click(); await page.getByRole("button", { name: "Send claim" }).waitFor();
  await page.route("**/api/farmer/claims", (r) => r.request().method() === "POST" ? r.fulfill({ status: 422, json: { error: { code: "too_late", message: "This claim comes too late. Damage must be reported within 30 days." } } }) : r.continue());
  await page.getByRole("button", { name: "Send claim" }).click(); await page.getByText(/comes too late/).waitFor(); await page.goto("/"); await page.getByText("Your claim was not sent").waitFor(); await shot("refused");
  await page.goto("/claims/new"); await page.getByRole("button", { name: "Delete this draft" }).click(); await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click(); await page.waitForTimeout(500);
  const code = sql("select c.code from claims c join scans s on s.claim_id = c.id join farmers f on f.user_id = c.farmer_id where f.phone = '5550001006' and s.state = 'done' limit 1") || sql("select c.code from claims c join farmers f on f.user_id = c.farmer_id where f.phone = '5550001006' limit 1");
  await page.goto(`/claims/${code}`); await page.getByRole("button", { name: "Verify" }).click(); await page.getByText("Nothing was changed.").waitFor(); await page.getByRole("button", { name: /Show all/ }).click(); await shot("verify");
}
async function officer(width) {
  const { page, shot, change } = await person(width, "officer");
  const code = sql("select c.code from claims c join scans s on s.claim_id = c.id where c.status = 'pending' and s.state = 'done' and c.chain_state = 'recorded' order by c.number limit 1");
  await change(`**/api/officer/claims/${code}`, (j) => { j.not_recorded = "DataChanged"; j.scans = [{ ...j.scans[0], state: "failed", id: "x", message: "The flood model stopped while it was working. Please try again." }, ...j.scans]; j.files.forEach((f) => { if (f.kind === "aerial") f.wrong_type = true; }); });
  await page.goto(`/officer/claims/${code}`); await page.getByRole("radio", { name: "Approve" }).check(); await page.getByLabel("Amount to pay").fill("1.5 lakh"); await page.getByRole("button", { name: "Check the payment" }).click(); await shot("not-recorded");
  await page.getByRole("button", { name: "Mark the field and check again" }).click(); await shot("ground");
  await page.keyboard.press("Escape");
  await change("**/api/officer/system", (j) => { j.chain.state = "mismatch"; j.chain.problem = "The blockchain was replaced or emptied: it does not hold the records this database knows about. Restore the blockchain data that belongs to this database."; });
  await page.goto("/officer/news"); await page.getByText("Nothing is recorded or paid right now.").waitFor(); await shot("mismatch");
  await page.goto("/officer/claims"); await page.locator("table").waitFor(); await shot("list");
}
const widths = process.argv[2] ? [Number(process.argv[2])] : [360, 1440];
for (const r of await Promise.allSettled(widths.flatMap((w) => [farmer(w), officer(w)]))) if (r.status === "rejected") console.log(String(r.reason).slice(0, 900));
await browser.close();
