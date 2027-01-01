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

test("two farmers on one phone: nothing of the first is shown to or sent by the second", async ({ browser, farmer }, info) => {
  const other = await newFarmer();
  const { page, context } = await open(browser, farmer.api, { ...info.project.use });
  await page.goto("/claims/new");
  await fillClaim(page);
  const second = await context.newPage();                                    // the first window stays open
  await second.goto("/account");
  await expect(heading(second, "My account")).toBeVisible();                 // logged in, before the login runs out
  await context.clearCookies();                                              // the login of the first farmer ran out
  await second.goto("/login");
  await second.getByLabel("Mobile number").fill(other.phone);
  await second.getByLabel("Password", { exact: true }).fill(other.password);
  await second.getByRole("button", { name: "Log in" }).click();
  await expect(second.getByRole("heading", { name: `Hello, ${other.name.split(" ")[0]}` })).toBeVisible();
  await expect(second.getByText("Finish your claim")).toHaveCount(0);
  // the first window must not go on under the name of the second farmer
  await expect(page.getByText("half of the field")).toHaveCount(0);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: `Hello, ${other.name.split(" ")[0]}` })).toBeVisible();
  expect(sql(`select count(*) from claims c join farmers f on f.user_id = c.farmer_id where f.phone in ('${farmer.phone}', '${other.phone}')`)).toBe("0");
  await other.api.dispose();
});

test("photos that the server cleaned up are sent again from the phone", async ({ browser, farmer }, info) => {
  const { page } = await open(browser, farmer.api, { ...info.project.use });
  await page.goto("/claims/new");
  await fillClaim(page);
  sql(`delete from claim_files where claim_id is null and uploaded_by = (select user_id from farmers where phone = '${farmer.phone}')`);
  await next(page);
  await page.getByRole("button", { name: "Send claim" }).click();
  await expect(page.getByText("Your claim was sent.")).toBeVisible({ timeout: 45_000 });
  await expect(main(page).getByRole("button", { name: "Open Photo 1" })).toBeVisible();
  // and the form is empty again for the next claim
  await page.goto("/claims/new");
  await expect(page.getByRole("radio", { name: /River field/ })).not.toBeChecked();
});

test("the same draft in two windows: the newest one goes on", async ({ browser, farmer }, info) => {
  const { page, context } = await open(browser, farmer.api, { ...info.project.use });
  await page.goto("/claims/new");
  await fillClaim(page);
  const newer = await context.newPage();
  await newer.goto("/claims/new");
  await expect(heading(newer, "Picture from above")).toBeVisible();
  await expect(page.getByText("Open in another window")).toBeVisible();
  await page.getByRole("button", { name: "Continue here" }).click();
  await expect(heading(page, "Picture from above")).toBeVisible();
  await expect(newer.getByText("Open in another window")).toBeVisible();
});

test("a claim that arrived although the answer got lost is not mixed up with a later change", async ({ browser, farmer }, info) => {
  const { page } = await open(browser, farmer.api, { ...info.project.use });
  await page.goto("/claims/new");
  await fillClaim(page);
  await next(page);
  let lost = false;
  await page.route("**/api/farmer/claims", async (route) => {
    if (route.request().method() !== "POST" || lost) return route.continue();
    lost = true;
    await route.fetch();                                                     // the server has it, the phone never hears about it
    await route.abort();
  });
  await page.getByRole("button", { name: "Send claim" }).click();
  await expect(page.getByText("Waiting for the internet.").first()).toBeVisible();
  await page.getByRole("button", { name: "Change something" }).click();
  await page.getByRole("button", { name: /^Change: Description/ }).click();
  await page.getByLabel("Tell us what happened").fill("Only a small corner is under water, I was wrong.");
  await next(page); await next(page);
  await page.getByRole("button", { name: "Send claim" }).click();
  await expect(page.getByText(/This claim has arrived as CLM-/)).toBeVisible({ timeout: 45_000 });
  await page.getByRole("button", { name: /^Open CLM-/ }).click();
  await expect(main(page).getByText("half of the field is under water")).toBeVisible();
});

test("the officer's text is still there after logging in again, and unclear amounts are never guessed", async ({ browser, farmer, officer }, info) => {
  const code = await sendClaim(farmer);
  await recorded(farmer, code);
  const { page, context } = await open(browser, officer, { ...info.project.use });
  await page.goto(`/officer/claims/${code}`);
  const box = page.getByRole("complementary", { name: "Decision" });
  await box.getByRole("radio", { name: "Approve" }).check();
  for (const unclear of ["1.5 lakh", "5e4", "50.000"]) {
    await box.getByLabel("Amount to pay").fill(unclear);
    await box.getByRole("button", { name: "Check the payment" }).click();
    await expect(box.getByText("Please type only the number, for example 1,50,000.")).toBeVisible();
    await expect(page.getByRole("dialog")).toHaveCount(0);
  }
  await box.getByRole("radio", { name: "Reject" }).check();
  await box.getByLabel("Reason").selectOption({ index: 1 });
  await box.getByLabel("Explain it to the farmer").fill("The photos show another field, please send new ones.");
  const cookies = await context.cookies();
  await context.clearCookies();
  await box.getByRole("button", { name: "Reject this claim" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Reject", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Officer login" })).toBeVisible();
  await context.addCookies(cookies);                                         // logged in again
  await page.goto(`/officer/claims/${code}`);
  await expect(box.getByLabel("Explain it to the farmer")).toHaveValue("The photos show another field, please send new ones.");
});
