// Photographs the claim form, registration, dialogs, error and offline states (needs the test installation, stack.mjs up):
//   node look-flow.mjs [width] [officer]     pictures go to shots/flow-<name>-<width>.png
import { randomInt } from "node:crypto";
import { chromium } from "@playwright/test";
import { measure } from "./layout.mjs";
import { demoLogins } from "./logins.mjs";
import { aerial, photo } from "./pictures.mjs";
import { base, project } from "./stack.mjs";

const browser = await chromium.launch();
const logins = demoLogins(project);
const widths = process.argv[2] ? [Number(process.argv[2])] : [360, 1440];

async function person(width) {
  const context = await browser.newContext({ baseURL: base, viewport: { width, height: width < 700 ? 780 : 900 }, deviceScaleFactor: 1, serviceWorkers: "block", locale: "en-IN", timezoneId: "Asia/Kolkata" });
  const page = await context.newPage();
  const shot = async (name) => {
    await page.waitForTimeout(250);
    for (const fault of await page.evaluate(measure)) console.log(`${name} ${width}: ${fault}`);
    await page.screenshot({ path: `shots/flow-${name}-${width}.png`, fullPage: !(await page.locator("dialog[open]").count()) });
  };
  return { context, page, shot, next: () => page.getByRole("button", { name: /^(Next|Skip)$/ }).click() };
}

async function registration(width) {
  const { page, shot, next, context } = await person(width);
  await page.goto("/register");
  await next(); await shot("reg1-errors");
  await page.getByLabel("Your name").fill("Asha Testgowda"); await page.getByLabel("Mobile number").fill("555" + randomInt(1e6, 9e6)); await page.getByLabel("Password", { exact: true }).fill("green-field-water");
  await page.getByLabel("Village").fill("Testpur"); await page.getByLabel("District").fill("Testnad"); await page.getByLabel("State").selectOption("Kerala");
  await next(); await shot("reg2");
  await page.getByLabel("Name of the field").fill("River field"); await page.getByLabel("Survey number").fill("12/3"); await page.getByLabel("Crop").selectOption("maize"); await page.getByLabel("Size").fill("5");
  await next(); await page.getByRole("radio", { name: /Flood Shield/ }).check(); await shot("reg3");
  await next(); await page.getByLabel("Account number").fill("000012345678"); await page.getByLabel("IFSC code").fill("DEMO0123456"); await shot("reg4");
  await next(); await shot("reg5");
  await page.getByRole("button", { name: "Create account" }).click(); await page.getByRole("heading", { name: /Hello/ }).waitFor(); await shot("home-new");
  // the claim form
  await page.goto("/claims"); await page.locator("main h1").waitFor(); await shot("claims-empty");
  await page.goto("/claims/new"); await page.getByRole("radio", { name: /River field/ }).check(); await shot("claim1"); await next();
  await page.getByRole("radio", { name: "Drought" }).check(); await page.getByRole("button", { name: "Yesterday" }).click(); await next(); await shot("claim2-errors");
  await page.getByRole("radio", { name: "Flood" }).check(); await page.getByRole("button", { name: "Today" }).click(); await next();
  await page.getByLabel("Tell us what happened").fill("The river came over the bank and half of the field is under water."); await page.getByLabel("Choose photos").setInputFiles([photo(), photo(), { name: "notes.jpg", mimeType: "image/jpeg", buffer: Buffer.from("text") }]);
  await page.getByText(/cannot be opened/).waitFor(); await shot("claim3"); await page.getByRole("button", { name: "Remove Photo 3" }).click(); await next();
  await page.getByRole("radio", { name: /Normal colours/ }).check(); await shot("claim4"); await page.getByLabel("Choose the image").setInputFiles(aerial(0.4)); await page.getByRole("slider").waitFor({ timeout: 30000 }); await shot("claim4-map");
  await page.getByRole("button", { name: /Mark/ }).click(); await shot("claim4-mark"); await page.keyboard.press("Escape");
  await next(); await shot("claim5");
  await page.getByRole("button", { name: "Delete this draft" }).click(); await shot("claim5-delete"); await page.keyboard.press("Escape");
  await context.setOffline(true); await page.getByRole("button", { name: "Send claim" }).click(); await page.getByText("Waiting for the internet.").first().waitFor(); await shot("claim5-offline");
  await context.setOffline(false); await page.getByText("Your claim was sent.").waitFor({ timeout: 40000 }); await shot("claim-sent");
  await page.getByText("Recorded on the blockchain").first().waitFor({ timeout: 40000 }); await page.getByRole("button", { name: /Blockchain record/ }).first().click(); await shot("chain-dialog");
  await page.route("**/api/farmer/home", (r) => r.fulfill({ status: 502, contentType: "application/json", body: '{"error":{"code":"server_busy","message":"The server is starting or busy. Please try again in a moment."}}' }));
  await page.goto("/"); await page.getByRole("button", { name: "Try again" }).waitFor({ timeout: 20000 }); await shot("home-error");
}
async function officer(width) {
  const { page, shot } = await person(width);
  await page.goto("/officer/login"); await page.getByLabel("Officer ID").fill("OFF-001"); await page.getByLabel("Password", { exact: true }).fill(logins.officer); await page.getByRole("button", { name: "Log in" }).click(); await page.getByRole("heading", { name: "Policies" }).waitFor();
  await page.goto("/officer/claims"); await page.locator("a", { hasText: /^CLM-/ }).last().click();
  const box = page.getByRole("complementary", { name: "Decision" });
  await box.getByRole("radio", { name: "Reject" }).check(); await box.getByRole("button", { name: "Reject this claim" }).click(); await shot("office-reject");
  await box.getByRole("radio", { name: "Approve" }).check(); await box.getByLabel("Amount to pay").fill("50000"); await shot("office-approve");
  await box.getByRole("button", { name: "Check the payment" }).click(); await page.getByRole("dialog").waitFor(); await shot("office-confirm"); await page.keyboard.press("Escape");
  await page.getByRole("button", { name: /Add an(other)? aerial image/ }).click(); await shot("office-aerial"); await page.keyboard.press("Escape");
  await page.goto("/officer/claims?q=nobody"); await page.getByText("Nothing found").waitFor(); await shot("office-empty");
}
for (const result of await Promise.allSettled(widths.flatMap((w) => (process.argv[3] === "officer" ? [officer(w)] : [registration(w), officer(w)])))) if (result.status === "rejected") console.log(String(result.reason).slice(0, 700));
await browser.close();
