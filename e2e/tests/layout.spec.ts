import AxeBuilder from "@axe-core/playwright";
import { measure } from "../layout.mjs";
import { expect, open, recorded, scanned, sendClaim, test, type Farmer } from "./helpers";
import { newFarmer } from "./helpers";
import type { APIRequestContext, Page } from "@playwright/test";

const SIZES = [360, 390, 768, 1024, 1440];
let farmer: Farmer, flood: string, plain: string, rejected: string;

test.beforeAll(async ({ officerSession }) => {
  farmer = await newFarmer();
  const others = [await newFarmer(), await newFarmer()];
  [flood, plain, rejected] = await Promise.all([sendClaim(farmer, {}, 0.35), sendClaim(others[0]), sendClaim(others[1])]);
  await Promise.all([scanned(farmer, flood), recorded(farmer, flood), recorded(others[1], rejected)]);
  const { evidence_version: seen } = await (await officerSession.get(`/api/officer/claims/${rejected}`)).json();
  const answer = await officerSession.post(`/api/officer/claims/${rejected}/reject`, { data: { seen, reason_type: "photos_unclear", reason_text: "The photo is too dark. Please take a new one in daylight." } });
  expect(answer.status()).toBe(200);
  rejectedFarmer = others[1];
});
let rejectedFarmer: Farmer;

async function look(page: Page, path: string) {
  await page.goto(path);
  await expect(page.locator("h1, h2").first()).toBeVisible();
  await page.waitForFunction(() => !document.querySelector(".skeleton, .spin"));
  for (const width of SIZES) {
    await page.setViewportSize({ width, height: 800 });
    expect.soft(await page.evaluate(measure), `${path} at ${width} px`).toEqual([]);
    if (width === 390 || width === 1440) {
      const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
      expect.soft(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`), `${path} at ${width} px, accessibility`).toEqual([]);
    }
  }
}

test("the layout checker really finds faults", async ({ page }) => {
  await page.setContent(`<div class="card" style="width:120px;padding:10px;overflow-wrap:anywhere"><b style="white-space:nowrap">TXN20261229000066646</b><p>Abcdefghijklmnopqr</p></div><div style="width:3000px">wide</div>`);
  const found = (await page.evaluate(measure)).join("\n");
  expect(found).toContain("text runs over the edge");
  expect(found).toContain("word broken over two lines");
  expect(found).toContain("scrolls sideways");
});

const farmerPages = ["/", "/claims", "/claims/new", "/alerts", "/account", "/fields/new", "/policies/new"];
for (const path of ["/welcome", "/login", "/register", "/officer/login"]) test(`page ${path}`, async ({ page }) => look(page, path));
for (const path of farmerPages) test(`farmer page ${path}`, async ({ browser }) => look((await open(browser, farmer.api)).page, path));
test("farmer claim with a flood map", async ({ browser }) => look((await open(browser, farmer.api)).page, `/claims/${flood}`));
test("farmer claim that was rejected", async ({ browser }) => { await expect.poll(async () => (await (await rejectedFarmer.api.get(`/api/farmer/claims/${rejected}`)).json()).status, { timeout: 30_000 }).toBe("rejected"); await look((await open(browser, rejectedFarmer.api)).page, `/claims/${rejected}`); });
const office = (path: () => string) => async ({ browser, officer }: { browser: import("@playwright/test").Browser; officer: APIRequestContext }) => look((await open(browser, officer)).page, path());
for (const path of ["/officer/", "/officer/policies/FLOOD-SHIELD", "/officer/farmers/FRM-0006", "/officer/claims?status=all", "/officer/news"]) test(`officer page ${path}`, office(() => path));
test("officer claim with a flood map", office(() => `/officer/claims/${flood}`));
test("officer claim without an aerial image", office(() => `/officer/claims/${plain}`));
