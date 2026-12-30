"""Opt-in live checks. Uses API quota and saves real conversations for the dashboard."""

import json
import sys
import time

import httpx

from .live_check import TASKS

EXTRA = [
    ("Factorial", "0 <= n <= 20.", "0", "1"),
    (
        "Binary search",
        "Use distinct sorted integers, at most 50 elements.",
        "-3 0 4 7\n3",
        "-1",
    ),
    ("Linked list", "Use 1 to 30 integers.", "-2 4 4 0", "0 4 4 -2"),
    ("Tower of Hanoi", "1 <= n <= 50.", "32", "4294967295"),
    ("Fibonacci", "0 <= n <= 50.", "0", "0"),
    (
        "Merge sort",
        "Use 1 to 30 signed integers, including possible duplicates.",
        "3 -1 0 -1",
        "-1 -1 0 3",
    ),
    ("N-Queens", "Use 1 <= N <= 10.", "8", "92"),
    (
        "Dijkstra",
        "Use 2 to 10 vertices, positive integer weights. Print -1 if unreachable.",
        "4 2\n0 1 1\n2 3 1",
        "-1",
    ),
]


def run(c, index):
    language, prompt, value, expected = TASKS[index]
    name, bounds, hidden, answer = EXTRA[index]
    print("START", index + 1, name, flush=True)
    request = dict(
        prompt=f"{name} in {language}: {prompt} {bounds} Write a complete stdin/stdout program for valid inputs only.",
        language=language,
        cases=[dict(input=value, expected=expected)],
    )
    key = None
    with c.stream("POST", "chat", json=request) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith("data: "):
                continue
            obj = json.loads(line[6:])
            if obj["event"] == "stage":
                print(obj["data"], flush=True)
            elif obj["event"] == "error":
                raise RuntimeError(obj["data"])
            elif obj["event"] == "done":
                key = obj["data"]
    assert key
    m = next(x for x in c.get("history").json() if x["id"] == key)["messages"][-1]
    a = next(x for x in c.get("analytics").json() if x["date"] == m["date"])
    assert a["language"] == m["language"] == language and m["rounds"]
    assert a["tokens"] == m["tokens"] > 0 and a["difficulty"] == m["difficulty"]
    assert len(m["rounds"]) == len(a["rounds"])
    for r, stats in zip(m["rounds"], a["rounds"]):
        assert r["code"] and r["feedback"] and r["review"]
        assert stats["passed"] == sum(t["passed"] is True for t in r["rows"])
        assert stats["total"] == len(r["rows"]) and stats["times"] == [
            t["ms"] for t in r["rows"]
        ]
        assert stats["score"] == r["score"] and stats["status"] == r["status"]
        print(name, stats["passed"], "/", stats["total"], stats["status"], flush=True)
        for t in r["rows"]:
            if not t["passed"]:
                print(
                    "FAIL",
                    str((t["input"], t["expected"], t["actual"], t["error"]))[:250],
                    flush=True,
                )
    last = m["rounds"][-1]
    probe = c.post(
        "execute",
        json=dict(
            language=language,
            code=last["code"],
            cases=[dict(input=hidden, expected=answer)],
        ),
    ).json()
    assert probe.get("rows") and probe["rows"][0]["passed"], "Held-out input failed"
    assert last["rows"][0]["expected"] == expected and last["rows"][0]["passed"]
    assert last["status"] == "Verified against executed tests", m["reason"]
    print("PASS", name, "holdout and analytics", m["tokens"], flush=True)


if __name__ == "__main__":
    failures = []
    with httpx.Client(
        base_url="http://127.0.0.1:5173/api/", timeout=360, trust_env=False
    ) as client:
        health = client.get("health").json()
        assert health["docker"] and health["gemini"]
        for number in list(map(int, sys.argv[1:])) or range(1, 9):
            try:
                run(client, number - 1)
            except Exception as exc:
                print("ERROR", number, type(exc).__name__, str(exc)[:130], flush=True)
                failures.append(number)
                if "rate limit" in str(exc):
                    time.sleep(62)
    print("Unresolved:", failures)
    sys.exit(bool(failures))
