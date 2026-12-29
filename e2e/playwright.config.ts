import { defineConfig, devices } from "@playwright/test";
import { base } from "./stack.mjs";

/* Start the test installation first: node stack.mjs up */
const phone = { ...devices["Pixel 7"], viewport: { width: 390, height: 780 } };
const desktop = { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } };
export default defineConfig({
  testDir: "tests",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: true,
  workers: process.env.CI ? 3 : 5,
  retries: 0,
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : [["list"]],
  use: { baseURL: base, serviceWorkers: "block", trace: "retain-on-failure", screenshot: "only-on-failure", locale: "en-IN", timezoneId: "Asia/Kolkata", permissions: [] },
  projects: [
    { name: "phone", use: phone, testIgnore: /outage|layout/ },
    { name: "desktop", use: desktop, testIgnore: /outage|layout|offline/ },
    { name: "iphone", use: { ...devices["iPhone 15"], browserName: "webkit" }, testMatch: /journey|trouble/ },
    { name: "layout", use: desktop, testMatch: /layout/ },
    // these switch the blockchain and the flood model off, so they run alone at the end
    { name: "outage", use: phone, testMatch: /outage/, dependencies: ["phone", "desktop", "iphone", "layout"], fullyParallel: false },
  ],
});
