import { randomBytes, randomInt, randomUUID } from "node:crypto";
import { expect, request, test as basic, type APIRequestContext, type Browser, type BrowserContext, type Locator, type Page } from "@playwright/test";
import { demoLogins } from "../logins.mjs";
import { aerial, photo } from "../pictures.mjs";
import { base, compose, project, sql } from "../stack.mjs";

export { aerial, compose, expect, photo, sql };
export const headers = { "x-crop-app": "1" };
const secret = randomBytes(9).toString("base64url");

/* ---------------------------------------------------------------- people */

export type Farmer = { phone: string; password: string; name: string; policy: string; api: APIRequestContext };
const letters = (n: number) => Array.from({ length: n }, () => "abcdefghijklmnopqrstuvwxyz"[randomInt(26)]).join("");
export const newPhone = () => "555" + String(randomInt(0, 10_000_000)).padStart(7, "0");

export async function newFarmer(area = 2): Promise<Farmer> {
  const api = await request.newContext({ baseURL: base, extraHTTPHeaders: headers });
  const phone = newPhone(), name = `Test ${letters(1).toUpperCase()}${letters(6)}`;
  const answer = await api.post("/api/farmer/register", {
    data: {
      name, phone, password: secret, village: "Testpur", district: "Testnad", state: "Karnataka", account_name: name, account_number: "00001234" + phone.slice(-4), bank_code: "DEMO0123456",
      plot: { name: "River field", survey_number: "12/3", crop: "maize", area_hectares: area, latitude: 12.5, longitude: 76.5 }, product_code: "FLOOD-SHIELD",
    },
  });
  expect(answer.status(), await answer.text()).toBe(201);
  const home = await (await api.get("/api/farmer/home")).json();
  return { phone, password: secret, name, policy: home.policies[0].id, api };
}

export async function sendClaim(f: Farmer, change: Record<string, unknown> = {}, flood?: number): Promise<string> {
  const add = async (kind: string, file: ReturnType<typeof photo>, more = {}) =>
    (await (await f.api.post("/api/farmer/files", { multipart: { kind, client_key: randomUUID(), file, ...more } })).json()).id as string;
  const files = [await add("photo", photo())];
  if (flood !== undefined) files.push(await add("aerial", aerial(flood), { image_type: "colour" }));
  const answer = await f.api.post("/api/farmer/claims", {
    data: { key: randomUUID(), policy_id: f.policy, crop: "maize", cause: "flood", damage_at: new Date(Date.now() - 60_000).toISOString(), description: "The river came over the bank this morning.", files, ...change },
  });
  expect(answer.status(), await answer.text()).toBe(201);
  return (await answer.json()).code;
}
export async function claimState(f: Farmer, code: string) {
  return (await f.api.get(`/api/farmer/claims/${code}`)).json();
}
export const recorded = (f: Farmer, code: string) => expect.poll(async () => (await claimState(f, code)).chain_state, { timeout: 40_000 }).toBe("recorded");
export const scanned = (f: Farmer, code: string) => expect.poll(async () => (await claimState(f, code)).damage_percent, { timeout: 40_000 }).not.toBeNull();

export async function officerApi(): Promise<APIRequestContext> {
  const api = await request.newContext({ baseURL: base, extraHTTPHeaders: headers });
  const answer = await api.post("/api/officer/login", { data: { officer_id: "OFF-001", password: demoLogins(project).officer } });
  expect(answer.status()).toBe(200);
  return api;
}

const opened: BrowserContext[] = [], faults: string[] = [];
/** A window for one person. It is closed after the test, and a script error in it fails the test. */
export async function open(browser: Browser, who: APIRequestContext | null, options: object = {}): Promise<{ context: BrowserContext; page: Page }> {
  const context = await browser.newContext({ ...options, baseURL: base, storageState: who ? await who.storageState() : undefined });
  opened.push(context);
  context.on("weberror", (e) => faults.push(String(e.error().stack ?? e.error())));
  return { context, page: await context.newPage() };
}

export const test = basic.extend<{ farmer: Farmer; officer: APIRequestContext; tidy: void }, { officerSession: APIRequestContext }>({
  farmer: async ({}, use) => { const f = await newFarmer(); await use(f); await f.api.dispose(); },
  officerSession: [async ({}, use) => { const api = await officerApi(); await use(api); await api.dispose(); }, { scope: "worker" }],
  tidy: [async ({ context }, use) => {
    context.on("weberror", (e) => faults.push(String(e.error().stack ?? e.error())));
    await use();
    await Promise.all(opened.splice(0).map((c) => c.close()));
    expect(faults.splice(0), "script errors in the page").toEqual([]);
  }, { auto: true }],
  officer: async ({ officerSession }, use) => use(officerSession),
});

/* ---------------------------------------------------------------- pages */

export const next = (page: Page) => page.getByRole("button", { name: /^(Next|Skip)$/ }).click();
export const heading = (page: Page, name: string | RegExp) => page.getByRole("heading", { level: 1, name });
export const main = (page: Page): Locator => page.getByRole("main");

/** Fills the form up to the page "Picture from above". */
export async function fillClaim(page: Page, cause = "Flood", photos = [photo()]) {
  await expect(heading(page, "Which field?")).toBeVisible();
  await page.getByRole("radio", { name: /River field/ }).check();
  await next(page);
  await page.getByRole("radio", { name: cause }).check();
  await page.getByRole("button", { name: "Today" }).click();
  await next(page);
  await page.getByLabel("Tell us what happened").fill("The river came over the bank and half of the field is under water.");
  await page.getByLabel("Choose photos").setInputFiles(photos);
  await expect(page.getByText("Uploaded", { exact: true })).toHaveCount(photos.length);
  await next(page);
  await expect(heading(page, "Picture from above")).toBeVisible();
}
