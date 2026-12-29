import { randomBytes } from "node:crypto";
import { claimState, compose, expect, fillClaim, heading, headers, main, newFarmer, next, open, photo, recorded, sendClaim, sql, test } from "./helpers";

test("broken, wrong and huge files are refused with a clear message, good ones still work", async ({ browser, farmer }, info) => {
  const { page } = await open(browser, farmer.api, { ...info.project.use });
  await page.goto("/claims/new");
  await page.getByRole("radio", { name: /River field/ }).check(); await next(page);
  await page.getByRole("radio", { name: "Flood" }).check(); await page.getByRole("button", { name: "Today" }).click(); await next(page);
  const input = page.getByLabel("Choose photos");
  const good = photo();
  await input.setInputFiles([
    { name: "broken.png", mimeType: "image/png", buffer: good.buffer.subarray(0, good.buffer.length >> 1) },
    { name: "notes.jpg", mimeType: "image/jpeg", buffer: Buffer.from("this is only text") },
  ]);
  await expect(page.getByText(/cannot be opened as an image/)).toHaveCount(2);
  await input.setInputFiles({ name: "huge.jpg", mimeType: "image/jpeg", buffer: Buffer.concat([Buffer.from([0xff, 0xd8, 0xff]), randomBytes(21 * 1024 * 1024)]) });
  await expect(page.getByText("huge.jpg is larger than 20 MB. Please choose a smaller photo.")).toBeVisible();
  await next(page);
  await expect(page.getByText("Please write a little more")).toBeVisible();
  for (const n of [2, 1]) await page.getByRole("button", { name: `Remove Photo ${n}` }).click();
  await input.setInputFiles(good);
  await expect(page.getByText("Uploaded", { exact: true })).toBeVisible();
});

test("the network is lost during an upload: nothing is lost and it goes on by itself", async ({ browser, farmer }, info) => {
  const { page, context } = await open(browser, farmer.api, { ...info.project.use });
  await page.goto("/claims/new");
  await page.getByRole("radio", { name: /River field/ }).check(); await next(page);
  await page.getByRole("radio", { name: "Flood" }).check(); await page.getByRole("button", { name: "Today" }).click(); await next(page);
  await page.getByLabel("Tell us what happened").fill("Water everywhere since this morning.");
  await context.setOffline(true);
  await page.getByLabel("Choose photos").setInputFiles(photo());
  await expect(page.getByText("On this phone. Waiting for the internet")).toBeVisible();
  await expect(page.getByText(/You are offline/).first()).toBeVisible();
  await next(page); await next(page);
  await page.getByRole("button", { name: "Send claim" }).click();
  await expect(page.getByText("Waiting for the internet.").first()).toBeVisible();
  await context.setOffline(false);
  await expect(page.getByText("Your claim was sent.")).toBeVisible({ timeout: 45_000 });
});

test("a half-filled claim survives closing the app and logging in again", async ({ browser, farmer }, info) => {
  const { page, context } = await open(browser, farmer.api, { ...info.project.use });
  await page.goto("/claims/new");
  await fillClaim(page);
  await page.goto("about:blank");
  await page.goto("/");
  await page.getByRole("link", { name: /Finish your claim/ }).click();
  await expect(heading(page, "Picture from above")).toBeVisible();
  // the login runs out
  await context.clearCookies();
  await next(page);
  await page.getByRole("button", { name: "Send claim" }).click();
  await expect(page.getByText("Your unsent claim is still on this phone.")).toBeVisible();
  await page.getByLabel("Mobile number").fill(farmer.phone);
  await page.getByLabel("Password", { exact: true }).fill(farmer.password);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByText(/Your claim (was sent\.|CLM-\S+ was sent)/).first()).toBeVisible({ timeout: 45_000 });
  await expect.poll(() => sql(`select count(*) from claims c join farmers f on f.user_id = c.farmer_id where f.phone = '${farmer.phone}'`)).toBe("1");
});

test("dates in the future, before the cover, and a second claim for the same day are stopped", async ({ browser, farmer }, info) => {
  const first = await sendClaim(farmer);
  const { page } = await open(browser, farmer.api, { ...info.project.use });
  await page.goto("/claims/new");
  await page.getByRole("radio", { name: /River field/ }).check(); await next(page);
  await page.getByRole("radio", { name: "Flood" }).check();
  await page.getByRole("button", { name: "Yesterday" }).click(); await next(page);
  await expect(page.getByText(/This policy started on/)).toBeVisible();
  const later = new Date(Date.now() + 3 * 86_400_000).toISOString().slice(0, 10);
  await page.getByLabel("Day").fill(later); await next(page);
  await expect(page.getByText(/This is in the future/)).toBeVisible();
  await page.getByRole("button", { name: "Today" }).click();
  await page.getByLabel("Time (about)").fill("00:01"); await next(page);
  await page.getByLabel("Tell us what happened").fill("The same flood again, by mistake.");
  await page.getByLabel("Choose photos").setInputFiles(photo());
  await expect(page.getByText("Uploaded", { exact: true })).toBeVisible();
  await next(page); await next(page);
  await page.getByRole("button", { name: "Send claim" }).click();
  await expect(page.getByText(/You already sent a claim for this field and date/)).toBeVisible();
  await page.getByRole("link", { name: `Open ${first}` }).click();
  await expect(heading(page, first)).toBeVisible();
});

test("a farmer cannot open another farmer's claim or any officer page", async ({ browser, farmer }, info) => {
  const other = await newFarmer();
  const code = await sendClaim(other);
  const { page } = await open(browser, farmer.api, { ...info.project.use });
  await page.goto(`/claims/${code}`);
  await expect(page.getByRole("heading", { name: "Not found" })).toBeVisible();
  const file = (await claimState(other, code)).files[0].original as string;
  expect((await farmer.api.get(file)).status()).toBe(404);
  expect((await farmer.api.get("/api/officer/overview")).status()).toBe(401);
  await page.goto("/officer/claims");
  await expect(page.getByRole("heading", { name: "Officer login" })).toBeVisible();
});

test("requests from another website are refused", async ({ farmer, playwright, baseURL }) => {
  const state = await farmer.api.storageState();
  const foreign = await playwright.request.newContext({ baseURL, storageState: state });
  expect((await foreign.post("/api/farmer/logout")).status()).toBe(403);
  await foreign.dispose();
});

test("two officers decide at the same moment: one decision, one payment", async ({ browser, farmer, officer, playwright, baseURL }, info) => {
  const code = await sendClaim(farmer);
  await recorded(farmer, code);
  const id = "OFF-T" + randomBytes(4).toString("hex").toUpperCase();
  const made = compose("exec", "-T", "api", "python", "-m", "app.cli", "create-officer", id, "Second Tester");
  const second = await playwright.request.newContext({ baseURL, extraHTTPHeaders: headers });
  expect((await second.post("/api/officer/login", { data: { officer_id: id, password: made.match(/assword:?\s+(\S+)/)![1] } })).status()).toBe(200);
  const desks = await Promise.all([officer, second].map((o) => open(browser, o, { ...info.project.use })));
  await Promise.all(desks.map(async ({ page }, i) => {
    await page.goto(`/officer/claims/${code}`);
    const box = page.getByRole("complementary", { name: "Decision" });
    await box.getByRole("radio", { name: "Approve" }).check();
    await box.getByLabel("Amount to pay").fill(String(10_000 + i));
    await box.getByRole("button", { name: "Check the payment" }).click();
  }));
  await Promise.all(desks.map(({ page }) => page.getByRole("dialog").getByRole("button", { name: /^Pay/ }).click()));
  await expect.poll(async () => (await claimState(farmer, code)).status, { timeout: 40_000 }).toBe("approved");
  expect(sql(`select count(*) from decisions d join claims c on c.id = d.claim_id where c.code = '${code}'`)).toBe("1");
  for (const { page } of desks) await expect(page.getByRole("complementary", { name: "Decision" }).getByRole("heading", { name: "Approved and paid" })).toBeVisible({ timeout: 30_000 });
});

test("new evidence while the officer confirms stops the decision", async ({ browser, farmer, officer }, info) => {
  const code = await sendClaim(farmer);
  await recorded(farmer, code);
  const { page } = await open(browser, officer, { ...info.project.use });
  await page.goto(`/officer/claims/${code}`);
  const box = page.getByRole("complementary", { name: "Decision" });
  await box.getByRole("radio", { name: "Approve" }).check();
  await box.getByLabel("Amount to pay").fill("1000");
  await box.getByRole("button", { name: "Check the payment" }).click();
  const added = await officer.post(`/api/officer/claims/${code}/aerial`, { multipart: { image_type: "colour", file: (await import("./helpers")).aerial(0.5) } });
  expect(added.status()).toBe(201);
  await page.getByRole("dialog").getByRole("button", { name: /^Pay/ }).click();
  await expect(main(page).getByText(/New evidence arrived|flood check is still running/).first()).toBeVisible();
  expect((await claimState(farmer, code)).status).toBe("pending");
});

test("wrong passwords are limited", async ({ browser, farmer }, info) => {
  const { page } = await open(browser, null, { ...info.project.use });
  await page.goto("/login");
  await page.getByLabel("Mobile number").fill(farmer.phone);
  await page.getByLabel("Password", { exact: true }).fill("not-the-password");
  for (let i = 0; i < 5; i++) {
    await page.getByRole("button", { name: "Log in" }).click();
    await expect(page.getByText(/password is not correct|Too many attempts/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Log in" })).toBeEnabled();
  }
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByText(/Too many attempts/)).toBeVisible();
});
