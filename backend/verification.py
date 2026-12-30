import os

import httpx

from .models import supported

runner = os.getenv("RUNNER", "http://127.0.0.1:8091")


async def execute(program):
    if os.getenv("TRUST_CLOUD") == "1":
        from .cloud import execute as cloud_execute
        return await cloud_execute(program)
    if program.language not in supported:
        return {"error": "Code Generated — Independent Verification Not Available"}
    try:
        async with httpx.AsyncClient(timeout=175, trust_env=False) as client:
            r = await client.post(
                runner + "/run",
                json=program.model_dump(),
                headers={"X-Runner": os.getenv("RUNNER_TOKEN", "")},
            )
            if r.is_success:
                return r.json()
            if r.status_code == 429:
                return {"error": "Runner busy. Retry shortly."}
            if r.status_code == 504:
                return {"error": "Docker sandbox timed out. No complete test results."}
    except httpx.HTTPError:
        pass
    return {"error": "Docker sandbox unavailable. Execution disabled."}


def evaluate(run, review, n):
    rows = run.get("rows", [])
    for row in rows:
        # Recheck the evidence at the API boundary, including empty stdout.
        if row.get("passed") is True and (
            row.get("error")
            or not isinstance(row.get("expected"), str)
            or not isinstance(row.get("actual"), str)
            or row["actual"].rstrip() != row["expected"].rstrip()
        ):
            row["passed"] = False
    passed = sum(r.get("passed") is True for r in rows)
    total = len(rows)
    rate = passed / total if total else 0
    coverage = min(1, len({r["input"] for r in rows}) / n)
    diversity = min(1, len({r["kind"] for r in rows}) / 3)
    syntax = run.get("syntax", False)
    score = (
        round(
            60 * rate
            + 10 * coverage
            + 5 * diversity
            + 10 * syntax
            + 5 * (syntax and not run.get("warnings"))
            + 10 * review.ok
        )
        if total
        else 0
    )
    status = "Not independently verified"
    if total:
        status = "Partially verified" if passed else "Verification failed"
        if (
            passed == total == run.get("requested", total)
            and not run.get("error")
            and review.ok
            and syntax
            and score >= int(os.getenv("CONFIDENCE", "85"))
        ):
            status = "Verified against executed tests"
    return dict(**run, passed=passed, total=total, score=score, status=status)
