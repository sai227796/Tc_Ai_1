"""Opt-in fault-injection check. Runs in a separate test process and uses live API quota.

Only the initial broken candidate is supplied by the test. The production graph,
AI test designer, both reviews, corrected source and Docker results are live.
"""
import asyncio
import os
from unittest.mock import patch

from .agents import Gemini
from .models import Case, Question, Solution
from .workflow import workflow


async def check():
    original = Gemini.student

    async def seed(self, data):
        if data["previous"] is not None:
            return await original(self, data)
        return Solution(code="n = int(input())\nprint(n + n)", explanation="Controlled logic defect",
                        time="O(1)", space="O(1)", sample="")

    async def progress(kind, data):
        if kind == "stage":
            print(data, flush=True)

    prompt = Question(prompt="Write Python code to read one integer from -100 to 100 and print its square.",
                      language="Python",cases=[Case(input="7",expected="49"),Case(input="-5",expected="25")])
    with patch.object(Gemini, "student", seed), patch.dict(os.environ, {"SEMANTICS":"0"}):
        report = await workflow(prompt, [], progress)
    initial, final = report["rounds"][0],report["rounds"][-1]
    print("Rounds",[(r["passed"],r["total"],r["status"]) for r in report["rounds"]])
    assert initial["rows"][0]["actual"].strip()=="14" and not initial["rows"][0]["passed"]
    assert initial["feedback"] and final["code"]!=initial["code"]
    assert final["status"]=="Verified against executed tests"
    assert final["rows"][0]["actual"].strip()=="49" and final["rows"][1]["actual"].strip()=="25"


if __name__=="__main__":
    asyncio.run(check())
