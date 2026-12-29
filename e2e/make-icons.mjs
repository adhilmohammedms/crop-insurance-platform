// Draws the PNG icons from icon.svg:  node make-icons.mjs
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";
const dir = new URL("../frontend/public/icons/", import.meta.url);
const svg = readFileSync(new URL("icon.svg", dir), "utf8");
const badge = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48"><path d="M24 44V18m0 9c-9 0-13-6-13-14 8 0 13 5 13 14Zm0-5c8 0 11-6 11-13-7 0-11 5-11 13Z" fill="#fff" stroke="#fff" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/></svg>`;
const browser = await chromium.launch();
const draw = async (name, size, art, share, background) => {
  const page = await browser.newPage({ viewport: { width: size, height: size } });
  await page.setContent(`<body style="margin:0;height:100vh;display:grid;place-items:center;background:${background}"><div style="width:${share}%">${art}</div>`);
  await page.screenshot({ path: fileURLToPath(new URL(name, dir)), omitBackground: background === "transparent" });
  await page.close();
};
await Promise.all([
  draw("icon-192.png", 192, svg, 100, "transparent"), draw("icon-512.png", 512, svg, 100, "transparent"), draw("maskable-512.png", 512, svg, 68, "#0a2e22"),
  draw("apple-touch-icon.png", 180, svg, 78, "#0a2e22"), draw("badge.png", 96, badge, 100, "transparent"),
]);
await browser.close();
