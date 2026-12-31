// Run after a VITE_CLOUD=1 build. Only local files and transport fixtures are used.
import assert from "node:assert/strict";
import { chromium } from "playwright";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("./dist/", import.meta.url));
const browser = await chromium.launch({ channel: "msedge" });
async function scenario(label) {
  const page = await browser.newPage();
  let submits = 0, polls = 0, reads = 0, loads = 0, cancelled = 0, finished = false;
  const prompt = "Transport test " + label;
  const answer = "Delivered " + label;
  page.setDefaultTimeout(90000);
  await page.route("**/*", async route => {
    const url = new URL(route.request().url());
    if (url.origin !== "https://test.invalid") return route.abort();
    const name = url.pathname;
    if (!name.startsWith("/api/")) {
      if (name === "/") loads++;
      const file = path.resolve(root, "." + (name === "/" ? "/index.html" : name));
      if (!file.startsWith(root)) return route.abort();
      return route.fulfill({ path: file });
    }
    if (name === "/api/chat") {
      submits++;
      return route.fulfill({ status: 202, json: { job: "test" } });
    }
    if (name === "/api/jobs/test") {
      if (route.request().method() === "DELETE") {
        cancelled++;
        return route.fulfill({ json: {} });
      }
      polls++;
      if (label === "cancel" || (label === "outage" && polls <= 6)) return route.abort();
      if (label === "denied") return route.fulfill({status:401});
      if (label === "limited" && polls === 1) return route.fulfill({ status:429, headers:{"Retry-After":"1"} });
      if (label === "truncated" && polls === 1) return route.fulfill({body:"{"});
      if (label === "busy" && polls === 1) return route.fulfill({status:503});
      finished = true;
      return route.fulfill({json:{state:"done",result:"saved"}});
    }
    if (name === "/api/history") {
      if (!finished) return route.fulfill({json:[]});
      reads++;
      if (label === "history" && reads === 1) return route.abort();
      if (label === "stale" && reads === 1) return route.fulfill({json:[]});
      return route.fulfill({json:[{id:"saved",title:prompt,messages:[{date:"test",prompt,answer}]}]});
    }
    return route.fulfill({json:{}});
  });
  await page.goto("https://test.invalid/");
  await page.getByLabel("Programming question").fill(prompt);
  await page.getByRole("button",{name:"Send",exact:true}).click();
  if (label === "cancel") {
    await page.getByText(/Reconnecting/).waitFor();
    await page.getByRole("button",{name:"Stop",exact:true}).click();
    await page.getByText("Generation stopped.").waitFor();
    assert.equal(cancelled,1);
  } else if (label === "denied") {
    await page.getByText(/session expired/).waitFor();
    assert.equal(polls,1);
  } else {
    await page.locator(".thread article").getByText(answer,{exact:true}).waitFor();
    assert.equal(reads,["history","stale"].includes(label)?2:1);
  }
  assert.equal(submits,1);
  assert.equal(loads,1);
  assert.equal(await page.evaluate(()=>sessionStorage.aiJob),undefined);
  console.log("Passed",label,polls,reads);
  await page.close();
}
try {
  const results = await Promise.allSettled(["normal","limited","truncated","busy","history","stale","outage","cancel","denied"].map(scenario));
  for (const r of results) if(r.status==="rejected"){
    console.error("Browser transport assertion failed",r.reason.name);
    process.exitCode=1;
  }
} finally {
  await browser.close();
}
