import { chromium } from "playwright";

const baseUrl = process.env.BASE_URL || "http://127.0.0.1:3000";
const viewports = [
  { name: "small Android", width: 360, height: 800 },
  { name: "standard Android", width: 393, height: 852 },
  { name: "large phone", width: 430, height: 932 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "desktop", width: 1440, height: 900 },
];

const browser = await chromium.launch({ headless: true });
const failures = [];
try {
  for (const viewport of viewports) {
    const page = await browser.newPage({ viewport: { width: viewport.width, height: viewport.height } });
    page.on("pageerror", error => failures.push(`${viewport.name}: ${error.message}`));
    const response = await page.goto(`${baseUrl}/auth`, { waitUntil: "domcontentloaded" });
    if (!response || response.status() !== 200) {
      failures.push(`${viewport.name}: /auth returned ${response?.status() ?? "no response"}`);
      await page.close();
      continue;
    }
    await page.locator("h1:visible, h2:visible").first().waitFor({ state: "visible", timeout: 10000 });
    for (const selector of ['input[type="email"]', 'input[type="password"]', 'button[type="submit"]', 'button[data-auth-provider="google"]', 'button[data-auth-provider="apple"]']) {
      if (!(await page.locator(selector).isVisible())) failures.push(`${viewport.name}: missing visible ${selector}`);
    }
    const layout = await page.evaluate(() => ({
      width: window.innerWidth,
      documentWidth: document.documentElement.scrollWidth,
      bodyWidth: document.body.scrollWidth,
    }));
    if (layout.documentWidth > layout.width + 1 || layout.bodyWidth > layout.width + 1) {
      failures.push(`${viewport.name}: horizontal overflow ${JSON.stringify(layout)}`);
    }
    await page.close();
  }
} finally {
  await browser.close();
}

if (failures.length) {
  console.error(failures.join("\n"));
  process.exit(1);
}
console.log(`Responsive auth smoke passed at ${viewports.length} viewport sizes.`);
