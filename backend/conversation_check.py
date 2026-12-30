"""Opt-in live regression. Uses provider quota. Removes only sessions created by this run."""

import json
import re
import sys
import time
from pathlib import Path

import httpx

# Each group starts a new conversation. These inputs never enter the production routing code.
GROUPS = [
    [
        ("Give me Python list problems to practice", "practice", "list", 5),
        ("Give me five more questions", "practice", "list", 5),
        (
            "Give me a hint for question 3 from the first set, without the answer.",
            "hint",
            "",
            0,
        ),
        (
            "Solve question number 3 from the first set in Python",
            "generate",
            "Python",
            0,
        ),
    ],
    [
        ("Explain linked lists to a beginner with an example.", "explain", "node", 0),
        ("Make it simpler", "explain", "link|node|chain", 0),
        ("How does that differ from an array?", "explain", "array", 0),
        (
            "Give me three exercises about that comparison.",
            "practice",
            "array|linked",
            3,
        ),
    ],
    [
        ("How do SQL joins work? No queries please.", "explain", "join", 0),
        ("What changes if the key is NULL?", "explain", "null", 0),
        (
            "Write a SQL query listing duplicate emails in members(email).",
            "generate",
            "SQL",
            0,
        ),
    ],
    [
        (
            "Can you explain memoization with a tiny analogy?",
            "explain",
            "cache|remember|stor|sav",
            0,
        ),
        (
            "Now contrast it with tabulation for an advanced reader.",
            "explain",
            "tabulat|bottom.up",
            0,
        ),
        (
            "Ask me two interview questions on dynamic programming, no solutions.",
            "practice",
            "",
            2,
        ),
    ],
    [
        (
            "Why might my app freeze when I fetch data? Explain possibilities without code.",
            "explain",
            "block|thread|synchron",
            0,
        ),
        (
            "Explain the JavaScript event loop without jargon.",
            "explain",
            "queue|task|callback",
            0,
        ),
        ("What are microtasks?", "explain", "promise|microtask", 0),
    ],
    [
        (
            "Quiz me with four Rust ownership exercises.",
            "practice",
            "borrow|ownership|move",
            4,
        ),
        ("Why is borrowing useful?", "explain", "borrow|reference", 0),
        ("What is a lifetime in this language?", "explain", "reference|lifetime", 0),
    ],
    [
        ("Please debug my code", "clarify", "code|snippet|paste", 0),
        (
            "Fix this Python program to print the square of an integer from stdin: n=int(input()); print(n+n)",
            "debug",
            "Python",
            ("-3", "9"),
        ),
        (
            "Convert the corrected program into JavaScript for Node.js",
            "convert",
            "JavaScript",
            ("9", "81"),
        ),
    ],
    [
        (
            "Write a Tower of Hanoi program in Java. Read n from 1 to 30 and print just the minimum move count.",
            "generate",
            "Java",
            ("6", "63"),
        )
    ],
    [
        (
            "In C++ read a word of lowercase ASCII letters and print the number of different letters.",
            "generate",
            "C++",
            ("bananas", "4"),
        )
    ],
    [
        (
            "Write C code to read seconds from 0 to 86400 and print the whole minutes and leftover seconds separated by a space.",
            "generate",
            "C",
            ("125", "2 5"),
        )
    ],
    [("Write a TypeScript function isEven for a number.", "generate", "TypeScript", 0)],
    [
        (
            "Optimize this Python snippet for integer n from 0 to 1000000. Print the sum from 1 to n: n=int(input()); print(sum(range(n+1)))",
            "optimize",
            "Python",
            ("100", "5050"),
        )
    ],
    [("I am new to Git. Why would I use a branch?", "explain", "branch", 0)],
    [
        (
            "Give me three tricky graph traversal practice problems without answers.",
            "practice",
            "graph|edge|node|vert",
            3,
        )
    ],
    [
        (
            "Explain why a Bloom filter can report false positives but ordinarily not false negatives.",
            "explain",
            "hash|bit",
            0,
        )
    ],
    [
        (
            "What is the difference between TCP backpressure and application rate limiting?",
            "explain",
            "buffer|flow control|receiver",
            0,
        )
    ],
    [
        (
            "Give me three Python list exercises in order: summing, reversing, and then counting distinct repeated integers. Use one line of space-separated integers and a single integer output for the third exercise.",
            "practice",
            "repeat|duplicate",
            3,
        ),
        ("Solve question number 3", "generate", "Python", ("4 4 4 5 6 6", "2")),
    ],
    [("Write a Python program that reads an integer exam score. For invalid scores outside 0 to 100 print INVALID, otherwise print the score unchanged.", "generate","Python",("-4","INVALID"))],
]


def ask(c, session, case):
    prompt, intent, match, extra = case
    steps = []
    with c.stream(
        "POST", "chat", json={"prompt": prompt, "id": session.get("id")}
    ) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith("data: "):
                continue
            event = json.loads(line[6:])
            if event["event"] == "error":
                raise RuntimeError(event["data"])
            if event["event"] == "stage":
                steps.append(event["data"])
            if event["event"] == "done":
                assert session.get("id", event["data"]) == event["data"]
                session["id"] = event["data"]
    assert session.get("id"), "No completed answer"
    m = next(t for t in c.get("history").json() if t["id"] == session["id"])[
        "messages"
    ][-1]
    assert m["prompt"] == prompt and m["tokens"] > 0
    Path("conversation-evidence.log").open("a", encoding="utf8").write(
        json.dumps(
            {
                "question": prompt,
                "intent": m["intent"],
                "task": m.get("task"),
                "answer": m["answer"],
                "status": m["reason"],
                "executions": [[r["passed"], r["total"]] for r in m["rounds"]],
            }
        )
        + "\n"
    )
    assert m["intent"] == intent, "Intent: " + m["intent"]
    if intent in {"practice", "hint", "explain", "clarify"}:
        assert not m["rounds"] and not any("Docker" in s for s in steps)
        assert len(m["answer"]) > 15 and re.search(match, m["answer"], re.I), (
            "Relevance check"
        )
        if extra:
            nums = re.findall(r"(?m)^(?:\*\*)?(\d+)[.)]", m["answer"])
            assert len(nums) == extra, "Numbering " + str(nums)
            if prompt.startswith("Give me five more"):
                assert nums == list("6789") + ["10"], "Continuation " + str(nums)
            else:
                assert list(map(int, nums)) == list(range(1, extra + 1)), (
                    "Initial list numbering " + str(nums)
                )
        return "conversation"
    assert m["language"] == match and m["rounds"], "Target language " + m["language"]
    r = m["rounds"][-1]
    if not r["status"].startswith("Verified") and match not in {"SQL", "TypeScript"}:
        print(
            "Unverified", r["status"], r.get("error"), r["feedback"][:140], flush=True
        )
        for test in r.get("rows", []):
            if not test["passed"]:
                print(
                    "Test failure",
                    repr(
                        (test["input"], test["expected"], test["actual"], test["error"])
                    )[:200],
                    flush=True,
                )
    assert r["code"].strip()
    if match in {"SQL", "TypeScript"}:
        assert r["status"] == "Not independently verified" and not r["total"]
        return "unsupported correctly labelled"
    assert r["total"] and r["status"] == "Verified against executed tests", m["reason"]
    if extra:
        result = c.post(
            "execute",
            json={
                "language": match,
                "code": r["code"],
                "cases": [{"input": extra[0], "expected": extra[1]}],
            },
        ).json()
        assert result.get("rows") and result["rows"][0]["passed"], (
            "Independent test failed"
        )
    return f"{match} {r['passed']}/{r['total']}"


def main():
    selected = set(map(int, sys.argv[1:]))
    failures = []
    with httpx.Client(
        base_url="http://127.0.0.1:5173/api/", timeout=350, trust_env=False
    ) as c:
        health = c.get("health").json()
        assert health["gemini"] and health["docker"]
        for group, items in enumerate(GROUPS, 1):
            if selected and group not in selected:
                continue
            session = {}
            try:
                for number, item in enumerate(items, 1):
                    print("RUN", group, number, item[0][:50], flush=True)
                    try:
                        print("PASS", group, number, ask(c, session, item), flush=True)
                    except Exception as exc:
                        failures.append((group, number))
                        print(
                            "FAIL",
                            group,
                            number,
                            type(exc).__name__,
                            str(exc)[:130],
                            flush=True,
                        )
                        if "rate limit" in str(exc):
                            time.sleep(62)
            finally:
                if session.get("id"):
                    c.delete("history/" + session["id"]).raise_for_status()
    print("Failures", failures)
    sys.exit(bool(failures))


if __name__ == "__main__":
    main()
