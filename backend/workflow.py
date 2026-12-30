import asyncio
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

from langgraph.graph import END, START, StateGraph

from .agents import Failure, Gemini
from .instructions import ANALYZE, CONVERSE, TESTS
from .models import Exercises, Plan, Program, Review, Solution, Suite, languages, supported
from .verification import evaluate, execute


@lru_cache
def encoder():
    os.environ.setdefault("HF_HOME", str(Path(".models").resolve()))
    from sentence_transformers import SentenceTransformer

    if Path(".models/mini/model.safetensors").exists():
        return SentenceTransformer(
            str(Path(".models/mini").resolve()), local_files_only=True, device="cpu"
        )
    return SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")


def similar(query, choices):
    vec = encoder().encode([query, *choices], normalize_embeddings=True)
    return (vec[1:] @ vec[0]).tolist()


semantic_pool = ThreadPoolExecutor(max_workers=1)


async def semantic_scores(query, choices):
    # Prevent first-use torch imports or inference from consuming the generation budget.
    future = asyncio.get_running_loop().run_in_executor(
        semantic_pool, similar, query, choices
    )
    return await asyncio.wait_for(future, timeout=2)


def exercise_start(history, continuation):
    if continuation:
        for message in reversed(history):
            if message.get("intent") == "practice":
                nums = re.findall(r"(?m)^\s*(?:\*\*)?(\d+)[.)]", message["answer"])
                if nums:
                    return int(nums[-1]) + 1
    return 1


async def practice(ai, context, p, history, emit):
    start = exercise_start(history, p.continue_list)
    count = p.requested_count or 5
    items = []
    seen = set()
    for message in history if p.continue_list else []:
        seen.update(
            s.casefold().strip()
            for s in re.findall(r"(?m)^\d+[.)]\s+(.+)", message["answer"])
        )
    for _ in range(2):
        batch = await ai.ask(
            "Create programming practice exercises at the requested level. The latest question controls subject, format, and difficulty. "
            "Return exactly the count supplied, each as a distinct self-contained problem in one string without leading numbering. "
            "No solutions or hints unless explicitly requested. Avoid exercises already given. Use the user's language. "
            "For programming exercises specify an unambiguous goal, output and any tie-break rules. Vary difficulty appropriately.",
            dict(context, count=count - len(items), already_selected=items),
            Exercises,
        )
        for raw in batch.exercises:
            text = re.sub(r"^\s*(?:\*\*)?\d+[.)](?:\*\*)?\s+", "", raw).strip()
            if not text or text.casefold() in seen:
                continue
            seen.add(text.casefold())
            items.append(text.replace("\n", "\n   "))
            if len(items) == count:
                break
        if len(items) == count:
            break
    if not items:
        raise Failure("No distinct exercises returned. Please retry.")
    answer = "\n\n".join(f"{start + i}. {s}" for i, s in enumerate(items))
    if len(items) < count:
        answer += f"\n\nOnly {len(items)} distinct exercises were returned."
    await emit("text", answer)
    return answer


def original_candidate(prompt, plan):
    """Only run an explicitly requested single, language-labelled code block."""
    if plan.intent not in {"debug", "verify", "generate"} or plan.language not in supported:
        return None
    parts = prompt.split("```")
    if len(parts) != 3 or not re.search(
        r"^\s*(?:please\s+)?(?:test|run)\s+(?:(?:my|the|this|original|provided|submitted|broken|exact|code|program|solution|version)\s+)*first\b",
        parts[0], re.I
    ):
        return None
    tag, _, source = parts[1].strip().partition("\n")
    lang = {"py":"python", "js":"javascript", "cpp":"c++"}.get(tag.strip().lower(), tag.strip().lower())
    if lang != plan.language.lower() or not source.strip() or len(source)>60000:
        return None
    return Solution(code=source, explanation="Original program supplied for testing.",
                    time="Not assessed", space="Not assessed", sample="")


async def workflow(q, history, emit):
    ai = Gemini(emit)
    start = time.monotonic()
    rounds = []
    context = dict(question=q.prompt, history=history, selection=q.language)
    semantic = os.getenv("SEMANTICS") == "1"
    graph = StateGraph(dict)

    async def analyze(state):
        await emit("stage", "Understanding your question and conversation")
        draft = None
        if os.getenv("TRUST_CLOUD") == "1":
            from .instructions import DRAFT
            from .models import Draft
            parsed = await ai.ask(DRAFT + ", ".join(languages), context, Draft)
            draft = parsed.solution
            p = Plan.model_validate(parsed.model_dump(exclude={"solution"}))
        else:
            p = await ai.ask(ANALYZE + str(languages), context, Plan)
        if p.intent == "debug":
            fragment = p.source_excerpt.strip()
            sources = [q.prompt] + [
                m[k] for m in history for k in ("question", "answer")
            ]
            supplied = fragment and any(fragment in text for text in sources)
            prior_program = any(m.get("status") for m in history)
            if not (
                supplied or prior_program or re.search(r"[=();{}\[\]]|```", q.prompt)
            ):
                p.intent = "clarify"
                p.task = "Ask the user for the missing code, error or unexpected behavior, and the intended result. Do not assume a program was provided."
                p.contract = ""
        if p.invalid_input_rule and not any(
            p.invalid_input_rule in text
            for text in [q.prompt] + [m["question"] for m in history]
        ):
            p.invalid_input_rule = ""
        p.language = next(
            (
                name
                for name in languages
                if name.casefold() == p.language.strip().casefold()
            ),
            p.language.strip(),
        )
        context.update(p.model_dump())
        if semantic and p.executable and p.language in supported:
            await emit("stage", "Identifying the problem category")
            labels = [
                "algorithms and data structures",
                "web development",
                "databases",
                "debugging",
                "concepts",
            ]
            try:
                scores = await semantic_scores(p.task, labels)
                context["topic"] = labels[scores.index(max(scores))]
            except Exception:
                await emit(
                    "stage",
                    "Semantic model unavailable · using AI analysis and exact repeat checks",
                )
        n = {"Easy": 3, "Medium": 5, "Hard": 8}[p.difficulty]
        return dict(plan=p, n=n, draft=draft)

    async def design(s):
        p, n = s["plan"], s["n"]
        tests = list(q.cases)
        if p.language in supported and len(tests) < 10:
            await emit("stage", "Designing independent test inputs and AI expectations")
            # The test agent never receives candidate code, previous solutions or test results.
            try:
                suite = await ai.ask(
                    TESTS,
                    dict(
                        problem=p.task,
                        contract=p.contract,
                        invalid_input_rule=p.invalid_input_rule,
                        count=min(n, 10 - len(tests)),
                    ),
                    Suite,
                )
            except Failure as e:
                return {**s, "tests": tests, "interrupted": str(e)}
            tests.extend(
                t
                for t in suite.cases[:n]
                if t.expected is not None
                and t.input not in {c.input for c in tests}
                and (p.invalid_input_rule or not t.kind.lower().startswith("invalid"))
            )
        return {**s, "tests": tests[:10]}

    async def explain(s):
        await emit(
            "stage",
            {
                "practice": "Preparing practice questions",
                "hint": "Preparing a hint",
                "clarify": "Checking what information is missing",
            }.get(s["plan"].intent, "Preparing your explanation"),
        )
        if s["plan"].intent == "practice":
            return {
                **s,
                "answer": await practice(ai, context, s["plan"], history, emit),
            }
        return {
            **s,
            "answer": await ai.ask(
                CONVERSE,
                context,
            ),
        }

    async def generate(s):
        if not rounds:
            original = original_candidate(q.prompt, s["plan"])
            if original:
                await emit("stage", "Testing your original program before correction")
                return {**s, "sol": original}
            if s.get("draft") is not None:
                return {**s, "sol": s["draft"]}
        await emit(
            "stage",
            "Student Agent · refining solution"
            if rounds
            else "Student Agent · generating solution",
        )
        if not rounds:
            # The analyst resolved references. Keep source context but avoid asking
            # the programmer to solve every exercise in an earlier list.
            context["history"] = [m for m in history if m.get("intent") != "practice"]
        if rounds and os.getenv("TRUST_CLOUD") == "1":
            previous = rounds[-1]
            failures = [{k:r.get(k) for k in ("input","expected","actual","error")}
                        for r in previous.get("rows",[]) if r.get("passed") is False]
            sol = await ai.student(dict(s["plan"].model_dump(),
                previous=dict(code=previous["code"],feedback=previous["feedback"],failures=failures)))
        else:
            sol = await ai.student(dict(context, previous=rounds[-1] if rounds else None))
        return {**s, "sol": sol}

    async def review(s):
        if s.get("interrupted"):
            return {**s, "review": Review(ok=False, feedback=s["interrupted"])}
        if os.getenv("TRUST_CLOUD") == "1" and s.get("tests") and s["plan"].language in supported:
            # Review once with actual execution evidence, never mark a skipped review as passing.
            return {**s, "review":Review(ok=False,feedback="Awaiting execution evidence.")}
        await emit("stage", "Tutor Agent · reviewing code")
        try:
            critique = await ai.tutor(dict(context, solution=s["sol"].model_dump()))
        except Failure as e:
            return {
                **s,
                "review": Review(ok=False, feedback=str(e)),
                "interrupted": str(e),
            }
        return {
            **s,
            "review": critique,
        }

    async def verify(s):
        p = s["plan"]
        if p.language in supported and s["tests"]:
            await emit(
                "stage",
                ("Re-executing" if rounds else "Executing")
                + f" {len(s['tests'])} tests in the isolated sandbox",
            )
        run = (
            await execute(
                Program(code=s["sol"].code, language=p.language, cases=s["tests"])
            )
            if s["tests"] or p.language not in supported
            else {"error": "No usable tests"}
        )
        for i, row in enumerate(run.get("rows", [])):
            row["source"] = "User" if i < len(q.cases) else "AI expectation"
        feedback = s["review"]
        interrupted = s.get("interrupted")
        if run.get("rows") and not interrupted:
            await emit(
                "stage",
                "Tutor Agent · analyzing test failures"
                if any(not r["passed"] for r in run["rows"])
                else "Tutor Agent · evaluating evidence",
            )
            try:
                feedback = await ai.tutor(
                    dict(
                        task=p.task, contract=p.contract, language=p.language,
                        code=s["sol"].code,
                        results=[{k:row.get(k) for k in ("input","expected","actual","passed","error")}
                                 for row in run["rows"]],
                    )
                )
            except Failure as e:
                interrupted = str(e)
                feedback = Review(ok=False, feedback=interrupted)
        if run.get("rows") and (
            len(run["rows"]) != len(s["tests"])
            or any(
                row.get("input") != case.input or row.get("expected") != case.expected
                for row, case in zip(run["rows"], s["tests"])
            )
        ):
            run["error"] = "Incomplete sandbox results"
        failed = [r for r in run.get("rows", []) if r.get("passed") is False]
        if failed:
            outputs = {r.get("actual") for r in failed}
            if (
                len(outputs) == 1
                and len({r.get("expected") for r in failed}) > 1
                and not any(r.get("error") for r in failed)
            ):
                feedback = Review(
                    ok=False,
                    feedback="The program returned identical output for different inputs that require different answers. Check that it reads one case from stdin and prints only that result. Remove sample calls from the entry point.",
                )
            elif feedback.ok:
                feedback = Review(
                    ok=False,
                    feedback=f"{len(failed)} test(s) failed. Compare the expected and actual outputs and error messages below before using this code.",
                )
        run["requested"] = len(s["tests"])
        evidence = evaluate(run, feedback, s["n"])
        rounds.append(
            dict(
                **s["sol"].model_dump(),
                review=feedback.feedback if os.getenv("TRUST_CLOUD")=="1" else s["review"].feedback,
                feedback=feedback.feedback,
                **evidence,
            )
        )
        reason = ""
        limit = int(
            os.getenv(
                p.difficulty.upper(), {"Easy": 2, "Medium": 3, "Hard": 5}[p.difficulty]
            )
        )
        if interrupted:
            reason = interrupted
        elif evidence["status"].startswith("Verified"):
            reason = "Confidence threshold met"
        elif run.get("error"):
            reason = run["error"]
        elif len(rounds) > limit:
            reason = "Refinement limit reached"
        elif ai.tokens >= int(
            os.getenv("TOKEN_BUDGET", "45000")
        ) or time.monotonic() - start >= int(os.getenv("TIME_BUDGET", "240")):
            reason = "Budget reached"
        elif len(rounds) > 1:
            old = rounds[-2]
            same = old["code"] == s["sol"].code
            if "topic" in context and not same:
                try:
                    same = (await semantic_scores(old["code"], [s["sol"].code]))[
                        0
                    ] > 0.997
                except Exception:
                    same = False
            if same and old["score"] >= evidence["score"]:
                reason = "No further improvement"
        if reason:
            await emit(
                "stage",
                evidence["status"]
                + f" · {evidence['passed']}/{evidence['total']} passed"
                if evidence["total"]
                else reason,
            )
        return {**s, "reason": reason}

    for fn in [analyze, explain, generate, design, review, verify]:
        graph.add_node(fn.__name__, fn)
    graph.add_edge(START, "analyze")
    graph.add_conditional_edges(
        "analyze", lambda s: "generate" if s["plan"].executable else "explain"
    )
    graph.add_edge("explain", END)
    graph.add_conditional_edges("generate", lambda s: "review" if rounds else "design")
    graph.add_edge("design", "review")
    graph.add_edge("review", "verify")
    graph.add_conditional_edges("verify", lambda s: END if s["reason"] else "generate")
    try:
        try:
            async with asyncio.timeout(int(os.getenv("TIME_BUDGET", "240"))):
                out = await graph.compile().ainvoke({}, {"recursion_limit": 60})
        except (Failure, TimeoutError) as e:
            if not rounds:
                raise
            out = {
                "plan": Plan.model_validate(context),
                "reason": str(e) or "Time budget exhausted",
            }
        return dict(
            **out["plan"].model_dump(),
            answer=out.get("answer", ""),
            rounds=rounds,
            tokens=ai.tokens,
            api_calls=getattr(ai,'calls',0),
            reason=out.get("reason", ""),
        )
    finally:
        await ai.client.aclose()
