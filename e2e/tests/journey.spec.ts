import { aerial, claimState, expect, fillClaim, heading, main, newPhone, next, open, photo, recorded, scanned, sendClaim, sql, test } from "./helpers";

test("a new farmer registers, reports a flood, is paid, and nothing can be changed unnoticed", async ({ page, browser, officer }, info) => {
  test.setTimeout(100_000);
  const phone = newPhone();
  await page.goto("/");
  await page.getByRole("link", { name: "Farmer" }).click();
  await page.getByRole("link", { name: "Create an account" }).click();
  await next(page);                                                                       // empty form: every field explains itself
  await expect(page.getByText("Please enter a 10-digit mobile number.")).toBeVisible();
  await page.getByLabel("Your name").fill("Asha Testgowda");
  await page.getByLabel("Mobile number").fill(phone);
  await page.getByLabel("Password", { exact: true }).fill("green-field-" + phone);
  await page.getByLabel("Village").fill("Testpur");
  await page.getByLabel("District").fill("Testnad");
  await page.getByLabel("State").selectOption("Kerala");
  await next(page);
  await page.getByLabel("Name of the field").fill("River field");
  await page.getByLabel("Survey number").fill("12/3");
  await page.getByLabel("Crop").selectOption("maize");
  await page.getByLabel("Size").fill("5");
  await next(page);
  await expect(page.getByRole("radio", { name: /Season Cover/ })).toBeEnabled();
  await page.getByRole("radio", { name: /Flood Shield/ }).check();
  await next(page);
  await expect(page.getByLabel("Name on the account")).toHaveValue("Asha Testgowda");
  await page.getByLabel("Account number").fill("000012345678");
  await page.getByLabel("IFSC code").fill("demo0123456");
  await next(page);
  await expect(main(page).getByText("₹1,21,200").first()).toBeVisible();                  // 5 acres = 2.02 ha × ₹60,000
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(heading(page, "Hello, Asha")).toBeVisible();
  await expect(main(page).getByText("₹1,21,200").first()).toBeVisible();

  // the claim, with an aerial image
  await main(page).getByRole("link", { name: "Report damage" }).click();
  await fillClaim(page, "Flood", [photo(), photo()]);
  await page.getByRole("radio", { name: /Normal colours/ }).check();
  await page.getByLabel("Choose the image").setInputFiles(aerial(0.4));
  await expect(main(page).getByText("40–45%", { exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(main(page).getByText("Experimental", { exact: true })).toBeVisible();
  const slider = page.getByRole("slider", { name: /Slide between/ });
  await slider.fill("20");
  await expect(slider).toHaveAttribute("aria-valuetext", "20% photo");
  await next(page);
  await expect(heading(page, "Check and send")).toBeVisible();
  await page.getByRole("button", { name: "Send claim" }).dblclick();                      // a nervous double tap sends one claim
  await expect(page.getByText("Your claim was sent.")).toBeVisible();
  const code = await page.getByRole("heading", { level: 1 }).innerText();
  expect(code).toMatch(/^CLM-\d{4}-\d{6}$/);
  expect(sql(`select count(*) from claims c join farmers f on f.user_id = c.farmer_id where f.phone = '${phone}'`)).toBe("1");
  await expect(page.getByText("Recorded on the blockchain")).toBeVisible({ timeout: 30_000 });

  // the officer looks at it and pays
  const { page: desk, context } = await open(browser, officer, { ...info.project.use });
  await desk.goto("/officer/claims?q=" + code);
  await main(desk).getByRole("link", { name: code }).click();
  await expect(desk.getByText("Limit reached")).toBeVisible();
  const box = desk.getByRole("complementary", { name: "Decision" });
  await box.getByRole("radio", { name: "Approve" }).check();
  await box.getByLabel("Amount to pay").fill("500000");
  await box.getByRole("button", { name: "Check the payment" }).click();
  await expect(box.getByText(/above the remaining coverage of ₹1,21,200/)).toBeVisible();
  await box.getByLabel("Amount to pay").fill("50000");
  await expect(box.getByLabel("Amount to pay")).toHaveValue("50,000");
  await box.getByRole("button", { name: "Check the payment" }).click();
  const sure = desk.getByRole("dialog", { name: "Pay this amount?" });
  await expect(sure.getByText("₹71,200")).toBeVisible();                                  // what is left afterwards
  await sure.getByRole("button", { name: "Pay ₹50,000" }).dblclick();
  await expect(box.getByRole("heading", { name: "Approved and paid" })).toBeVisible({ timeout: 30_000 });
  await context.close();

  // the farmer sees the money without reloading
  await expect(page.getByRole("heading", { name: "You received" })).toBeVisible({ timeout: 40_000 });
  await expect(page.getByText("₹50,000").first()).toBeVisible();
  await expect(page.getByText(/^TXN\d+$/)).toBeVisible();
  expect(sql(`select count(*), sum(amount) from bank_transactions b join claims c on c.id = b.claim_id where c.code = '${code}'`)).toBe("1|5000000");

  // Verify: clean first, then somebody edits the database
  await page.getByRole("button", { name: "Verify" }).click();
  await expect(page.getByText("Nothing was changed.")).toBeVisible();
  sql(`update decisions set amount = 9000000 where claim_id = (select id from claims where code = '${code}')`);
  await page.getByRole("button", { name: "Verify again" }).click();
  await expect(page.getByText("This record was changed!")).toBeVisible();
  await expect(page.getByText("Database now: ₹90,000")).toBeVisible();
  sql(`update decisions set amount = 5000000 where claim_id = (select id from claims where code = '${code}')`);
  await page.getByRole("button", { name: "Verify again" }).click();
  await expect(page.getByText("Nothing was changed.")).toBeVisible();
});

test("a rejected claim shows the reason and can be corrected and sent again", async ({ browser, farmer, officer }, info) => {
  const code = await sendClaim(farmer, { crop: "wheat" });
  await recorded(farmer, code);
  const { page: desk, context: office } = await open(browser, officer, { ...info.project.use });
  await desk.goto(`/officer/claims/${code}`);
  await expect(desk.getByText("Different crop")).toBeVisible();
  const box = desk.getByRole("complementary", { name: "Decision" });
  await box.getByRole("radio", { name: "Reject" }).check();
  await box.getByRole("button", { name: "Reject this claim" }).click();
  await expect(box.getByText("Please choose a reason.")).toBeVisible();
  await box.getByLabel("Reason").selectOption("form_error");
  await box.getByLabel("Explain it to the farmer").fill("The photo shows maize, not wheat. Please correct the crop.");
  await box.getByRole("button", { name: "Reject this claim" }).click();
  await desk.getByRole("dialog").getByRole("button", { name: "Reject" }).click();
  await expect(box.getByRole("heading", { name: "Rejected" })).toBeVisible({ timeout: 30_000 });
  await office.close();

  const { page } = await open(browser, farmer.api, { ...info.project.use });
  await page.goto("/alerts");
  await page.getByRole("link", { name: /Your claim was not approved/ }).click();
  await expect(page.getByText("The photo shows maize, not wheat.")).toBeVisible();
  await expect(main(page).getByRole("button", { name: /^Open Photo 1/ })).toBeVisible();
  await page.getByRole("link", { name: "Correct and send again" }).click();
  await page.getByLabel("Damaged crop").selectOption("maize");
  await next(page); await next(page);
  await expect(page.getByText("Already uploaded")).toBeVisible();
  await next(page); await next(page);
  await page.getByRole("button", { name: "Send claim" }).click();
  await expect(page.getByText("Your claim was sent.")).toBeVisible();
  await page.getByRole("link", { name: code }).click();
  await expect(page.getByText(/sent it again as/)).toBeVisible();
  await expect(page.getByRole("link", { name: "Correct and send again" })).toHaveCount(0);
});

test("the officer adds an aerial image later and the farmer sees the map", async ({ browser, farmer, officer }, info) => {
  const code = await sendClaim(farmer);
  await recorded(farmer, code);
  const { page: desk } = await open(browser, officer, { ...info.project.use });
  await desk.goto(`/officer/claims/${code}`);
  await desk.getByRole("button", { name: "Add an aerial image" }).click();
  const dialog = desk.getByRole("dialog", { name: "Add an aerial image" });
  await dialog.getByRole("radio", { name: /Normal colours/ }).check();
  await dialog.getByLabel("Image file").setInputFiles(aerial(0.25));
  await dialog.getByRole("button", { name: "Add image" }).click();
  await expect(main(desk).getByText("25–30%", { exact: true })).toBeVisible({ timeout: 30_000 });
  await desk.getByRole("button", { name: "Mark the field and check again" }).click();
  const mark = desk.getByRole("dialog", { name: "Mark the field" });
  const area = mark.locator(".marker");
  await area.scrollIntoViewIfNeeded();
  const r = (await area.boundingBox())!;
  for (const [x, y] of [[0.02, 0.02], [0.5, 0.02], [0.5, 0.98], [0.02, 0.98]]) await area.click({ position: { x: x * r.width, y: y * r.height } });
  await mark.getByLabel(/Size of one pixel/).fill("ten");
  await mark.getByRole("button", { name: "Check this area" }).click();
  await expect(mark.getByText("Please type a number between 0.1 and 1000, for example 10.")).toBeVisible();   // never ignored silently
  await mark.getByLabel(/Size of one pixel/).fill("10 cm");
  await mark.getByRole("button", { name: "Check this area" }).click();
  await expect(main(desk).getByText("45–50%", { exact: true }).first()).toBeVisible({ timeout: 30_000 });   // half of the marked part is under water

  const { page } = await open(browser, farmer.api, { ...info.project.use });
  await page.goto(`/claims/${code}`);
  await expect(page.getByRole("slider", { name: /Slide between/ })).toBeVisible();
  await expect(main(page).getByText("45–50%", { exact: true }).first()).toBeVisible();
});

test("other damage never gets a number, and a cause that is not covered is explained", async ({ browser, farmer }, info) => {
  const { page } = await open(browser, farmer.api, { ...info.project.use });
  await page.goto("/claims/new");
  await fillClaim(page, "Drought");
  await expect(page.getByText("Needs manual assessment.")).toBeVisible();
  await page.getByRole("button", { name: "Back" }).click();
  await page.getByRole("button", { name: "Back" }).click();
  await expect(page.getByText("Flood Shield does not list this cause.")).toBeVisible();
  await next(page); await next(page); await next(page);
  await page.getByRole("button", { name: "Send claim" }).click();
  await expect(page.getByText("Manual assessment", { exact: true })).toBeVisible();
  await expect(main(page).getByText("%")).toHaveCount(0);
});

test("the home page leads to both portals, and a farmer who is logged in goes straight to the app", async ({ page, browser, farmer }, info) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Who are you?" })).toBeVisible();
  await page.getByRole("link", { name: "Insurance officer" }).click();
  await expect(page.getByRole("heading", { name: "Officer login" })).toBeVisible();
  await page.getByRole("link", { name: "Farmer login" }).click();
  await expect(page.getByRole("heading", { name: "Farmer login" })).toBeVisible();
  await page.goto("/");
  await page.getByRole("link", { name: "Farmer" }).click();
  await page.getByLabel("Mobile number").fill(farmer.phone);
  await page.getByLabel("Password", { exact: true }).fill(farmer.password);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(heading(page, /Hello/)).toBeVisible();
  const { page: later } = await open(browser, farmer.api, { ...info.project.use });
  await later.goto("/");
  await expect(heading(later, /Hello/)).toBeVisible();
  await later.goto("/welcome");                                                            // the home page can still be opened
  await later.getByRole("link", { name: "Farmer" }).click();
  await expect(heading(later, /Hello/)).toBeVisible();
});

test("a link to a claim asks for the login and then opens that claim", async ({ page, farmer }) => {
  const code = await sendClaim(farmer);
  await page.goto(`/claims/${code}`);
  await expect(page.getByRole("heading", { name: "Farmer login" })).toBeVisible();
  await page.getByLabel("Mobile number").fill(farmer.phone);
  await page.getByLabel("Password", { exact: true }).fill(farmer.password);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page).toHaveURL(new RegExp(`/claims/${code}$`));
});

test("the officer sees policies, their farmers and a farmer's details", async ({ browser, farmer, officer }, info) => {
  const code = await sendClaim(farmer, {}, 0.3);
  await scanned(farmer, code);
  const { page } = await open(browser, officer, { ...info.project.use });
  await page.goto("/officer/");
  await page.getByRole("link", { name: /Flood Shield/ }).click();
  await page.getByRole("link", { name: farmer.name }).click();
  await expect(heading(page, farmer.name)).toBeVisible();
  await expect(page.getByText("00001234" + farmer.phone.slice(-4))).toBeVisible();
  await main(page).getByRole("link", { name: new RegExp(code) }).click();
  await expect(heading(page, code)).toBeVisible();
  expect((await claimState(farmer, code)).damage_percent).toBe(30);
});
