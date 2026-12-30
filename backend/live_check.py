"""Optional real end-to-end checks. This script consumes Gemini quota.
It never runs generated programs outside the configured runner."""

import asyncio

from .models import Case, Question, os
from .workflow import workflow

TASKS = [
    ("Python", "Read n, print n factorial", "5", "120"),
    (
        "Java",
        "Binary search. Read sorted space-separated numbers on one line and target on next line. Print zero-based index or -1.",
        "1 3 5 8\n5",
        "2",
    ),
    (
        "C",
        "Create a linked list from one line of numbers and print it in reverse separated by single spaces.",
        "1 2 3",
        "3 2 1",
    ),
    (
        "C++",
        "Compute and print only the minimum move count for Tower of Hanoi from disk count n.",
        "4",
        "15",
    ),
    (
        "JavaScript",
        "Print Fibonacci number F(n) for input n with F(0)=0 and F(1)=1.",
        "8",
        "21",
    ),
    (
        "Python",
        "Merge sort a single line of integers, print sorted space-separated integers.",
        "5 3 1 2",
        "1 2 3 5",
    ),
    ("Python", "Print only the count of N-Queens solutions given N.", "4", "2"),
    (
        "Python",
        "Dijkstra on an undirected graph. Read n m then m lines u v weight, vertices 0..n-1. Print distance from 0 to n-1.",
        "3 3\n0 1 2\n1 2 4\n0 2 9",
        "6",
    ),
]


async def main():
    if not os.environ.get("GEMINI_API_KEY"):
        raise SystemExit("Set GEMINI_API_KEY first.")

    async def progress(event, value):
        if event == "stage":
            print(value)

    for language, prompt, value, expected in TASKS:
        question = Question(
            prompt=prompt,
            language=language,
            cases=[Case(input=value, expected=expected)],
        )
        result = await workflow(question, [], progress)
        assert result["language"] == language, "Unexpected target language"
        last = result["rounds"][-1]
        print(language, prompt, last["status"])
        assert last.get("rows"), last.get("error", "No execution evidence")
        assert last["rows"][0]["passed"], "Custom test failed"
        assert last["status"] == "Verified against executed tests"


if __name__ == "__main__":
    asyncio.run(main())
