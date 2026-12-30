// Browser errors may contain request headers. Never dump exception details.
process.on("uncaughtException", () => { console.error("Browser check failed"); process.exit(1); });
process.on("unhandledRejection", () => { console.error("Browser request failed"); process.exit(1); });
import { chromium } from "playwright";
import assert from "node:assert/strict";
const browser = await chromium.launch({ channel: "msedge", headless: true });
try {
  const page = await browser.newPage();
  page.setDefaultTimeout(60000);
  const errors = [];
  page.on("response", (r) => {
    if (r.status() >= 400) console.log(r.status());
  });
  page.on("pageerror", (e) => {
    errors.push(e.message);
    console.log("Browser exception");
  });
  page.on("console", (m) => {
    if (m.type() === "error") console.log("Browser console error");
  });
  const button = (name) => page.getByRole("button", { name, exact: true });
  await page.goto("http://127.0.0.1:5173");
  await button("Generate Python code").click();
  assert.match(await page.locator("textarea").inputValue(), /Fibonacci/);
  await page.locator("textarea").fill("");
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({ width, height: width === 1440 ? 900 : 844 });
    if (width === 768 && (await page.locator(".veil").count()))
      await page.locator(".veil").click({ position: { x: 500, y: 200 } });
    await page.waitForTimeout(750);
    await page.screenshot({ path: "screen" + width + ".png" });
    assert(await page.evaluate(() => document.body.scrollWidth <= innerWidth));
    console.log("layout passed", width);
  }
  await button("Linked list in Java").click();
  const health = await (
    await page.request.get("http://127.0.0.1:5173/api/health")
  ).json();
  if (!health.gemini) {
    await button("Send").click();
    await page.getByText(/Add the API key/).waitFor();
    console.log("missing credentials passed");
  }
  await button("Toggle sidebar").click();
  await button("Analytics Dashboard").click();
  await page
    .getByText(/No coding attempts|Coding attempts/)
    .first()
    .waitFor();
  console.log("analytics passed");
  await button("Toggle sidebar").click();
  await button("Code Playground").click();
  await page.locator(".monaco-editor").first().waitFor();
  await page.locator(".monaco-editor").first().click();
  await page.keyboard.insertText("print(42)");
  const execution = page.waitForResponse((r) => r.url().endsWith("/api/execute"));
  await button("Run Code").click();
  const response = await execution;
  assert.equal(response.request().postDataJSON().code, "print(42)");
  if (health.docker) {
    const result = await response.json();
    assert.equal(result.rows?.[0].actual.trim(), "42", JSON.stringify(result));
    await page.getByText(/Actual: 42/).first().waitFor();
  } else {
    await page.getByText(/Docker sandbox unavailable/).first().waitFor();
  }
  console.log("playground passed");
  // Intercept only this page. Never save sample attempts to the live database.
  const rounds = [0, 1].map((i) => ({
    code: "print(" + i + ")",
    passed: i,
    total: 1,
    score: i * 100,
    syntax:true,
    status: i ? "Verified against executed tests" : "Verification failed",
    review: "Check output",
    explanation: "Output test",
    feedback: "Compare the two revisions",
    rows: [
      {
        input: "",
        expected: "1",
        actual: String(i),
        passed: Boolean(i),
        ms: 1,
        kind: "normal",
        source: "User",
      },
    ],
    times: [1],
  }));
  const message = {
    prompt: "Fixture question",
    date: new Date().toISOString(),
    language: "Python",
    difficulty: "Easy",
    intent: "generate",
    tokens: 20,
    rounds,
  };
  await page.route("**/api/history", (r) =>
    r.fulfill({
      json: [{ title: "Fixture chat", id: "abc", messages: [message] }],
    }),
  );
  await page.route("**/api/analytics", (r) => r.fulfill({ json: [message] }));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.reload();
  await button("Fixture chat").click();
  const report=page.getByRole("region",{name:"Verification summary"});
  await report.getByText("Code Verification Successful").waitFor();
  assert.deepEqual(await report.locator("dd").allTextContents(),["1","1/1","0","Successful","Successful","1.0 ms"]);
  assert.match(await report.innerText(),/Automatic corrections: 1/);
  await page.getByText(/Compare initial and final code/).click();
  await page.locator(".monaco-diff-editor").first().waitFor();
  await button("Analytics Dashboard").click();
  await page.locator("canvas").nth(2).waitFor();
  console.log("comparison and analytics fixture passed");
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
