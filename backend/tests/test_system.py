import json

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend import workflow as flow
from backend.models import Base, Case, Plan, Program, Review, Solution, Suite, engine
from backend.verification import evaluate
from sandbox.service import isolated, ready

client = TestClient(main.app)


@pytest.fixture(autouse=True)
def clean():
    assert engine.name == "sqlite" and engine.url.database == "test-trust.db"
    main.recent.clear()
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


def chat(**data):
    r = client.post("/api/chat", json=data)
    return [json.loads(x[6:]) for x in r.text.splitlines() if x]


def test_key_failure():
    assert "Add the API key" in chat(prompt="factorial")[-1]["data"]
    assert client.get("/api/history").json() == []


def test_validation():
    assert client.post("/api/chat", json={"prompt": " "}).status_code == 422
    assert (
        client.post(
            "/api/execute", json={"language": "Python", "code": "x", "function": "x()"}
        ).status_code
        == 422
    )
    assert (
        client.post("/api/execute", json={"language": "SQL", "code": "select 1"})
        .json()["error"]
        .endswith("Not Available")
    )
    assert client.get("/openapi.json").is_success


@pytest.mark.parametrize(
    "passed,ok,status",
    [
        (False, True, "Verification failed"),
        (True, False, "Partially verified"),
        (True, True, "Verified against executed tests"),
    ],
)
def test_evidence(passed, ok, status):
    run = {
        "syntax": True,
        "rows": [
            dict(
                input=str(x), kind=str(x), actual=str(x), expected=str(x), passed=passed
            )
            for x in range(3)
        ],
    }
    assert evaluate(run, Review(ok=ok, feedback=""), 3)["status"] == status


@pytest.mark.parametrize(
    "problem,language",
    [
        ("factorial", "Python"),
        ("binary search", "Java"),
        ("linked list", "C"),
        ("Tower of Hanoi", "C++"),
        ("Fibonacci", "JavaScript"),
        ("merge sort", "Python"),
        ("N-Queens", "Python"),
        ("Dijkstra", "Python"),
    ],
)
def test_graph(monkeypatch, problem, language):
    calls = []

    class Fake:
        tokens = 20

        def __init__(self, emit):
            self.emit = emit
            self.client = self

        async def aclose(self):
            pass

        async def ask(self, role, data, schema=None):
            if schema == Plan:
                if data["question"].startswith(("Explain", "Convert")):
                    assert any(m["answer"] == "fixed" for m in data["history"])
                return Plan(
                    language=language,
                    difficulty="Easy",
                    intent="explain"
                    if data["question"].startswith("Explain")
                    else "generate",
                    contract="stdin",
                    task=data["question"],
                    level="beginner",
                )
            if schema == Suite:
                return Suite(
                    cases=[
                        Case(input=str(i), expected=str(i), kind=str(i))
                        for i in range(3)
                    ]
                )
            await self.emit("text", "Explanation")
            return "Explanation"

        async def student(self, data):
            return Solution(
                code="fixed" if data["previous"] else "wrong",
                explanation="fix",
                time="n",
                space="n",
                sample="",
            )

        async def tutor(self, data):
            return Review(ok=True, feedback="reviewed")

    async def execute(program):
        calls.append(program.code)
        return dict(
            syntax=True,
            rows=[
                dict(
                    **t.model_dump(),
                    passed=program.code == "fixed",
                    actual=t.expected if program.code == "fixed" else "",
                    ms=1,
                )
                for t in program.cases
            ],
        )

    monkeypatch.setattr(flow, "Gemini", Fake)
    monkeypatch.setattr(flow, "execute", execute)
    events = chat(prompt=problem, cases=[dict(input="5", expected="5")])
    assert events[-1]["event"] == "done", events
    key = events[-1]["data"]
    assert calls == ["wrong", "fixed"]
    assert chat(prompt="Explain it", id=key)[-1]["event"] == "done"
    assert len(calls) == 2
    assert (
        chat(prompt="Convert the above into " + language, id=key)[-1]["event"] == "done"
    )
    assert client.patch("/api/history/" + key, json={"title": "Test"}).is_success
    item = client.get("/api/history").json()[0]
    assert item["title"] == "Test" and len(item["messages"]) == 3
    assert item["messages"][0]["rounds"][0]["rows"][0]["source"] == "User"
    assert client.get("/api/analytics").json()[0]["rounds"][-1]["passed"] == 4
    assert client.delete("/api/history/" + key).is_success


@pytest.mark.skipif(not ready(), reason="Docker runner unavailable")
@pytest.mark.parametrize(
    "language,code,expected,passed",
    [
        ("Python", "import math;print(math.factorial(5))", "120", True),
        (
            "Java",
            "class Main {public static void main(String[] a){System.out.println(java.util.Arrays.binarySearch(new int[]{1,4,7},4));}}",
            "1",
            True,
        ),
        (
            "C",
            '#include <stdio.h>\nstruct N{int x;struct N*n;};int main(){struct N b={2,0},a={1,&b};printf("%d",a.n->x);}',
            "2",
            True,
        ),
        (
            "C++",
            "#include <iostream>\nint h(int n){return n?2*h(n-1)+1:0;}int main(){std::cout<<h(3);}",
            "7",
            True,
        ),
        (
            "JavaScript",
            "function f(n){return n<2?n:f(n-1)+f(n-2)}console.log(f(8))",
            "21",
            True,
        ),
        ("Python", "print(1)", "2", False),
        ("Python", "print(", "", False),
        ("Python", "while True: pass", "", False),
    ],
)
def test_docker(language, code, expected, passed):
    result = isolated(Program(language=language, code=code), Case(expected=expected))
    assert result["passed"] is passed, result
    if code == "print(1)":
        assert result["actual"].strip() == "1" and not result["error"]
    elif code == "print(":
        assert not result["syntax"] and "never closed" in result["error"]
    elif code == "while True: pass":
        assert result["syntax"] and "Timeout" in result["error"]


@pytest.mark.skipif(not ready(), reason="Docker runner unavailable")
def test_container_restrictions():
    code = """import os, pathlib
assert os.getuid() == 65534
assert os.statvfs('/').f_flag & os.ST_RDONLY
assert not any(k in os.environ for k in ('GEMINI_API_KEY','DATABASE_URL','RUNNER_TOKEN'))
assert os.listdir('/sys/class/net') == ['lo']
assert not os.path.exists('/var/run/docker.sock')
status = dict(line.split(':', 1) for line in pathlib.Path('/proc/self/status').read_text().splitlines() if ':' in line)
assert int(status['CapEff'],16) == 0 and int(status['NoNewPrivs']) == 1
print('isolated')"""
    result = isolated(Program(language="Python", code=code), Case(expected="isolated"))
    assert result["passed"], result


@pytest.mark.skipif(not ready(), reason="Docker runner unavailable")
def test_runtime_error():
    row = isolated(Program(language="Python", code="print(1//0)"), Case(expected="0"))
    assert row["syntax"] and not row["passed"] and "ZeroDivisionError" in row["error"]


def test_unresolved_corrections(monkeypatch):
    class Broken:
        tokens = 10

        def __init__(self, emit):
            self.client = self
            self.calls = 0

        async def aclose(self):
            pass

        async def ask(self, role, data, schema):
            if schema == Plan:
                return Plan(
                    language="Python",
                    intent="generate",
                    level="beginner",
                    difficulty="Easy",
                    task="Print one",
                    contract="No input",
                )
            assert schema == Suite and "code" not in data and "history" not in data
            return Suite(cases=[Case(input="", expected="1")])

        async def student(self, data):
            self.calls += 1
            return Solution(
                code=f"print({self.calls + 1})",
                explanation="attempt",
                time="O(1)",
                space="O(1)",
                sample="",
            )

        async def tutor(self, data):
            return Review(ok=False, feedback="Wrong integer")

    async def fail(program):
        return {
            "syntax": True,
            "rows": [
                dict(
                    input="",
                    expected="1",
                    actual="2",
                    passed=False,
                    kind="normal",
                    error="",
                    ms=2,
                )
            ],
        }

    monkeypatch.setattr(flow, "Gemini", Broken)
    monkeypatch.setattr(flow, "execute", fail)
    monkeypatch.setenv("EASY", "2")
    events = chat(prompt="Print one")
    assert events[-1]["event"] == "done"
    m = client.get("/api/history").json()[0]["messages"][0]
    assert m["reason"] == "Refinement limit reached"
    assert len(m["rounds"]) == 3
    assert all(r["status"] == "Verification failed" for r in m["rounds"])


def test_memory_keeps_older_practice():
    messages = [
        dict(
            prompt="practice",
            answer="1. Alpha\n2. Beta\n3. Gamma",
            intent="practice",
            language="Python",
            rounds=[],
        )
    ]
    messages.extend(
        dict(
            prompt="next",
            answer="x" * 3000,
            intent="explain",
            language="Python",
            rounds=[],
        )
        for _ in range(20)
    )
    history = main.conversation_context(messages, 20000)
    assert history[-1]["turn"] == 21 and history[0]["turn"] == 1
    assert flow.exercise_start(history, True) == 4
    assert flow.exercise_start(history, False) == 1


@pytest.mark.parametrize(
    "actual,expected,error",
    [("1", "2", ""), ("2", None, ""), ("2", "2", "runtime error")],
)
def test_conflicting_evidence_never_verifies(actual, expected, error):
    result = evaluate(
        dict(
            syntax=True,
            rows=[
                dict(
                    passed=True,
                    actual=actual,
                    expected=expected,
                    error=error,
                    input="",
                    kind="normal",
                )
            ],
        ),
        Review(ok=True, feedback=""),
        1,
    )
    assert result["status"] == "Verification failed" and result["passed"] == 0


def test_practice_continues_numbering_and_skips_execution(monkeypatch):
    from backend.models import Exercises

    class Coach:
        tokens = 1

        def __init__(self, emit):
            self.client = self

        async def aclose(self):
            pass

        async def ask(self, role, data, schema):
            if schema == Plan:
                return Plan(
                    language="Python",
                    intent="practice",
                    difficulty="Easy",
                    level="beginner",
                    task="Exercises",
                    contract="",
                    continue_list=bool(data["history"]),
                    requested_count=2,
                )
            assert schema == Exercises
            return Exercises(exercises=["First", "Second", "Third", "Fourth"])

    monkeypatch.setattr(flow, "Gemini", Coach)
    key = chat(prompt="Two practice tasks")[-1]["data"]
    assert chat(id=key, prompt="Two more")[-1]["event"] == "done"
    first, last = client.get("/api/history").json()[0]["messages"]
    assert first["answer"] == "1. First\n\n2. Second"
    assert last["answer"] == "3. Third\n\n4. Fourth"
    assert not first["rounds"] and not last["rounds"]
