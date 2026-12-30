// Browser errors may contain request headers. Never dump exception details.
process.on("uncaughtException", () => { console.error("Browser check failed"); process.exit(1); });
process.on("unhandledRejection", () => { console.error("Browser request failed"); process.exit(1); });
// Opt-in only. Uses the running backend's API quota and deletes its own test chat.
import { chromium } from "playwright";
import assert from "node:assert/strict";
import { randomInt } from "node:crypto";
const browser = await chromium.launch({channel:"msedge",headless:true});
const page = await browser.newPage();
const url = "http://127.0.0.1:5173";
let id;
try {
  await page.addInitScript(() => {
    const fetchOriginal = window.fetch.bind(window);
    window.fetch = async (...args) => {
      const response = await fetchOriginal(...args);
      if (args[0] === "/api/chat") window.chatStream = response.clone().text();
      return response;
    };
  });
  await page.goto(url);
  const button = name => page.getByRole("button",{name,exact:true});
  const unbranded = async () => assert(!/gemini/i.test(await page.locator("body").innerText()));
  await button("Settings").click();
  await page.getByText(/Key configured/).waitFor();
  await unbranded();
  await button("About TrustCode AI").click();
  await unbranded();
  await button("New Chat").click();
  const capacity=randomInt(13,48);
  const prompts = [
    `I pack sensor readings into batches of ${capacity}. Explain to a beginner in two sentences how to count the batches needed, including a partially filled one. No code.`,
    "Now implement that in Python using the same batch size. Read one integer between 0 and 1000000 from stdin and print only the number of batches. Zero readings need zero batches."
  ];
  for (const [i,prompt] of prompts.entries()) {
    await page.getByLabel("Programming question").fill(prompt);
    const pending = page.waitForResponse(r=>r.url().endsWith("/api/chat"),{timeout:350000});
    await button("Send").click();
    const response = await pending;
    assert.equal(response.status(),200);
    await button("Send").waitFor({timeout:350000});
    const events = (await page.evaluate(()=>window.chatStream)).split("\n").filter(s=>s.startsWith("data: ")).map(s=>JSON.parse(s.slice(6)));
    for (const e of events) if (["stage","error"].includes(e.event)) console.log(e.event);
    assert.equal(events.at(-1).event,"done");
    if (id) assert.equal(events.at(-1).data,id);
    id=events.at(-1).data;
    await button("Send").waitFor();
    const history = await (await page.request.get(url+"/api/history")).json();
    const chat=history.find(c=>c.id===id);
    assert.equal(chat.messages.length,i+1);
    const m=chat.messages.at(-1);
    if (!i) {
      assert(events.some(e=>e.event==="text") && m.answer.length>5);
      assert.equal(m.rounds.length,0);
      assert(m.answer.includes(String(capacity)));
      await page.locator("article p").first().waitFor();
      console.log("Explanation streamed and rendered for capacity",capacity);
    } else {
      const last=m.rounds.at(-1);
      console.log(last.status,last.passed,last.total);
      assert(last.total>0 && last.total===last.passed);
      assert.equal(last.status,"Verified against executed tests");
      const panel=page.getByRole("region",{name:"Verification summary"});
      await panel.getByText("Code Verification Successful").waitFor();
      const values=await panel.locator("dd").allTextContents();
      assert.deepEqual(values.slice(0,3),[String(last.rows.length),last.rows.length+"/"+last.rows.length,"0"]);
      console.log("Rendered totals",values.join(" | "));
      await page.locator(".monaco-editor").first().waitFor();
      const cases=[0,capacity,capacity+1,capacity*7-1].map(n=>({input:String(n),expected:String(Math.ceil(n/capacity))}));
      const check=await page.request.post(url+"/api/execute",{timeout:150000,data:{language:"Python",code:last.code,cases}});
      const {rows}=await check.json();
      assert.equal(rows.length,cases.length);
      assert(rows.every((r,i)=>r.passed && r.actual.trim()===cases[i].expected));
      console.log("Additional Docker tests passed",rows.length);
    }
    await unbranded();
  }
} finally {
  if(id) await page.request.delete(url+"/api/history/"+id);
  await browser.close();
}
