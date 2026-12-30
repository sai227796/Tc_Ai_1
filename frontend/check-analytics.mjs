// Browser errors may contain request headers. Never dump exception details.
process.on("uncaughtException", () => { console.error("Browser check failed"); process.exit(1); });
process.on("unhandledRejection", () => { console.error("Browser request failed"); process.exit(1); });
// Read-only comparison with live history. No fixture routes or model calls.
import assert from "node:assert/strict";
import { chromium } from "playwright";

const browser = await chromium.launch({ channel: "msedge", headless: true });
try {
  const page = await browser.newPage({
    viewport: { width: 1440, height: 900 },
  });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const url = "http://127.0.0.1:5173";
  await page.goto(url);
  const snapshot = page.waitForResponse(
    (r) => r.url() === url + "/api/analytics",
  );
  await page.getByRole("button", { name: "Analytics Dashboard" }).click();
  const dates = new Set(
    (await (await snapshot).json())
      .filter((m) => m.rounds.length)
      .map((m) => m.date),
  );
  const data = (await (await page.request.get(url + "/api/history")).json())
    .flatMap((c) => c.messages)
    .filter((m) => dates.has(m.date));
  assert(data.length && data.length === dates.size);
  await page.locator("canvas").nth(2).waitFor();
  const filters = page.locator(".panel select");
  const cards = page.locator(".card strong");
  const sum = (a) => a.reduce((x, y) => x + y, 0);
  const percent = (x, y) => (y ? Math.round((100 * x) / y) + "%" : "—");
  async function check(rows) {
    const rate = (i) => {
      const cases = rows.flatMap((m) => m.rounds.at(i).rows || []);
      return percent(cases.filter((t) => t.passed).length, cases.length);
    };
    const verified = rows.filter(
      (m) => m.rounds.at(-1).status === "Verified against executed tests",
    ).length;
    const times = rows.flatMap((m) =>
      m.rounds.flatMap((r) => (r.rows || []).map((t) => t.ms)),
    );
    const expected = [
      rows.length,
      verified,
      percent(verified, rows.length),
      sum(rows.map((m) => m.tokens)),
      rate(0),
      rate(-1),
      times.length ? (sum(times) / times.length).toFixed(1) : "—",
      (sum(rows.map((m) => m.rounds.length - 1)) / rows.length).toFixed(1),
    ].map(String);
    await page.waitForTimeout(350);
    assert.deepEqual(await cards.allTextContents(), expected);
    console.log("Verified dashboard metrics", expected.join(" / "));
  }
  await check(data);
  for (const key of ["language", "difficulty"]) {
    const select = filters.nth(key === "language" ? 0 : 1);
    for (const value of new Set(data.map((m) => m[key]))) {
      await select.selectOption(value);
      await check(data.filter((m) => m[key] === value));
    }
    await select.selectOption("");
  }
  const date = data[0].date.slice(0, 10);
  for (const field of await page.locator("input[type=date]").all())
    await field.fill(date);
  await check(data.filter((m) => m.date.startsWith(date)));
  assert.equal(await page.locator("canvas").count(), 3);
  for (const canvas of await page.locator("canvas").all()) {
    assert(
      await canvas.evaluate((c) =>
        c
          .getContext("2d")
          .getImageData(0, 0, c.width, c.height)
          .data.some((x) => x),
      ),
    );
  }
  assert.deepEqual(errors, []);
  console.log("All filters and charts passed");
} finally {
  await browser.close();
}
