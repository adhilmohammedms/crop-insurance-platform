import { aerial, claimState, compose, expect, open, recorded, sendClaim, sql, test } from "./helpers";

test.describe.configure({ mode: "serial" });
test.setTimeout(150_000);
test.afterAll(() => { compose("start", "chain", "model", "worker"); });

test("blockchain off: the claim and the payment wait, then go through exactly once", async ({ browser, farmer, officer }, info) => {
  const paid = await sendClaim(farmer);
  await recorded(farmer, paid);
  compose("stop", "chain");
  const { page: desk } = await open(browser, officer, { ...info.project.use });
  await desk.goto(`/officer/claims/${paid}`);
  const box = desk.getByRole("complementary", { name: "Decision" });
  await box.getByRole("radio", { name: "Approve" }).check();
  await box.getByLabel("Amount to pay").fill("20000");
  await box.getByRole("button", { name: "Check the payment" }).click();
  await desk.getByRole("dialog").getByRole("button", { name: /^Pay/ }).click();
  await expect(box.getByText("Approval is being recorded")).toBeVisible({ timeout: 30_000 });

  const { page } = await open(browser, farmer.api, { ...info.project.use });
  await page.goto(`/claims/${paid}`);
  await expect(page.getByText("Pending").first()).toBeVisible();                       // not shown as approved before it is confirmed
  const other = await (await import("./helpers")).newFarmer();
  const waiting = await sendClaim(other);
  const { page: second } = await open(browser, other.api, { ...info.project.use });
  await second.goto(`/claims/${waiting}`);
  await expect(second.getByText("Waiting to be recorded")).toBeVisible();
  await expect(second.getByText("Recorded on the blockchain")).toHaveCount(0);

  compose("kill", "worker");                                                           // and a hard restart in the middle
  compose("start", "chain", "worker");
  await expect(page.getByRole("heading", { name: "You received" })).toBeVisible({ timeout: 90_000 });
  await expect(second.getByText("Recorded on the blockchain")).toBeVisible({ timeout: 60_000 });
  expect(sql(`select count(*), sum(b.amount) from bank_transactions b join claims c on c.id = b.claim_id where c.code = '${paid}'`)).toBe("1|2000000");
  await page.getByRole("button", { name: "Verify" }).click();
  await expect(page.getByText("Nothing was changed.")).toBeVisible();
});

test("flood model off: the claim is still sent, and the check runs when the model is back", async ({ farmer }) => {
  compose("stop", "model");
  const code = await sendClaim(farmer, {}, 0.5);
  await recorded(farmer, code);
  expect((await claimState(farmer, code)).damage_percent).toBeNull();
  compose("start", "model");
  await expect.poll(async () => (await claimState(farmer, code)).damage_percent, { timeout: 90_000 }).toBe(50);
  void aerial;
});
