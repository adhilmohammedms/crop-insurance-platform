import { expect, fillClaim, heading, open, sendClaim, test } from "./helpers";

test("the installed app opens without internet, with the last known claims and the draft", async ({ browser, farmer }, info) => {
  const code = await sendClaim(farmer);
  const { page, context } = await open(browser, farmer.api, { ...info.project.use, serviceWorkers: "allow" });
  await page.goto("/");
  await page.evaluate(async () => { await navigator.serviceWorker.ready; });
  await page.reload();                                                     // from now on the service worker answers
  await expect(page.getByRole("link", { name: new RegExp(code) })).toBeVisible();
  await page.goto("/claims/new");
  await fillClaim(page);
  await context.setOffline(true);
  await page.goto("/");
  await expect(heading(page, /Hello/)).toBeVisible();
  await expect(page.getByText(/You are offline/)).toBeVisible();
  await expect(page.getByRole("link", { name: new RegExp(code) })).toBeVisible();
  await page.getByRole("link", { name: /Finish your claim/ }).click();
  await expect(heading(page, "Picture from above")).toBeVisible();
  await context.setOffline(false);
  // logging out removes what was stored about the farmer
  await page.goto("/account");
  await page.getByRole("button", { name: "Log out" }).click();
  await expect(page.getByText(/You have a claim that is not sent yet/)).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "Log out" }).click();
  await expect(page.getByRole("heading", { name: "Farmer login" })).toBeVisible();
  const kept = () => page.evaluate(async () => (await caches.has("data")) ? (await (await caches.open("data")).keys()).map((r) => new URL(r.url).pathname).filter((p) => p.startsWith("/api/farmer")) : []);
  expect(await kept()).toEqual([]);
  await page.waitForTimeout(1500);
  expect(await kept()).toEqual([]);
});

test("the app opens in the field right after the first login, and when the server does not answer", async ({ browser, farmer }, info) => {
  const { page, context } = await open(browser, null, { ...info.project.use, serviceWorkers: "allow" });
  await page.goto("/login");
  await page.getByLabel("Mobile number").fill(farmer.phone);
  await page.getByLabel("Password", { exact: true }).fill(farmer.password);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(heading(page, /Hello/)).toBeVisible();
  await expect.poll(() => page.evaluate(async () => (await (await caches.open("data")).keys()).length)).toBeGreaterThanOrEqual(4);
  await context.setOffline(true);
  await page.goto("/claims/new");
  await expect(page.getByRole("radio", { name: /River field/ })).toBeVisible();
  await context.setOffline(false);
  // the server is there but broken: the saved pages are shown, and it is said
  await context.route("**/api/farmer/**", (route) => route.fulfill({ status: 502, body: "Bad gateway" }));
  await page.goto("/");
  await expect(heading(page, /Hello/)).toBeVisible();
  await expect(page.getByText("The server does not answer right now.")).toBeVisible();
});

test("logging out without internet changes nothing", async ({ browser, farmer }, info) => {
  const { page, context } = await open(browser, farmer.api, { ...info.project.use });
  await page.goto("/account");
  await context.setOffline(true);
  await page.getByRole("button", { name: "Log out" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Log out" }).click();
  await expect(page.getByRole("dialog").getByText(/No internet connection/)).toBeVisible();
});

test("the manifest and icons are complete, so the app can be installed", async ({ request }) => {
  const manifest = await (await request.get("/manifest.webmanifest")).json();
  expect(manifest.display).toBe("standalone");
  for (const icon of manifest.icons) expect((await request.get(icon.src)).headers()["content-type"]).toContain("image/");
});
