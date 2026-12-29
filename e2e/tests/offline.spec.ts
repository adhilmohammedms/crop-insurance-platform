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

test("the manifest and icons are complete, so the app can be installed", async ({ request }) => {
  const manifest = await (await request.get("/manifest.webmanifest")).json();
  expect(manifest.display).toBe("standalone");
  for (const icon of manifest.icons) expect((await request.get(icon.src)).headers()["content-type"]).toContain("image/");
});
